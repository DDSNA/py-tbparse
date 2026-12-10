"""The route tables in webgui: a registered route is dispatched only after the Host check (GET and POST) and
the Origin check (POST); an unregistered path still reaches the older if-chain; a handler's exception is the
standard error answer. Pure http against the threaded test server, no browser."""

from __future__ import annotations

import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from py_tbparse import webgui

PATH = "/_test/route"


@pytest.fixture
def server():
    saved = dict(webgui._CONFIG)
    webgui._CONFIG.update(server_mode=False, allowed_hosts=frozenset())
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webgui.Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv.server_address
    finally:
        srv.shutdown()
        thread.join(timeout=2)
        webgui._CONFIG.clear()
        webgui._CONFIG.update(saved)


@pytest.fixture
def routes(monkeypatch):
    def ok(handler, qs):
        handler._send_json({"ok": True, "q": qs.get("x", [""])[0]})

    def boom(handler, qs):
        raise RuntimeError("secret /srv/data/path.twb")

    for table in (webgui._GET_ROUTES, webgui._POST_ROUTES):
        monkeypatch.setitem(table, PATH, ok)
        monkeypatch.setitem(table, PATH + "-boom", boom)


def call(addr, method, path, host=None, origin="same", body=b""):
    h = host or f"{addr[0]}:{addr[1]}"
    headers = {"Host": h, "Content-Length": str(len(body))}
    if origin == "same":
        headers["Origin"] = f"http://{h}"
    elif origin:
        headers["Origin"] = origin
    conn = http.client.HTTPConnection(*addr, timeout=10)
    conn.request(method, path, body=body, headers=headers)
    r = conn.getresponse()
    raw = r.read()
    conn.close()
    return r.status, raw


def test_tables_hold_only_the_real_routes_on_import():
    import subprocess
    import sys
    out = subprocess.run(
        [sys.executable, "-c", "from py_tbparse import webgui as w; print(sorted(w._GET_ROUTES), sorted(w._POST_ROUTES))"],
        capture_output=True, text=True, check=True).stdout
    assert out.strip() == "['/export.zip', '/export/info'] []"   # the Export page's two routes; no test route leaks in


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_registered_route_answers(server, routes, method):
    status, raw = call(server, method, PATH + "?x=1")
    assert status == 200 and json.loads(raw) == {"ok": True, "q": "1"}


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_bad_host_is_refused_before_the_route(server, routes, method):
    status, raw = call(server, method, PATH, host="evil.example.com")
    assert status == 403 and b"Host" in raw and b"ok" not in raw
    # the same refusal an unregistered path gets
    assert (status, raw) == call(server, method, "/_test/none", host="evil.example.com")


def test_bad_origin_is_refused_before_the_route(server, routes):
    status, raw = call(server, "POST", PATH, origin="http://evil.example.com")
    assert status == 403 and json.loads(raw) == {"error": "cross-origin request rejected"}


def test_unregistered_paths_reach_the_legacy_chain(server, routes):
    assert call(server, "GET", "/tables")[0] == 200
    assert call(server, "GET", "/healthz") == (200, b"ok")
    assert call(server, "POST", "/_test/none")[0] == 404


def test_known_route_is_byte_identical_with_and_without_a_route_table(server, routes, monkeypatch):
    with_routes = call(server, "GET", "/tables")
    monkeypatch.setattr(webgui, "_GET_ROUTES", {})
    monkeypatch.setattr(webgui, "_POST_ROUTES", {})
    assert call(server, "GET", "/tables") == with_routes


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_handler_exception_is_the_standard_error(server, routes, method):
    status, raw = call(server, method, PATH + "-boom")
    text = raw.decode()
    assert status == 500
    assert json.loads(raw)["error"].startswith("could not complete this")
    assert "Traceback" not in text and 'File "' not in text
