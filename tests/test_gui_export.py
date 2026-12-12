"""The Export routes of the GUI server (GET /export/info, GET /export.zip): the zip's content, the confirm flag,
sanitize off and on, the busy lock, the error answer and its scrub, the Host check, the no-workbook state. Plain
http against the threaded test server; no browser (the page itself is in test_gui_export_browser.py)."""

from __future__ import annotations

import http.client
import io
import json
import re
import threading
import time
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from py_tbparse import webgui
from py_tbparse.parser import TwbParser

FIXTURE = Path(__file__).parent / "fixtures" / "test_for_wenjie.twb"
SQL_BOOK = (
    "<?xml version='1.0'?><workbook version='18.1'><datasources>"
    "<datasource name='Orders' caption='Orders'><connection class='sqlserver' server='db-prod-01.corp.example' "
    "dbname='Sales' username='alice'><relation type='text' name='Custom SQL Query'>SELECT secret_col FROM hidden_tbl"
    "</relation></connection><column datatype='integer' name='[Sales]' role='measure'/></datasource>"
    "</datasources><worksheets/></workbook>"
)


@pytest.fixture
def server():
    saved = dict(webgui._CONFIG)
    webgui._CONFIG.update(server_mode=False, allowed_hosts=frozenset())
    webgui._STATE["parser"] = None
    webgui._STATE["path"] = None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webgui.Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv.server_address
    finally:
        srv.shutdown()
        thread.join(timeout=2)
        webgui._STATE["parser"] = None
        webgui._STATE["path"] = None
        webgui._CONFIG.clear()
        webgui._CONFIG.update(saved)


def load(path):
    webgui._open_response(TwbParser(str(path)), str(path))


def get(addr, path, host=None, headers=None, wait=True):
    if wait and path.startswith("/export.zip"):
        wait_lock_free()
    conn = http.client.HTTPConnection(*addr, timeout=60)
    h = {"Host": host or f"{addr[0]}:{addr[1]}"}
    h.update(headers or {})
    conn.request("GET", path, headers=h)
    r = conn.getresponse()
    body = r.read()
    out = (r.status, dict(r.getheaders()), body)
    conn.close()
    return out


N_STRESS = 200


def wait_lock_free():
    """Poll up to 3 s (10 ms steps) until no export holds the build lock. The one shared wait for tests that
    export one after the other; the busy-lock and stress tests pass wait=False because they test the lock."""
    deadline = time.time() + 3
    while webgui._EXPORT_LOCK.locked() and time.time() < deadline:
        time.sleep(0.01)
    assert not webgui._EXPORT_LOCK.locked()


def zipped(body):
    return zipfile.ZipFile(io.BytesIO(body))


def test_no_workbook_loaded_is_a_clear_400(server):
    for path in ("/export/info", "/export.zip?confirm=1"):
        status, _, body = get(server, path)
        assert status == 400 and json.loads(body) == {"error": "No workbook loaded"}


def test_the_zip_needs_the_confirm_flag(server):
    load(FIXTURE)
    status, _, body = get(server, "/export.zip")
    assert status == 400 and "Confirm" in json.loads(body)["error"]
    assert get(server, "/export.zip?sanitize=1")[0] == 400


def test_download_content_and_name(server):
    load(FIXTURE)
    status, headers, body = get(server, "/export.zip?confirm=1")
    assert status == 200
    assert headers["Content-Type"] == "application/zip"
    assert int(headers["Content-Length"]) == len(body)
    assert re.search(r'filename="test_for_wenjie-export-\d{4}-\d{2}-\d{2}\.zip"', headers["Content-Disposition"])
    z = zipped(body)
    assert z.testzip() is None
    names = z.namelist()
    assert names[0] == "README.md" and names[-1] == "manifest.json"
    assert {"dictionary.md", "audit/findings.csv", "audit/findings.json", "tables/fields.csv", "tables/fields.json"} <= set(names)
    manifest = json.loads(z.read("manifest.json"))
    assert manifest["source"]["file_name"] == "test_for_wenjie.twb" and manifest["options"]["sanitize"] is False
    assert "unmasked" in manifest["sensitive_content"]
    assert z.read("tables/fields.csv").startswith(b"\xef\xbb\xbf")


def test_sanitize_off_keeps_the_sql_and_on_removes_it(tmp_path, server):
    book = tmp_path / "sql.twb"
    book.write_text(SQL_BOOK, encoding="utf-8")
    load(book)
    off = zipped(get(server, "/export.zip?confirm=1")[2])
    on_status, _, on_body = get(server, "/export.zip?confirm=1&sanitize=1")
    assert on_status == 200
    on = zipped(on_body)
    everything_off = b"".join(off.read(n) for n in off.namelist())
    everything_on = b"".join(on.read(n) for n in on.namelist())
    assert b"secret_col" in everything_off and b"db-prod-01" in everything_off
    assert b"secret_col" not in everything_on and b"db-prod-01" not in everything_on
    assert json.loads(on.read("manifest.json"))["sanitized"] is True
    assert json.loads(off.read("manifest.json"))["sanitized"] is False


