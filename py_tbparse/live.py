"""Read-only lineage from the Tableau Metadata API: ``py-tbparse lineage WORKBOOK --live`` (issue #273).

The one module of the package that can open a network connection. Nothing imports it at import time: the
command line imports it inside ``lineage``, and importing ``py_tbparse`` opens no socket. Standard library only
(``urllib``); no new dependency.

What it does: find the published data sources (``<connection class='sqlproxy'>``) of a workbook, sign in with a
personal access token read from the environment, ask the Metadata API which database table and column each
field of each published data source comes from, sign out, and return a table.

What it never does: send anything but the sign-in POST, the GraphQL POST to ``/api/metadata/graphql`` and the
sign-out POST (``MetadataClient`` refuses every other method and path); take a token from anywhere but the two
environment variables; print, log, store or put into an error the token name, the token secret or the session
token; follow a redirect; turn TLS verification off; read data values (no NULL or row-count profiling); write to
the server. Everything here was written from Tableau's public documentation and hand-written test fixtures. It has
never run against a real Tableau Server or Cloud site (docs/live-lookup.md).
"""

from __future__ import annotations

import datetime as _dt
import http.client
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import pandas as pd

from .errors import IntegrityError, PyTbparseError, RefusedError, UsageError

ENV_NAME = "TABLEAU_PAT_NAME"
ENV_SECRET = "TABLEAU_PAT_SECRET"
#: Test-only switch: set to ``1`` to allow ``http://127.0.0.1`` (the fake server of the tests). Any other host
#: needs ``https://`` whatever this says. There is no command-line flag for it.
ENV_ALLOW_HTTP_LOOPBACK = "PY_TBPARSE_LIVE_TEST_ALLOW_HTTP_LOOPBACK"

GRAPHQL_PATH = "/api/metadata/graphql"
DEFAULT_API_VERSION = "3.21"
MAX_TIMEOUT = 120.0
RETRIES = 2
BACKOFF = (1.0, 3.0)
PAGE_SIZE = 200
MAX_BODY = 8 * 1024 * 1024

COLUMNS = ["datasource", "field", "upstream_database", "upstream_table", "upstream_column", "source", "status"]
#: Statuses of a whole published data source (they drive exit code 1) and of one field.
DATASOURCE_FAILURES = ("not_found", "no_permission", "ambiguous")
STATUSES = ("found", "no_upstream", "not_found", "no_permission", "ambiguous", "not_queried")

QUERY = """
query PublishedLineage($name: String!, $first: Int!, $after: String) {
  publishedDatasourcesConnection(filter: {name: $name}, first: 5) {
    nodes {
      name
      projectName
      fieldsConnection(first: $first, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          name
          ... on ColumnField {
            columns { name table { name schema database { name } } }
          }
        }
      }
    }
  }
}
""".strip()

_SIGNIN_RE = re.compile(r"^/api/[0-9]+\.[0-9]+/auth/signin$")
_SIGNOUT_RE = re.compile(r"^/api/[0-9]+\.[0-9]+/auth/signout$")
_PERMISSION_CODES = ("FORBIDDEN", "UNAUTHORIZED", "PERMISSION_DENIED", "PERMISSION")


class LiveStop(PyTbparseError):
    """The run stopped on the network side: a timeout, a connection error, a 5xx that survived the retries, a 429
    (``rate_limited``) or the request cap. The message names no secret and no response text. The command line
    gives it exit code 3 (``cli._fail_redacted``); it is a ``PyTbparseError`` only so that every error of the package
    has one base."""

    def __init__(self, message: str, rate_limited: bool = False) -> None:
        super().__init__(message)
        self.rate_limited = rate_limited


class RequestNotAllowed(UsageError):
    """The client was asked for a method or path outside its allow list; nothing was sent (a programming error)."""


class LiveHTTPError(PyTbparseError):
    """A refusing HTTP answer (3xx, 401, 403, 404, other 4xx); never retried. Carries the status only."""

    def __init__(self, status: int) -> None:
        super().__init__(f"HTTP {status}")
        self.status = status


