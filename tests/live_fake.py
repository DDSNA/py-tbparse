"""A fake Tableau server on 127.0.0.1 for the live-lineage tests (docs/live-lookup.md).

It answers from hand-written fixtures in tests/fixtures/live/. It proves that the client code parses the shapes
the documentation describes and handles the failures listed; it does NOT prove how a real Tableau Server or
Cloud site answers. Nothing here, and no test, contacts any other host."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FIX = Path(__file__).parent / "fixtures" / "live"
NAME, SECRET = "fixture-token-name", "fixture-secret-VALUE-123"


def fixture(name):
    return (FIX / name).read_bytes()


class Reply:
    def __init__(self, status=200, body=b"{}", headers=None, wait=0.0):
        self.status, self.headers, self.wait = status, dict(headers or {}), wait
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()


class Fake:
    """``signin``, ``signout`` and ``graphql`` are lists of ``Reply`` (consumed in order, the last one repeats) or, for
    ``graphql``, a function ``(variables) -> Reply``."""

    def __init__(self, signin=None, graphql=None, signout=None):
        self.signin = signin or [Reply(200, fixture("signin_ok.json"))]
        self.graphql = graphql
        self.signout = signout or [Reply(204, b"")]
        self.seen = []                      # (method, path, headers dict, body dict or None)
        self._count = {"signin": 0, "graphql": 0, "signout": 0}
        self._lock = threading.Lock()
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = None
                with fake._lock:
                    fake.seen.append((method, self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                    kind = ("signin" if self.path.endswith("/auth/signin") else "signout" if self.path.endswith("/auth/signout")
                            else "graphql" if self.path == "/api/metadata/graphql" else None)
                    if kind is None:
                        rep = Reply(404, b"{}")
                    else:
                        i = fake._count[kind]
                        fake._count[kind] += 1
                        src = getattr(fake, kind)
                        rep = src(body["variables"]) if callable(src) else src[min(i, len(src) - 1)]
                if rep.wait:
                    threading.Event().wait(rep.wait)
                self.send_response(rep.status)
                for k, v in rep.headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(rep.body)))
                self.end_headers()
                try:
                    self.wfile.write(rep.body)
                except OSError:
                    pass

            def do_POST(self):
                self._answer("POST")

            do_GET = do_PUT = do_DELETE = do_POST

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()

    def paths(self, kind):
        return [s for s in self.seen if s[1].endswith(kind)]


def by_name(mapping):
    """graphql handler: the answer depends on the data source name asked for (and on the cursor)."""
    def handler(variables):
        key = (variables["name"], variables.get("after"))
        return mapping.get(key) or mapping[(variables["name"], None)]
    return handler