def test_info_gives_name_zip_name_and_a_rough_size(server):
    load(FIXTURE)
    status, _, body = get(server, "/export/info")
    info = json.loads(body)
    assert status == 200 and info["name"] == "test_for_wenjie.twb"
    assert info["zip_name"].startswith("test_for_wenjie-export-") and info["zip_name"].endswith(".zip")
    real = len(get(server, "/export.zip?confirm=1")[2])
    assert real / 3 < info["approx_bytes"] < real * 3, (info["approx_bytes"], real)


def test_a_second_export_at_the_same_time_gets_409(server, monkeypatch):
    load(FIXTURE)
    started, release = threading.Event(), threading.Event()
    real = webgui.build_export_file

    def slow(parser, sanitize):
        started.set()
        assert release.wait(20)
        return real(parser, sanitize)

    monkeypatch.setattr(webgui, "build_export_file", slow)
    first = {}
    t = threading.Thread(target=lambda: first.update(r=get(server, "/export.zip?confirm=1")))
    t.start()
    assert started.wait(10)
    status, headers, body = get(server, "/export.zip?confirm=1", wait=False)
    assert status == 409 and "Another export" in json.loads(body)["error"] and "Retry-After" in headers
    release.set()
    t.join(30)
    assert first["r"][0] == 200
    wait_lock_free()
    assert get(server, "/export.zip?confirm=1")[0] == 200     # the lock is free again


def test_the_temp_file_is_closed_after_sending_and_after_a_failure(server, monkeypatch):
    load(FIXTURE)
    made = []
    real = webgui.build_export_file

    def spy(parser, sanitize):
        fh = real(parser, sanitize)
        made.append(fh)
        return fh

    monkeypatch.setattr(webgui, "build_export_file", spy)
    assert get(server, "/export.zip?confirm=1")[0] == 200
    deadline = time.time() + 5          # the server closes the file just after the last byte is on the wire
    while time.time() < deadline and not all(f.closed for f in made):
        time.sleep(0.02)
    assert made and all(f.closed for f in made)
    wait_lock_free()


def test_a_failing_build_is_a_500_without_a_path_and_frees_the_lock(server, monkeypatch):
    load(FIXTURE)

    def boom(fileobj_parser, fileobj, options=None):
        raise RuntimeError(f"[Errno 28] cannot write /srv/private/data/{FIXTURE.name} or C:\\Users\\alice\\x.twb "
                      f"in {webgui.tempfile.gettempdir()}/tbparse-export-abc123/tmp.xml")

    monkeypatch.setattr("py_tbparse.export.write_export", boom)
    status, _, body = get(server, "/export.zip?confirm=1")
    text = body.decode()
    assert status == 500 and "could not build the export" in json.loads(body)["error"]
    for secret in ("/srv/private", "alice", "tbparse-export-abc123", str(FIXTURE.parent), "Traceback"):
        assert secret not in text
    # an immediate retry, no waiting: the 500 is sent only after the lock is released, so none gets a 409
    statuses = [get(server, "/export.zip?confirm=1", wait=False)[0] for _ in range(60)]
    assert statuses == [500] * 60


def test_a_4xx_failure_is_scrubbed_too(server, monkeypatch):
    load(FIXTURE)

    def boom(parser, fileobj, options=None):
        raise OSError(f"cannot write {FIXTURE}")

    monkeypatch.setattr("py_tbparse.export.write_export", boom)
    status, _, body = get(server, "/export.zip?confirm=1")
    assert str(FIXTURE.parent) not in body.decode()


def test_sequential_exports_never_get_a_spurious_409(server):
    """A second request right after the first answer finished must find the lock free: the lock guards the
    build only and is released before the first byte is sent. No waiting between requests here, on purpose."""
    load(FIXTURE)
    bad = [i for i in range(N_STRESS) if get(server, "/export.zip?confirm=1", wait=False)[0] != 200]
    assert bad == []


def test_sequential_exports_under_cpu_load(server):
    import subprocess
    import sys

    procs = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(2)]
    try:
        load(FIXTURE)
        bad = [i for i in range(N_STRESS) if get(server, "/export.zip?confirm=1", wait=False)[0] != 200]
    finally:
        for p in procs:           # only the two this test started
            p.terminate()
            p.wait(5)
    assert bad == []