class Credentials:
    """The personal access token, read from the environment. ``repr`` and ``str`` show nothing."""

    __slots__ = ("_name", "_secret")

    def __init__(self, name: str, secret: str) -> None:
        self._name = name
        self._secret = secret

    @classmethod
    def from_environment(cls, environ: Optional[Dict[str, str]] = None) -> "Credentials":
        env = os.environ if environ is None else environ
        missing = [v for v in (ENV_NAME, ENV_SECRET) if not env.get(v)]
        if missing:
            raise UsageError("--live needs the environment variable" + ("s " if len(missing) > 1 else " ")
                             + " and ".join(missing) + " (a Tableau personal access token); nothing was sent")
        return cls(env[ENV_NAME], env[ENV_SECRET])

    def values(self) -> List[str]:
        return [self._name, self._secret]

    def body(self, site: str) -> Dict[str, Any]:
        return {"credentials": {"personalAccessTokenName": self._name, "personalAccessTokenSecret": self._secret,
                                "site": {"contentUrl": site}}}

    def __repr__(self) -> str:
        return "Credentials(<hidden>)"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("Credentials cannot be pickled")


def redact(text: str, secrets: List[str]) -> str:
    """``text`` with every secret value replaced by ``[hidden]`` (longest first, so a value that contains another goes whole)."""
    for s in sorted({s for s in secrets if s}, key=len, reverse=True):
        text = text.replace(s, "[hidden]")
    return text


@dataclass(frozen=True)
class LiveConfig:
    """Where to connect and how politely. ``server`` is checked by ``check_server``."""

    server: str
    site: str = ""
    timeout: float = 20.0
    delay: float = 0.5
    max_requests: int = 100
    max_pages: int = 20
    api_version: str = DEFAULT_API_VERSION


def check_server(server: str, allow_http_loopback: bool = False) -> str:
    """The server URL without a trailing slash. ``https`` only; ``http`` only for ``127.0.0.1`` and only when
    ``allow_http_loopback`` (the tests' fake server). A URL with a user name, password, query or fragment is a
    usage error (it could carry a secret)."""
    try:
        u = urllib.parse.urlsplit(server)
        host, port = u.hostname, u.port
    except ValueError:
        raise UsageError("--server is not a valid URL") from None
    if u.scheme not in ("http", "https") or not host:
        raise UsageError("--server must be a URL such as https://tableau.example.com")
    if u.username is not None or u.password is not None or u.query or u.fragment:
        raise UsageError("--server must not contain a user name, password, query or fragment")
    if u.scheme == "http" and not (allow_http_loopback and host == "127.0.0.1"):
        raise RefusedError("refusing to send a token over http; use an https:// server (nothing was sent)")
    netloc = host if port is None else f"{host}:{port}"
    return f"{u.scheme}://{netloc}{u.path.rstrip('/')}"


def _default_sleep(seconds: float) -> None:
    time.sleep(seconds)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None   # urllib then raises HTTPError with the 3xx status


