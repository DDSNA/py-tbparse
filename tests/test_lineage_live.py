"""`py-tbparse lineage WORKBOOK --live` (docs/live-lookup.md, docs/specs/live-lookup.md).

Every test talks to a fake server on 127.0.0.1 (tests/live_fake.py) that answers from hand-written fixtures. That
proves the client code, not what a real Tableau Server or Cloud site sends. No test contacts any other host and no
test needs a token: the token below is a made-up string."""

import json
import socket
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from live_fake import NAME, SECRET, Fake, Reply, by_name, fixture  # noqa: E402

from py_tbparse import cli, live  # noqa: E402
from py_tbparse.errors import RefusedError, UsageError  # noqa: E402

HERE = Path(__file__).parent
WB = str(HERE / "fixtures" / "live" / "handmade-not-from-tableau-sqlproxy.twb")
WENJIE = str(HERE / "fixtures" / "test_for_wenjie.twb")

SALES, CUSTOMERS = "Sales Data", "Customers"
BOTH = by_name({(SALES, None): Reply(200, fixture("graphql_sales_found.json")),
                (CUSTOMERS, None): Reply(200, fixture("graphql_customers_found.json"))})


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("TABLEAU_PAT_NAME", NAME)
    monkeypatch.setenv("TABLEAU_PAT_SECRET", SECRET)
    monkeypatch.setenv("PY_TBPARSE_LIVE_TEST_ALLOW_HTTP_LOOPBACK", "1")
    for v in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    sleeps = []
    monkeypatch.setattr(live, "_default_sleep", sleeps.append)
    return sleeps


def call(argv):
    try:
        return cli.main([str(a) for a in argv])
    except SystemExit as e:          # argparse: usage errors
        return e.code


def run(capsys, fake, *extra, workbook=WB, server=None):
    argv = ["lineage", workbook, "--live", "--server", server or fake.url, "--site", "demo", "--delay", "0",
            "--timeout", "5", "-f", "json", *extra]
    code = call(argv)
    out, err = capsys.readouterr()
    return code, out, err


def rows(out):
    return json.loads(out)["rows"]


def test_found_lists_each_field_with_its_upstream_table(capsys):
    with Fake(graphql=BOTH) as f:
        code, out, err = run(capsys, f)
    assert code == 0, err
    data = json.loads(out)
    assert data["server"].startswith("127.0.0.1:") and data["complete"] is True and data["generated_at"].endswith("Z")
    by = {(r["datasource"], r["field"]): r for r in data["rows"]}
    assert by[(SALES, "Order ID")] == {"datasource": SALES, "field": "Order ID", "upstream_database": "warehouse",
                                       "upstream_table": "public.orders", "upstream_column": "order_id",
                                       "source": "server", "status": "found"}
    assert by[(CUSTOMERS, "Customer Name")]["upstream_table"] == "customers"       # no schema: the bare table
    assert by[(SALES, "Margin Calc")]["status"] == "no_upstream"                     # a calculation on the server
    assert by[(SALES, "Ghost Field")]["status"] == "not_found"                       # the server does not list it
    assert by[(SALES, "Ghost Field")]["source"] == "workbook"
    # a field-level gap is not a finding: only a whole data source that is missing is
    assert "contacting 127.0.0.1" in err and "read-only" in err


def test_the_requests_are_exactly_sign_in_one_query_per_data_source_and_sign_out(capsys):
    with Fake(graphql=BOTH) as f:
        run(capsys, f)
    seen = f.seen
    assert [(m, p) for m, p, _, _ in seen] == [
        ("POST", "/api/3.21/auth/signin"), ("POST", "/api/metadata/graphql"), ("POST", "/api/metadata/graphql"),
        ("POST", "/api/3.21/auth/signout")]
    signin, q1, q2, signout = seen
    assert signin[3]["credentials"]["site"] == {"contentUrl": "demo"}
    assert "x-tableau-auth" not in signin[2]
    assert q1[2]["x-tableau-auth"] == "session-token-fixture-1" == signout[2]["x-tableau-auth"]
    assert signin[2]["user-agent"].startswith("py-tbparse/") and "github.com/DDSNA/py-tbparse" in signin[2]["user-agent"]
    assert {q1[3]["variables"]["name"], q2[3]["variables"]["name"]} == {SALES, CUSTOMERS}
    assert "mutation" not in q1[3]["query"].lower()