def test_scrub_removes_paths_by_shape():
    assert "/etc/passwd" not in webgui._export_scrub("failed on /etc/passwd now")
    assert "D:\\data" not in webgui._export_scrub("failed on D:\\data\\a.twb now")
    assert webgui._export_scrub("disk full") == "disk full"
    assert webgui._export_scrub("a/b and 12/3") == "a/b and 12/3"


def test_bad_host_and_cross_site_are_refused(server):
    load(FIXTURE)
    assert get(server, "/export.zip?confirm=1", host="evil.example.com")[0] == 403
    assert get(server, "/export/info", host="evil.example.com")[0] == 403
    status, _, body = get(server, "/export.zip?confirm=1", headers={"Sec-Fetch-Site": "cross-site"})
    assert status == 403 and b"PK" not in body[:2]
    assert get(server, "/export.zip?confirm=1", headers={"Sec-Fetch-Site": "same-origin"})[0] == 200


def test_origin_header_rules(server):
    load(FIXTURE)
    host = f"{server[0]}:{server[1]}"
    status, _, body = get(server, "/export.zip?confirm=1", headers={"Origin": "http://evil.example.com"})
    assert status == 403 and b"PK" not in body[:2]
    assert get(server, "/export.zip?confirm=1", headers={"Origin": "http://" + host})[0] == 200
    assert get(server, "/export.zip?confirm=1")[0] == 200            # neither header: curl and old tools


def test_server_mode_session_has_its_own_workbook(server):
    # In server mode a browser with no session has no workbook: the export is refused like every other read.
    webgui._CONFIG["server_mode"] = True
    status, _, body = get(server, "/export.zip?confirm=1")
    assert status == 400 and json.loads(body)["error"] == "No workbook loaded"


def test_navigation_requests_of_the_browser_are_served(server):
    # The page downloads with a same-origin iframe navigation; a typed or bookmarked address is "none".
    load(FIXTURE)
    host = f"{server[0]}:{server[1]}"
    nav = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "same-origin"}
    status, headers, body = get(server, "/export.zip?confirm=1", headers=nav)
    assert status == 200 and body[:2] == b"PK" and headers["Content-Type"] == "application/zip"
    assert "attachment" in headers["Content-Disposition"]
    top = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "none"}
    assert get(server, "/export.zip?confirm=1", headers=top)[0] == 200
    same_with_origin = dict(nav, Origin="http://" + host)
    assert get(server, "/export.zip?confirm=1", headers=same_with_origin)[0] == 200


@pytest.mark.parametrize("site", ["cross-site", "same-site", "Cross-Site"])
def test_navigation_from_another_site_is_refused(server, site):
    load(FIXTURE)
    nav = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": site}
    status, _, body = get(server, "/export.zip?confirm=1", headers=nav)
    assert status == 403 and body[:2] != b"PK"
    assert "error" in json.loads(body)
    # and the build lock is untouched by a refused request
    assert not webgui._EXPORT_LOCK.locked()


def test_token_sets_the_started_cookie_and_a_bad_token_does_not(server):
    load(FIXTURE)
    _, headers, _ = get(server, "/export.zip?confirm=1&token=abcDEF123456")
    assert headers["Set-Cookie"].startswith("tbparse-export-started=abcDEF123456;")
    assert "SameSite=Strict" in headers["Set-Cookie"]
    for bad in ("x", "a;b=c%3Bdomain", "ab%0d%0aSet-Cookie:x", "a" * 41, ""):
        _, headers, body = get(server, "/export.zip?confirm=1&token=" + bad)
        assert "tbparse-export-started" not in headers.get("Set-Cookie", "") and body[:2] == b"PK"


def test_error_answers_set_no_started_cookie_and_the_409_stays_readable(server, monkeypatch):
    load(FIXTURE)
    assert get(server, "/export.zip?token=abcDEF123456", wait=False)[1].get("Set-Cookie") is None      # no confirm: 400
    assert webgui._EXPORT_LOCK.acquire(blocking=False)
    try:
        status, headers, body = get(server, "/export.zip?confirm=1&token=abcDEF123456", wait=False)
    finally:
        webgui._EXPORT_LOCK.release()
    assert status == 409 and "Set-Cookie" not in headers and headers["Content-Type"].startswith("application/json")
    assert json.loads(body)["error"] == "Another export is running. Try again in a moment."


def test_server_mode_navigation_rules_are_unchanged(server):
    webgui._CONFIG["server_mode"] = True
    nav = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "cross-site"}
    assert get(server, "/export.zip?confirm=1", headers=nav)[0] == 403
    nav["Sec-Fetch-Site"] = "same-origin"
    status, _, body = get(server, "/export.zip?confirm=1", headers=nav)
    assert status == 400 and json.loads(body)["error"] == "No workbook loaded"       # no session yet, as before