class MetadataClient:
    """The only code that talks to the server. It can build exactly three requests: sign in, GraphQL, sign out.

    ``urlopen`` and ``sleep`` can be replaced in tests; the default opener verifies TLS and follows no redirect.
    """

    def __init__(self, config: LiveConfig, credentials: Credentials, allow_http_loopback: bool = False,
                 sleep: Optional[Callable[[float], None]] = None) -> None:
        self.config = config
        self._base = check_server(config.server, allow_http_loopback)
        self._credentials = credentials
        self._token: Optional[str] = None
        self._sleep = sleep if sleep is not None else _default_sleep
        self.requests = 0
        self._opener = urllib.request.build_opener(_NoRedirect())

    def __repr__(self) -> str:
        return f"MetadataClient({urllib.parse.urlsplit(self._base).netloc})"

    @property
    def host(self) -> str:
        return urllib.parse.urlsplit(self._base).netloc

    def secrets(self) -> List[str]:
        return self._credentials.values() + ([self._token] if self._token else [])

    # -- the allow list ------------------------------------------------------------------------------
    def _check_allowed(self, method: str, path: str) -> None:
        ok = method == "POST" and (
            path == GRAPHQL_PATH or _SIGNIN_RE.match(path) is not None or _SIGNOUT_RE.match(path) is not None)
        if not ok:
            raise RequestNotAllowed(f"the live client does not send {method} {path}")

    def _headers(self, with_token: bool) -> Dict[str, str]:
        from . import __version__
        h = {"User-Agent": f"py-tbparse/{__version__} (+https://github.com/DDSNA/py-tbparse)",
             "Accept": "application/json", "Content-Type": "application/json"}
        if with_token and self._token:
            h["X-Tableau-Auth"] = self._token
        return h

    def _once(self, method: str, path: str, payload: Optional[dict], with_token: bool):
        """One request: (status, body bytes). Network failures raise ``OSError`` or ``http.client.HTTPException``."""
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self._base + path, data=data, method=method, headers=self._headers(with_token))
        try:
            resp = self._opener.open(req, timeout=self.config.timeout)
        except urllib.error.HTTPError as e:
            try:
                return e.code, e.read(MAX_BODY + 1)
            finally:
                e.close()
        with resp:
            return resp.status, resp.read(MAX_BODY + 1)

    def _call(self, path: str, payload: Optional[dict] = None, with_token: bool = True) -> Any:
        """POST ``payload`` to ``path`` and return the parsed JSON (``None`` for an empty 2xx body)."""
        method = "POST"
        self._check_allowed(method, path)
        attempt = 0
        while True:
            if self.requests >= self.config.max_requests:
                raise LiveStop(f"stopped: the request cap of {self.config.max_requests} was reached")
            if self.requests:
                self._sleep(self.config.delay)
            self.requests += 1
            failure = None
            try:
                status, body = self._once(method, path, payload, with_token)
            except (OSError, http.client.HTTPException) as e:
                reason = getattr(e, "reason", e)
                timed_out = isinstance(e, socket.timeout) or isinstance(reason, (TimeoutError, socket.timeout))
                failure = "timed out" if timed_out else "the connection failed"
                status, body = 0, b""
            if status == 429:
                raise LiveStop("stopped: the server answered 429 (too many requests); not retried", rate_limited=True)
            if failure is None and status < 500:
                break
            if failure is None:
                failure = f"the server answered {status}"
            if attempt >= RETRIES:
                raise LiveStop(f"stopped: {failure} (gave up after {RETRIES} retries)")
            self._sleep(BACKOFF[attempt])
            attempt += 1
        if status >= 300:
            raise LiveHTTPError(status)
        if len(body) > MAX_BODY:
            raise IntegrityError("the server's answer is too large to trust; nothing was written")
        if not body.strip():
            return None
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise IntegrityError("the server's answer is not JSON; nothing was written") from None

    # -- the three requests ------------------------------------------------------------------------
    def sign_in(self) -> None:
        """Sign in (one request; one session per token, so never in parallel)."""
        try:
            answer = self._call(f"/api/{self.config.api_version}/auth/signin",
                                self._credentials.body(self.config.site), with_token=False)
        except LiveHTTPError as e:
            if e.status in (401, 403):
                raise RefusedError(f"the server refused the sign-in (HTTP {e.status}): the token may be wrong, expired or "
                                   f"revoked, or the site name wrong; check {ENV_NAME}, {ENV_SECRET} and --site") from None
            if e.status == 404:
                raise RefusedError("the server or the site was not found (HTTP 404) at sign-in; check --server, --site and "
                                   "--api-version") from None
            raise RefusedError(f"the server refused the sign-in (HTTP {e.status})") from None
        except LiveStop as e:
            if e.rate_limited:
                raise RefusedError("the server answered 429 at sign-in; nothing was done (not retried)") from None
            raise
        creds = answer.get("credentials") if isinstance(answer, dict) else None
        token = creds.get("token") if isinstance(creds, dict) else None
        if not isinstance(token, str) or not token:
            raise IntegrityError("the sign-in answer has no session token (not the shape expected); nothing was written")
        self._token = token

    def sign_out(self) -> None:
        if self._token:
            try:
                self._call(f"/api/{self.config.api_version}/auth/signout", None)
            finally:
                self._token = None

    def graphql(self, variables: dict) -> dict:
        try:
            answer = self._call(GRAPHQL_PATH, {"query": QUERY, "variables": variables})
        except LiveHTTPError as e:
            if e.status == 404:
                raise RefusedError("the Metadata API is not enabled on this server (HTTP 404); ask the server admin "
                                   "to enable the Metadata API") from None
            if e.status in (401, 403):
                raise RefusedError(f"the server refused the Metadata API request (HTTP {e.status}); the session may "
                                   "have ended (one session per token) or the user may not use the Metadata API") from None
            if e.status == 400:
                raise IntegrityError("the server rejected the query (HTTP 400): not the schema expected; nothing was written") from None
            raise RefusedError(f"the server refused the Metadata API request (HTTP {e.status})") from None
        if not isinstance(answer, dict):
            raise IntegrityError("the Metadata API answer is not an object; nothing was written")
        return answer


# -- the workbook side -------------------------------------------------------------------------------