@pytest.mark.parametrize("fixture_name,status", [("graphql_empty.json", "not_found"), ("graphql_permission.json", "no_permission")])
def test_a_missing_or_invisible_data_source_is_a_finding(capsys, fixture_name, status):
    with Fake(graphql=by_name({(SALES, None): Reply(200, fixture(fixture_name)),
                               (CUSTOMERS, None): Reply(200, fixture("graphql_customers_found.json"))})) as f:
        code, out, err = run(capsys, f)
    assert code == 1
    assert {r["status"] for r in rows(out) if r["datasource"] == SALES} == {status}
    assert {r["status"] for r in rows(out) if r["datasource"] == CUSTOMERS} == {"found"}


def test_two_data_sources_with_the_same_name_are_ambiguous(capsys):
    node = json.loads(fixture("graphql_sales_found.json"))["data"]["publishedDatasourcesConnection"]["nodes"][0]
    two = {"data": {"publishedDatasourcesConnection": {"nodes": [node, node]}}}
    with Fake(graphql=by_name({(SALES, None): Reply(200, two),
                               (CUSTOMERS, None): Reply(200, fixture("graphql_customers_found.json"))})) as f:
        code, out, _ = run(capsys, f)
    assert code == 1 and {r["status"] for r in rows(out) if r["datasource"] == SALES} == {"ambiguous"}


def test_fields_on_a_second_page_are_followed_by_cursor(capsys):
    with Fake(graphql=by_name({(SALES, None): Reply(200, fixture("graphql_page1.json")),
                               (SALES, "cursor-1"): Reply(200, fixture("graphql_page2.json")),
                               (CUSTOMERS, None): Reply(200, fixture("graphql_customers_found.json"))})) as f:
        code, out, _ = run(capsys, f)
    got = {r["field"]: r["status"] for r in rows(out) if r["datasource"] == SALES}
    assert got["Order ID"] == "found" and got["Sales"] == "found"
    assert [s[3]["variables"]["after"] for s in f.paths("graphql")][:2] == [None, "cursor-1"]


def test_the_page_cap_stops_the_run_with_a_partial_result(capsys):
    endless = Reply(200, fixture("graphql_page1.json"))
    with Fake(graphql=by_name({(SALES, None): endless, (SALES, "cursor-1"): endless})) as f:
        code, out, err = run(capsys, f, "--max-requests", "100")
        # with only the sales source answering forever and nothing answered yet, this is a stop with no answer: 3
    assert code == 3 and "pages of fields" in err


# -- failures ---------------------------------------------------------------------------------------

def test_sign_in_refused_is_5_and_nothing_else_is_sent(capsys, tmp_path):
    out_file = tmp_path / "o.json"
    with Fake(signin=[Reply(401, {"error": {"detail": f"bad token {SECRET}"}})]) as f:
        code, out, err = run(capsys, f, "-o", str(out_file))
    assert code == 5 and "refused the sign-in" in err and "HTTP 401" in err
    assert len(f.seen) == 1 and not out_file.exists()
    assert SECRET not in out + err and NAME not in out + err


def test_sign_in_404_names_the_server_or_site(capsys):
    with Fake(signin=[Reply(404, b"{}")]) as f:
        code, _, err = run(capsys, f)
    assert code == 5 and "server or the site was not found" in err


