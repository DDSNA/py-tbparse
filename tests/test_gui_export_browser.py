"""The Export page in real Chromium: both entry points, the confirm gate, the download, sanitize, the building
and error states, 1366 and 375 px wide, light and dark, and the page with no workbook open.

Skipped when Chromium cannot start; a skip is not a pass."""

from __future__ import annotations

import io
import json
import os
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_gui_browser import _load, _open, new_page, wait_settled  # noqa: E402,F401  (helpers and fixtures shared with the other GUI tests)
from test_gui_a11y import failures  # noqa: E402
from test_gui_layout_preview import THEME_IDS  # noqa: E402

FIXTURE = str(Path(__file__).parent / "fixtures" / "test_for_wenjie.twb")


def _export_page(page):
    _load(page, FIXTURE)
    _open(page, "export")
    page.wait_for_selector("#exportPage", timeout=10_000)
    wait_settled(page)


def _download(page):
    with page.expect_download(timeout=30_000) as dl:
        page.click("#exportGo")
    return dl.value


def test_the_sidebar_entry_opens_the_page_and_the_button_is_gated_by_the_checkbox(page):
    _export_page(page)
    assert page.inner_text("#viewTitle") == "Export"
    assert page.locator("#exportGo").is_disabled()
    assert "not masked" in page.inner_text("#exportNotice") or "unmasked" in page.inner_text("#exportNotice").lower() or "None of it is masked" in page.inner_text("#exportNotice")
    page.check("#exportConfirm")
    assert page.locator("#exportGo").is_enabled()
    page.uncheck("#exportConfirm")
    assert page.locator("#exportGo").is_disabled()
    assert page.locator("#exportSanitize").is_checked() is False
    assert page.locator("#exportCaveats").is_hidden()
    page.check("#exportSanitize")
    assert page.locator("#exportCaveats").is_visible() and "not a guarantee" in page.inner_text("#exportCaveats")
    assert page.inner_text("#exportFor").endswith("test_for_wenjie.twb")
    assert page.inner_text("#exportSize").startswith("Size of the zip: about ")
    assert page.get_attribute("a[href*='gui.md#export']", "rel") == "noopener noreferrer"
    assert page.js_errors == []


def test_download_gives_the_zip_with_the_expected_name_and_members(page, tmp_path):
    _export_page(page)
    page.check("#exportConfirm")
    d = _download(page)
    assert d.suggested_filename.startswith("test_for_wenjie-export-") and d.suggested_filename.endswith(".zip")
    target = tmp_path / "out.zip"
    d.save_as(str(target))
    z = zipfile.ZipFile(target)
    assert z.testzip() is None and z.namelist()[-1] == "manifest.json"
    assert json.loads(z.read("manifest.json"))["options"]["sanitize"] is False
    page.wait_for_function("() => document.getElementById('exportState').textContent.includes('your browser is saving')")
    assert "Downloaded" not in page.inner_text("#exportState")     # never claims the saving is finished
    assert page.locator("#exportFrame").count() == 0
    assert page.locator("#exportGo").is_enabled()
    assert page.js_errors == []


def test_sanitize_checkbox_is_sent(page, tmp_path):
    _export_page(page)
    page.check("#exportConfirm")
    page.check("#exportSanitize")
    d = _download(page)
    target = tmp_path / "s.zip"
    d.save_as(str(target))
    assert json.loads(zipfile.ZipFile(target).read("manifest.json"))["sanitized"] is True


def test_building_state_while_the_server_works(page):
    _export_page(page)
    page.check("#exportConfirm")
    release = {}

    def hold(route):
        release["route"] = route          # keep the request pending: the page must show "Building ..."

    page.route("**/export.zip*", hold)
    page.click("#exportGo")
    page.wait_for_function("() => document.getElementById('exportGo').textContent === 'Building ...'")
    assert page.locator("#exportGo").is_disabled()
    assert page.get_attribute("#exportGo", "aria-busy") == "true"
    assert "Building the zip" in page.inner_text("#exportState")
    release["route"].continue_()
    page.wait_for_function("() => document.getElementById('exportGo').textContent === 'Download zip'")


def test_the_error_state_shows_the_servers_words(page):
    _export_page(page)
    page.check("#exportConfirm")
    page.route("**/export.zip*", lambda route: route.fulfill(
        status=409, content_type="application/json", body=json.dumps({"error": "Another export is running. Try again in a moment."})))
    page.click("#exportGo")
    page.wait_for_selector("#exportError:not([hidden])")
    assert "Another export is running" in page.inner_text("#exportError")
    assert page.get_attribute("#exportError", "role") == "alert"
    assert page.locator("#exportGo").is_enabled()          # the person can try again
    page.unroute("**/export.zip*")
    d = _download(page)
    assert d.suggested_filename.endswith(".zip")