def _bare(name: Optional[str]) -> str:
    return (name or "").strip().strip("[]")


def published_datasources(parser) -> List[dict]:
    """The published data sources of a loaded workbook (a ``TwbParser``): dicts with ``name`` (the caption, else the
    repository id, else the datasource name), ``id`` (the repository-location id) and ``fields`` (the field names the
    workbook sees)."""
    found = []
    for ds in parser.xml_doc.xpath("//datasource[connection[@class='sqlproxy']]"):
        loc = ds.find("repository-location")
        rid = (loc.get("id") if loc is not None else None) or ""
        name = ds.get("caption") or rid or ds.get("name") or ""
        fields: List[str] = []
        for rec in ds.xpath(".//metadata-record[@class='column']"):
            n = _bare(rec.findtext("remote-name")) or _bare(rec.findtext("local-name"))
            if n and n not in fields:
                fields.append(n)
        found.append({"name": name, "id": rid, "fields": fields})
    return found


def _row(ds: str, field_: str, status: str, source: str = "workbook", db: str = "", table: str = "",
         col: str = "") -> dict:
    return {"datasource": ds, "field": field_, "upstream_database": db, "upstream_table": table,
            "upstream_column": col, "source": source, "status": status}


def offline_rows(datasources: List[dict], status: str = "not_queried") -> pd.DataFrame:
    """One row per field the workbook lists (or one per data source with no fields), with no upstream information."""
    rows = []
    for d in datasources:
        for f in d["fields"] or [""]:
            rows.append(_row(d["name"], f, status))
    return pd.DataFrame(rows, columns=COLUMNS)


def _str(v: Any, what: str) -> str:
    if v is None:
        return ""
    if not isinstance(v, str):
        raise IntegrityError(f"the Metadata API answer has a {what} that is not text; nothing was written")
    return v


def _list(v: Any, what: str) -> list:
    if not isinstance(v, list):
        raise IntegrityError(f"the Metadata API answer has no {what} list (not the shape expected); nothing was written")
    return v


def _permission_denied(answer: dict) -> bool:
    errs = answer.get("errors")
    if not isinstance(errs, list) or not errs:
        return False
    for e in errs:
        ext = e.get("extensions") if isinstance(e, dict) else None
        code = ext.get("code") if isinstance(ext, dict) else None
        if not (isinstance(code, str) and code.upper() in _PERMISSION_CODES):
            return False
    return True


def _node_fields(node: dict) -> Dict[str, list]:
    """field name -> [(database, table, column), ...] for one page of one data source node."""
    conn = node.get("fieldsConnection")
    if not isinstance(conn, dict):
        raise IntegrityError("the Metadata API answer has no fieldsConnection (not the shape expected); nothing was written")
    out: Dict[str, list] = {}
    for f in _list(conn.get("nodes"), "fields"):
        if not isinstance(f, dict) or not isinstance(f.get("name"), str):
            raise IntegrityError("the Metadata API answer has a field without a name; nothing was written")
        ups = out.setdefault(f["name"], [])
        cols = f.get("columns")
        for c in ([] if cols is None else _list(cols, "columns")):
            if not isinstance(c, dict):
                raise IntegrityError("the Metadata API answer has a malformed column; nothing was written")
            t = c.get("table") if isinstance(c.get("table"), dict) else {}
            d = t.get("database") if isinstance(t.get("database"), dict) else {}
            schema, tname = _str(t.get("schema"), "schema"), _str(t.get("name"), "table")
            ups.append((_str(d.get("name"), "database"), f"{schema}.{tname}" if schema and tname else tname,
                        _str(c.get("name"), "column")))
    return out