def test_metadata_api_not_enabled_is_5_with_the_admin_sentence(capsys):
    with Fake(graphql=[Reply(404, b"{}")]) as f:
        code, out, err = run(capsys, f)
    assert code == 5 and "ask the server admin to enable the Metadata API" in err and out == ""
    assert f.paths("signout"), "the session is still closed"


def test_graphql_forbidden_is_5(capsys):
    with Fake(graphql=[Reply(403, b"{}")]) as f:
        code, _, err = run(capsys, f)
    assert code == 5 and "HTTP 403" in err


def test_a_400_means_not_the_shape_expected_6(capsys):
    with Fake(graphql=[Reply(400, b"{}")]) as f:
        code, _, err = run(capsys, f)
    assert code == 6


def test_429_after_one_answer_is_a_partial_table_and_exit_7_without_a_retry(capsys):
    h = by_name({(SALES, None): Reply(200, fixture("graphql_sales_found.json")), (CUSTOMERS, None): Reply(429, b"{}")})
    with Fake(graphql=h) as f:
        code, out, err = run(capsys, f)
    assert code == 7
    data = json.loads(out)
    assert data["complete"] is False
    assert {r["status"] for r in data["rows"] if r["datasource"] == CUSTOMERS} == {"not_queried"}
    assert any(r["status"] == "found" for r in data["rows"] if r["datasource"] == SALES)
    assert "429" in err and "not queried: Customers" in err
    assert len(f.paths("graphql")) == 2, "a 429 is never retried"
    assert f.paths("signout")


def test_429_before_any_answer_is_a_refusal(capsys):
    with Fake(graphql=[Reply(429, b"{}")]) as f:
        code, out, err = run(capsys, f)
    assert code == 5 and out == "" and len(f.paths("graphql")) == 1


def test_a_500_then_a_200_uses_one_retry_with_the_first_backoff(capsys, env):
    seq = [Reply(500, b"oops"), Reply(200, fixture("graphql_sales_found.json")),
           Reply(200, fixture("graphql_customers_found.json"))]
    with Fake(graphql=seq) as f:
        code, out, err = run(capsys, f)
    assert code == 0 and len(f.paths("graphql")) == 3
    assert 1.0 in env and 3.0 not in env


def test_three_500s_hit_the_retry_cap_and_exit_3_when_nothing_was_answered(capsys, env):
    with Fake(graphql=[Reply(500, b"oops")]) as f:
        code, out, err = run(capsys, f)
    assert code == 3 and len(f.paths("graphql")) == 3 and [s for s in env if s >= 1] == [1.0, 3.0]
    assert "gave up after 2 retries" in err and "Traceback" not in err and out == ""


def test_a_timeout_is_retried_twice_then_stops(capsys):
    with Fake(graphql=[Reply(200, fixture("graphql_sales_found.json"), wait=1.5)]) as f:
        code, out, err = run(capsys, f, "--timeout", "0.2")
    assert code == 3 and "timed out" in err
    assert len(f.paths("graphql")) == 3


@pytest.mark.parametrize("body,what", [(b"<html>not json</html>", "not JSON"), (fixture("graphql_missing_key.json"), "shape")])
def test_an_unexpected_answer_is_integrity_6_and_nothing_is_written(capsys, tmp_path, body, what):
    out_file = tmp_path / "o.csv"
    with Fake(graphql=[Reply(200, body)]) as f:
        code, out, err = run(capsys, f, "-o", str(out_file))
    assert code == 6 and "nothing was written" in err and not out_file.exists()


def test_sign_in_answer_without_a_token_is_6(capsys):
    with Fake(signin=[Reply(200, {"credentials": {}})]) as f:
        code, _, err = run(capsys, f)
    assert code == 6 and not f.paths("graphql")


def test_a_redirect_is_never_followed(capsys):
    with Fake() as other:
        with Fake(signin=[Reply(302, b"", {"Location": other.url + "/api/3.21/auth/signin"})]) as f:
            code, _, err = run(capsys, f)
        assert code == 5 and other.seen == []