def test_a_real_409_from_the_server_reaches_the_page_in_readable_form(page):
    from py_tbparse import webgui

    _export_page(page)
    page.check("#exportConfirm")
    assert webgui._EXPORT_LOCK.acquire(blocking=False)
    try:
        page.click("#exportGo")
        page.wait_for_selector("#exportError:not([hidden])")
        text = page.inner_text("#exportError")
        assert text == "The export did not work: Another export is running. Try again in a moment."
        assert page.locator("#exportFrame").count() == 0 and page.locator("#exportGo").is_enabled()
    finally:
        webgui._EXPORT_LOCK.release()
    d = _download(page)
    assert d.suggested_filename.endswith(".zip")


def test_the_page_never_fetches_the_zip_itself(page):
    _export_page(page)
    page.check("#exportConfirm")
    seen = []
    page.on("request", lambda r: seen.append((r.resource_type, r.url)) if "/export.zip" in r.url else None)
    _download(page)
    assert seen and all(kind == "document" for kind, _ in seen), seen        # a frame navigation, never fetch/xhr
    assert page.js_errors == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_error_and_started_states_pass_the_contrast_audit_in_every_theme_at_390_px(browser, gui_server, scheme):
    from py_tbparse import webgui

    pg = new_page(browser, gui_server, viewport={"width": 390, "height": 800}, color_scheme=scheme)
    try:
        _load(pg, FIXTURE)
        pg.click("#exportTop")                       # the sidebar is folded away at 390 px; the top bar entry is there
        pg.wait_for_selector("#exportPage", timeout=10_000)
        wait_settled(pg)
        pg.check("#exportConfirm")
        assert webgui._EXPORT_LOCK.acquire(blocking=False)
        try:
            pg.click("#exportGo")
            pg.wait_for_selector("#exportError:not([hidden])")
        finally:
            webgui._EXPORT_LOCK.release()
        pg.add_style_tag(content="*, *::before, *::after { transition: none !important; animation: none !important; }")
        bad = []
        for step in ("error", "started"):
            if step == "started":
                pg.click("#exportGo")
                pg.wait_for_function("() => document.getElementById('exportState').textContent.includes('your browser is saving')")
            for theme in THEME_IDS:
                pg.evaluate("([t, m]) => { const d = document.documentElement; d.dataset.theme = t; d.dataset.mode = m; d.dataset.pref = m; }", [theme, scheme])
                bad += failures(pg, f"{step} {theme} {scheme}")
        assert bad == []
        assert pg.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
        # keyboard: the confirm box, the sanitize box and the button are reachable by Tab and show a focus ring
        pg.focus("#exportConfirm")
        seen = []
        for _ in range(3):
            pg.keyboard.press("Tab")
            seen.append(pg.evaluate("() => document.activeElement.id"))
        assert seen[:2] == ["exportSanitize", "exportGo"], seen
        assert pg.evaluate("() => getComputedStyle(document.activeElement).outlineStyle") != "none"
        assert [e for e in pg.js_errors if "409" not in e] == []     # the browser logs the 409 answer itself
    finally:
        pg.ctx.close()