def _query_datasource(client: MetadataClient, name: str, max_pages: int):
    """('found', {field: upstream list}) | ('not_found' | 'no_permission' | 'ambiguous', {}). Raises ``LiveStop`` when
    the run has to stop (also when the page cap is hit with more pages left)."""
    fields: Dict[str, list] = {}
    after = None
    for _ in range(max_pages):
        answer = client.graphql({"name": name, "first": PAGE_SIZE, "after": after})
        data = answer.get("data")
        if data is None and _permission_denied(answer):
            return "no_permission", {}
        if answer.get("errors"):
            codes = sorted({str(e.get("extensions", {}).get("code")) for e in answer["errors"]
                            if isinstance(e, dict) and isinstance(e.get("extensions"), dict)
                            and re.fullmatch(r"[A-Z_]{1,40}", str(e["extensions"].get("code") or ""))})
            raise IntegrityError("the Metadata API reported an error (not the shape expected)"
                                 + (f" [{', '.join(codes)}]" if codes else "") + "; nothing was written")
        conn = data.get("publishedDatasourcesConnection") if isinstance(data, dict) else None
        if not isinstance(conn, dict):
            raise IntegrityError("the Metadata API answer has no publishedDatasourcesConnection (not the shape expected); "
                                 "nothing was written")
        nodes = _list(conn.get("nodes"), "data source")
        if not nodes:
            return "not_found", {}
        if len(nodes) > 1:
            return "ambiguous", {}
        node = nodes[0]
        if not isinstance(node, dict):
            raise IntegrityError("the Metadata API answer has a malformed data source; nothing was written")
        for k, v in _node_fields(node).items():
            fields.setdefault(k, []).extend(v)
        info = node["fieldsConnection"].get("pageInfo")
        if not isinstance(info, dict) or not isinstance(info.get("hasNextPage"), bool):
            raise IntegrityError("the Metadata API answer has no pageInfo (not the shape expected); nothing was written")
        if not info["hasNextPage"]:
            return "found", fields
        after = info.get("endCursor")
        if not isinstance(after, str) or not after:
            raise IntegrityError("the Metadata API answer has no endCursor (not the shape expected); nothing was written")
    raise LiveStop(f"stopped: {name!r} has more than {max_pages} pages of fields")


@dataclass
class LiveResult:
    """The table (columns ``COLUMNS``), the server host, when it was made, the status of each data source, and why
    the run stopped, if it did."""

    table: pd.DataFrame
    server: str
    generated_at: str
    statuses: Dict[str, str] = field(default_factory=dict)
    stopped: Optional[str] = None
    requests: int = 0


def lookup(datasources: List[dict], client: MetadataClient) -> LiveResult:
    """Sign in, ask the Metadata API about each published data source, sign out. Rows of data sources not reached
    because the run stopped have status ``not_queried``. Errors that mean "nothing can be trusted" (sign-in refused,
    API not enabled, wrong shape) are raised and nothing is returned."""
    rows: List[dict] = []
    statuses: Dict[str, str] = {}
    stopped = None
    answered = 0
    client.sign_in()
    try:
        for i, d in enumerate(datasources):
            try:
                status, found = _query_datasource(client, d["name"], client.config.max_pages)
            except LiveStop as e:
                if not answered and e.rate_limited:
                    raise RefusedError("the server answered 429; nothing was done (not retried)") from None
                if not answered:
                    raise
                stopped = str(e)
                rows.extend(offline_rows(datasources[i:]).to_dict("records"))
                for rest in datasources[i:]:
                    statuses[rest["name"]] = "not_queried"
                break
            answered += 1
            statuses[d["name"]] = status
            if status != "found":
                rows.extend(offline_rows([d], status).to_dict("records"))
                continue
            for f in d["fields"]:
                ups = found.get(f)
                if ups is None:
                    rows.append(_row(d["name"], f, "not_found"))
                elif not ups:
                    rows.append(_row(d["name"], f, "no_upstream", "server"))
                else:
                    rows.extend(_row(d["name"], f, "found", "server", db, t, c) for db, t, c in ups)
            if not d["fields"]:
                rows.append(_row(d["name"], "", "found"))
    finally:
        try:
            client.sign_out()
        except Exception as e:   # best effort: a failed sign-out is a warning, not an error
            import sys
            print("warning: sign-out failed (" + redact(type(e).__name__, client.secrets()) + "); the session ends by itself",
                  file=sys.stderr)
    return LiveResult(pd.DataFrame(rows, columns=COLUMNS), client.host,
                      now_utc(), statuses, stopped,
                      client.requests)


def exit_code(result: LiveResult) -> int:
    """7 when the run stopped, else 1 when a data source is ``not_found``, ``no_permission`` or ``ambiguous``, else 0."""
    from .errors import ExitCode
    if result.stopped:
        return int(ExitCode.PARTIAL)
    if any(s in DATASOURCE_FAILURES for s in result.statuses.values()):
        return int(ExitCode.FINDING)
    return int(ExitCode.OK)


def now_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def header_line(server: str, generated_at: str) -> str:
    """First line of the output: where the lineage came from and when (the host only; never a token name)."""
    return (f"# lineage from the Tableau Metadata API of {server}, generated_at {generated_at}; what the server's index said "
            "for this user's permissions; not checked in Tableau")