def test_the_request_cap_stops_a_run_part_way(capsys):
    with Fake(graphql=BOTH) as f:
        code, out, err = run(capsys, f, "--max-requests", "2")
    assert code == 7 and "request cap of 2" in err and len(f.seen) <= 3


# -- usage, refusals before anything is sent -----------------------------------------------------------

def test_http_is_refused_without_the_test_switch(capsys, monkeypatch):
    monkeypatch.delenv("PY_TBPARSE_LIVE_TEST_ALLOW_HTTP_LOOPBACK")
    with Fake() as f:
        code, _, err = run(capsys, f)
        assert code == 5 and "over http" in err and f.seen == []


def test_http_to_any_other_host_is_refused_even_with_the_test_switch(capsys):
    code = call(["lineage", WB, "--live", "--server", "http://tableau.example.invalid"])
    _, err = capsys.readouterr()
    assert code == 5 and "over http" in err


@pytest.mark.parametrize("server", ["tableau.example.com", "ftp://x.example.com", "https://user:pw@x.example.com",
                                    "https://x.example.com/?a=b"])
def test_a_bad_server_is_a_usage_error(capsys, server):
    assert call(["lineage", WB, "--live", "--server", server]) == 2
    assert "error:" in capsys.readouterr().err


def test_missing_token_variables_are_a_usage_error_naming_the_variables_only(capsys, monkeypatch):
    monkeypatch.delenv("TABLEAU_PAT_SECRET")
    with Fake() as f:
        code, _, err = run(capsys, f)
        assert code == 2 and "TABLEAU_PAT_SECRET" in err and NAME not in err and f.seen == []


def test_live_without_server_is_usage(capsys):
    assert call(["lineage", WB, "--live"]) == 2
    assert "--server" in capsys.readouterr().err


def test_there_is_no_flag_for_the_token(capsys):
    for flag in ("--token", "--secret", "--token-secret", "--token-name", "--pat"):
        assert call(["lineage", WB, "--live", "--server", "https://x.example.com", flag, "x"]) == 2
    capsys.readouterr()


def test_live_options_without_live_are_usage(capsys):
    assert call(["lineage", WB, "--server", "https://x.example.com"]) == 2
    assert call(["lineage", WB, "--live", "--server", "https://x.example.com", "--timeout", "500"]) == 2


def test_a_workbook_with_no_published_data_source_sends_nothing(capsys):
    with Fake() as f:
        code, out, err = run(capsys, f, workbook=WENJIE)
        assert code == 0 and f.seen == [] and "no published data source" in err and rows(out) == []


def test_too_many_data_sources_is_refused_before_sending(capsys):
    with Fake() as f:
        code, _, err = run(capsys, f, "--max-datasources", "1")
        assert code == 2 and f.seen == [] and "--max-datasources" in err


def test_an_existing_output_is_refused_before_any_request(capsys, tmp_path):
    out_file = tmp_path / "keep.csv"
    out_file.write_text("keep")
    with Fake() as f:
        code, _, err = run(capsys, f, "-o", str(out_file))
        assert code == 5 and "already exists" in err and f.seen == [] and out_file.read_text() == "keep"


def test_a_missing_workbook_is_4(capsys):
    with Fake() as f:
        code, _, _ = run(capsys, f, workbook=str(HERE / "nope.twb"))
        assert code == 4 and f.seen == []


# -- formats and offline ---------------------------------------------------------------------------------

def test_table_and_csv_start_with_a_line_that_says_where_the_lineage_came_from(capsys):
    for fmt in ("table", "csv"):
        with Fake(graphql=BOTH) as f:
            code = call(["lineage", WB, "--live", "--server", f.url, "--delay", "0", "-f", fmt])
        first = capsys.readouterr().out.splitlines()[0]
        assert code == 0 and first.startswith("# lineage from the Tableau Metadata API of 127.0.0.1:") and "generated_at 20" in first
        assert "fixture" not in first          # never the token name