def test_a_5xx_answer_is_shown_without_a_server_path(page, monkeypatch):
    from py_tbparse import webgui

    def boom(parser, fileobj, options=None):
        raise RuntimeError(f"disk trouble at {FIXTURE}")

    monkeypatch.setattr("py_tbparse.export.write_export", boom)
    _export_page(page)
    page.check("#exportConfirm")
    page.click("#exportGo")
    page.wait_for_selector("#exportError:not([hidden])")
    text = page.inner_text("#exportError")
    assert "disk trouble" in text and str(Path(FIXTURE).parent) not in text


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width,height", [(1366, 768), (375, 700)])
def test_top_bar_entry_is_visible_and_opens_the_page(browser, gui_server, width, height, scheme):
    """Issue #252: the export must be easy to find. A button in the top bar, on screen at both widths and both
    colour schemes, opens the same page as the sidebar."""
    pg = new_page(browser, gui_server, viewport={"width": width, "height": height}, color_scheme=scheme)
    try:
        assert pg.locator("#exportTop").is_hidden()           # nothing to export before a workbook is open
        _load(pg, FIXTURE)
        btn = pg.locator("#exportTop")
        assert btn.is_visible() and btn.inner_text() == "Export workbook"
        box = btn.bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= width and box["y"] >= 0, box
        assert box["y"] + box["height"] <= height
        assert pg.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
        btn.click()
        pg.wait_for_selector("#exportPage", timeout=10_000)
        wait_settled(pg)
        assert pg.inner_text("#viewTitle") == "Export"
        assert pg.evaluate("() => document.querySelector('.nav-item[aria-current=page]')"
                           " && document.querySelector('.nav-item[aria-current=page]').dataset.table") == "export"
        # the page itself fits the width, and the gated button is on screen after the box is ticked
        assert pg.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
        pg.check("#exportConfirm")
        go = pg.locator("#exportGo")
        go.scroll_into_view_if_needed()
        gb = go.bounding_box()
        assert gb and gb["x"] >= 0 and gb["x"] + gb["width"] <= width
        mode = pg.evaluate("() => document.documentElement.dataset.mode")
        assert mode == scheme, mode
        assert [e for e in pg.js_errors if "409" not in e] == []     # the browser logs the 409 answer itself
    finally:
        pg.ctx.close()


def test_top_bar_entry_leaves_the_templates_view(page):
    _load(page, FIXTURE)
    page.click("#tplBtn")
    page.wait_for_selector("#templatesView:not([hidden])")
    page.click("#exportTop")
    page.wait_for_selector("#exportPage")
    assert page.locator("#templatesView").is_hidden()


def test_no_workbook_loaded_there_is_no_export_page(page):
    assert page.locator("#exportTop").is_hidden()
    assert page.locator("#controls").is_hidden()
    page.goto(page.url.split("#")[0] + "#export")
    page.wait_for_selector("#empty:not([hidden])")
    assert page.locator("#exportPage").count() == 0
    status = page.evaluate("async () => (await fetch('/export.zip?confirm=1')).status")
    assert status == 400


def test_a_second_workbook_forgets_the_confirm_tick(page):
    _export_page(page)
    page.check("#exportConfirm")
    _load(page, str(Path(__file__).parent / "fixtures" / "public" / "filtering.twb"))
    page.wait_for_function("() => (document.getElementById('exportFor') || {}).textContent === 'Workbook: filtering.twb'")
    assert page.locator("#exportConfirm").is_checked() is False
    assert page.locator("#exportGo").is_disabled()
    assert page.inner_text("#exportFor").endswith("filtering.twb")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width,height", [(1366, 768), (375, 700)])
def test_overview_hint_links_to_the_export_page(browser, gui_server, width, height, scheme):
    """Issue #252 follow-up: a calm 'Export everything as a zip' link on the first view after a workbook opens."""
    pg = new_page(browser, gui_server, viewport={"width": width, "height": height}, color_scheme=scheme)
    try:
        _load(pg, FIXTURE)
        pg.wait_for_selector("#exportHint", timeout=10_000)
        wait_settled(pg)
        link = pg.locator("#exportHint")
        assert link.inner_text() == "Export everything as a zip" and link.get_attribute("href") == "#export"
        box = link.bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= width and box["y"] + box["height"] <= height, box
        assert pg.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
        # no layout shift: the cards below the hint do not move once it is there
        y1 = pg.evaluate("() => document.querySelector('.export-hint').getBoundingClientRect().bottom")
        wait_settled(pg)
        assert pg.evaluate("() => document.querySelector('.export-hint').getBoundingClientRect().bottom") == y1
        # keyboard: reachable with Tab and activated with Enter
        link.focus()
        assert pg.evaluate("() => document.activeElement.id") == "exportHint"
        pg.keyboard.press("Enter")
        pg.wait_for_selector("#exportPage", timeout=10_000)
        assert pg.inner_text("#viewTitle") == "Export"
        assert pg.evaluate("() => document.querySelector('.nav-item[aria-current=page]').dataset.table") == "export"
        shots = os.environ.get("EXPORT_HINT_SHOTS")
        if shots:
            pg.goto(pg.url.split("#")[0])
            _load(pg, FIXTURE)
            pg.wait_for_selector("#exportHint", timeout=10_000)
            wait_settled(pg)
            pg.screenshot(path=f"{shots}/export-hint-{width}-{scheme}.png")
        assert [e for e in pg.js_errors if "409" not in e] == []     # the browser logs the 409 answer itself
    finally:
        pg.ctx.close()