def test_without_live_nothing_is_sent_and_every_row_says_not_queried(capsys, monkeypatch):
    calls = []
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, lambda *a, **k: calls.append(name))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: calls.append("getaddrinfo"))
    assert call(["lineage", WB, "-f", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert calls == [] and data["server"] is None
    assert {r["status"] for r in data["rows"]} == {"not_queried"} and len(data["rows"]) == 5


# -- the client's allow list --------------------------------------------------------------------------------

def test_the_client_can_only_build_the_three_allowed_requests():
    c = live.MetadataClient(live.LiveConfig("http://127.0.0.1:1"), live.Credentials("n", "s"), allow_http_loopback=True)
    for method, path in [("GET", "/api/3.21/auth/signin"), ("DELETE", "/api/3.21/sites/x"), ("PUT", "/api/metadata/graphql"),
                         ("POST", "/api/3.21/sites"), ("POST", "/api/3.21/workbooks/1/data"), ("POST", "/api/metadata/graphqlx"),
                         ("POST", "/api/3.21/auth/signin/../signout"), ("POST", "/")]:
        with pytest.raises(live.RequestNotAllowed):
            c._check_allowed(method, path)
    for path in ("/api/3.21/auth/signin", "/api/3.21/auth/signout", "/api/metadata/graphql"):
        c._check_allowed("POST", path)
    with pytest.raises(live.RequestNotAllowed):
        c._call("/api/3.21/sites")
    assert c.requests == 0, "a refused request is never counted or sent"


def test_http_is_only_allowed_for_127_0_0_1_and_only_by_the_test_parameter():
    with pytest.raises(RefusedError):
        live.check_server("http://127.0.0.1:5")
    with pytest.raises(RefusedError):
        live.check_server("http://localhost:5", allow_http_loopback=True)
    assert live.check_server("https://tableau.example.com/", False) == "https://tableau.example.com"
    assert live.check_server("http://127.0.0.1:5", True) == "http://127.0.0.1:5"


# -- the secret --------------------------------------------------------------------------------------------

def test_the_secret_appears_nowhere_even_when_the_server_echoes_it(capsys, tmp_path, caplog, monkeypatch):
    """The fake echoes the token name, the secret and the session token in its error bodies; none may reach stdout,
    stderr, the log or the output file."""
    import logging
    caplog.set_level(logging.DEBUG)
    echo = f"name={NAME} secret={SECRET} token=session-token-fixture-1"
    out_file = tmp_path / "o.json"
    cases = [
        Fake(signin=[Reply(401, {"error": echo})]),
        Fake(graphql=[Reply(500, echo.encode())]),
        Fake(graphql=[Reply(200, {"data": None, "errors": [{"message": echo, "extensions": {"code": "SOMETHING"}}]})]),
        Fake(graphql=[Reply(200, echo.encode())]),
        Fake(graphql=[Reply(403, echo.encode())]),
        Fake(graphql=BOTH),
    ]
    for i, fake in enumerate(cases):
        with fake as f:
            code, out, err = run(capsys, f, "-o", str(out_file) + str(i))
        blob = out + err + caplog.text + (Path(str(out_file) + str(i)).read_text(encoding="utf-8") if Path(str(out_file) + str(i)).exists() else "")
        for secret in (SECRET, NAME, "session-token-fixture-1"):
            assert secret not in blob, (i, code, secret)


def test_a_crash_inside_the_client_prints_no_secret_and_no_source_lines(capsys, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError(f"explode {SECRET} and {NAME}")
    monkeypatch.setattr(live, "lookup", boom)
    with Fake() as f:
        code, out, err = run(capsys, f)
    assert code == 3 and "internal error: RuntimeError" in err and "[hidden]" in err
    assert SECRET not in out + err and NAME not in out + err
    assert "raise RuntimeError" not in err, "only file, line and function are printed, never source lines"


def test_a_chained_cause_is_not_printed(capsys, monkeypatch):
    def boom(*a, **k):
        try:
            raise KeyError(SECRET)
        except KeyError as e:
            raise ValueError("wrapped") from e
    monkeypatch.setattr(live, "lookup", boom)
    with Fake() as f:
        code, out, err = run(capsys, f)
    assert SECRET not in out + err


def test_credentials_and_client_show_nothing_in_repr_str_or_pickle():
    import pickle
    c = live.Credentials(NAME, SECRET)
    client = live.MetadataClient(live.LiveConfig("http://127.0.0.1:1"), c, allow_http_loopback=True)
    for text in (repr(c), str(c), repr(client), f"{c!r} {client!r}"):
        assert SECRET not in text and NAME not in text
    with pytest.raises(TypeError):
        pickle.dumps(c)


def test_redact_replaces_every_value_longest_first():
    assert live.redact("a abc b", ["a", "abc"]) == "[hidden] [hidden] b"


def test_the_token_is_read_from_the_environment_only():
    import inspect
    assert [p for p in inspect.signature(live.Credentials.from_environment).parameters] == ["environ"]
    with pytest.raises(UsageError) as e:
        live.Credentials.from_environment({})
    assert "TABLEAU_PAT_NAME" in str(e.value) and "TABLEAU_PAT_SECRET" in str(e.value)


# -- offline by default ---------------------------------------------------------------------------------------

CHILD = """
import socket, sys
def refuse(*a, **k):
    raise AssertionError("a socket was used")
socket.socket.connect = refuse
socket.socket.connect_ex = refuse
socket.create_connection = refuse
socket.getaddrinfo = refuse
import py_tbparse, py_tbparse.cli, py_tbparse.webgui
assert "py_tbparse.live" not in sys.modules, "the network module was imported with the package"
print("ok")
"""


def test_importing_the_package_opens_no_socket_and_loads_no_network_module():
    r = subprocess.run([sys.executable, "-I", "-c", CHILD], capture_output=True, text=True, timeout=120,
                       env={**{k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH", "TEMP", "TMP")},
                            "PYTHONPATH": str(HERE.parent)})
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr


def test_no_existing_command_makes_a_network_call(capsys, monkeypatch, tmp_path):
    calls = []

    def record(name):
        def f(*a, **k):
            calls.append(name)
            raise AssertionError(f"network call: {name}")
        return f

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, record(name))
    for name in ("create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, record(name))
    other = tmp_path / "copy.twb"
    other.write_bytes(Path(WENJIE).read_bytes())
    commands = [
        [WENJIE], [WENJIE, "fields", "-f", "csv"], [WENJIE, "published-refs"], [WENJIE, "graph"], [WENJIE, "validate"],
        [WENJIE, "tables"], ["diff", WENJIE, str(other)], ["diff-xml", WENJIE, str(other)], ["batch", str(HERE / "fixtures")],
        ["audit", WENJIE, "--fail-on", "never"], ["docs", WENJIE], ["dictionary", WENJIE], ["prune", WENJIE],
        ["rename", WENJIE],
        ["lineage", WB], ["lineage", WENJIE],
    ]
    for argv in commands:
        try:
            call(argv)
        except SystemExit:
            pass
        capsys.readouterr()
    assert calls == []


def test_the_live_module_is_only_imported_by_the_lineage_command():
    import re
    src = (HERE.parent / "py_tbparse").glob("*.py")
    importers = [p.name for p in src if p.name != "live.py" and re.search(r"^\s*(from \.live|from \. import live|import py_tbparse\.live)", p.read_text(encoding="utf-8"), re.M)]
    assert importers == ["cli.py"]
    text = (HERE.parent / "py_tbparse" / "cli.py").read_text(encoding="utf-8")
    top = text.split("def build_arg_parser", 1)[0]
    assert "live" not in top.replace("lineage", ""), "cli.py must import the live module inside the command only"
