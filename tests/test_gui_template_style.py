"""The style picker of the Templates view in real Chromium (WP7 slice 4, spec section 8): the group is optional and
closed by default, takes the style from the Styles view or the open workbook, plans before it writes, is paged at 100
rows, reads out its state, and works by keyboard. Nothing here was opened in Tableau.

Skipped when Chromium cannot start; a skip is not a pass."""

from __future__ import annotations

import csv
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_gui_browser import _load, _open  # noqa: E402,F401
from test_gui_templates import _open_view, gui, fixed_clock  # noqa: E402,F401

from py_tbparse import load_template  # noqa: E402

STYLE = Path(__file__).parent / "fixtures" / "style"


@pytest.fixture
def bare(tmp_path):
    p = tmp_path / "wb" / "format-bare.twb"
    p.parent.mkdir()
    shutil.copy(STYLE / "format-bare.twb", p)
    return str(p)


@pytest.fixture
def target(tmp_path):
    p = tmp_path / "wbt" / "format-target.twb"
    p.parent.mkdir()
    shutil.copy(STYLE / "format-target.twb", p)
    return str(p)


def _load_style_file(page):
    _open(page, "styles")
    page.set_input_files("#styFile", str(STYLE / "format.style.json"))
    page.wait_for_selector("#fmtScopes", timeout=10_000)


def _templates(page, path, with_style=True):
    _load(page, path)
    if with_style:
        _load_style_file(page)
    _open_view(page)
    page.wait_for_selector("#tplMakeSty", timeout=10_000)


def test_the_group_is_closed_and_none_is_the_default(gui, bare):
    page = gui
    _templates(page, bare, with_style=False)
    assert page.locator("#tplMakeSty").count() == 1
    assert page.evaluate("document.getElementById('tplMakeSty').open") is False
    assert "Style for this template (optional)" in page.inner_text("#tplMakeSty summary")
    page.keyboard.press("Tab")
    page.focus("#tplMakeSty summary")
    page.keyboard.press("Enter")
    assert page.evaluate("document.getElementById('tplMakeSty').open") is True
    assert page.is_checked("#tplMakeSty-none")
    assert page.is_disabled("#tplMakeSty-loaded")
    assert "Add a .style.json with formatting first." in page.inner_text("#tplMakeSty")
    assert not page.is_disabled("#tplMakeSty-workbook")
    assert "Nothing here has been opened in Tableau." in page.inner_text("#tplMakeSty")
    assert page.is_enabled("#tplMakeBtn") and page.locator("#tplMakeSty-plan").count() == 0
    assert page.js_errors == []


def test_make_with_the_loaded_style_plans_then_carries_it(gui, bare):
    page = gui
    _templates(page, bare)
    page.click("#tplMakeSty summary")
    assert page.is_enabled("#tplMakeSty-loaded")
    page.check("#tplMakeSty-loaded")
    page.wait_for_selector("#tplMakeSty-summary", timeout=10_000)
    assert page.get_attribute("#tplMakeSty-plan", "aria-live") == "polite"
    assert "to add" in page.inner_text("#tplMakeSty-summary")
    rows = page.locator("#tplMakeSty-table tbody tr").count()
    assert 0 < rows <= 100
    assert [c for c in page.locator("#tplMakeSty-table th").all_inner_texts()] == ["Where", "Setting", "Now", "New", "Action", "Why"]
    assert page.is_checked("#tplMakeSty-scope-workbook") and page.is_checked("#tplMakeSty-scope-dashboards")
    assert not page.is_checked("#tplMakeSty-scope-sheets") and not page.is_checked("#tplMakeSty-scope-titles")
    page.click("#tplMakeBtn")
    page.wait_for_selector("#tplMadeDownload", timeout=20_000)
    text = page.inner_text("#tplMade")
    assert "Carries the style" in text and "values stored" in text
    assert page.js_errors == []


def test_a_clash_with_stop_disables_make_and_says_why(gui, target):
    page = gui
    _templates(page, target)
    page.click("#tplMakeSty summary")
    page.check("#tplMakeSty-loaded")
    page.wait_for_selector("#tplMakeSty-summary", timeout=10_000)
    assert page.get_attribute("#tplMakeSty-summary", "id") and "in a clash" not in page.inner_text("#tplMakeSty-summary")
    page.check("#tplMakeSty-clash-fail")
    page.wait_for_function("() => /Stopped/.test(document.getElementById('tplMakeSty-summary').textContent)", timeout=10_000)
    assert page.is_disabled("#tplMakeBtn")
    assert "already have another value" in page.inner_text("#tplMakeWhy")
    page.check("#tplMakeSty-force")
    page.wait_for_function("() => /Plan:/.test(document.getElementById('tplMakeSty-summary').textContent)", timeout=10_000)
    assert page.is_enabled("#tplMakeBtn")
    assert page.locator("#tplMakeSty-clash-fail").count() == 0       # replace and stop contradict: the choice is gone
    assert page.js_errors == []


def test_no_scope_chosen_says_so_and_disables_make(gui, bare):
    page = gui
    _templates(page, bare)
    page.click("#tplMakeSty summary")
    page.check("#tplMakeSty-loaded")
    page.wait_for_selector("#tplMakeSty-summary", timeout=10_000)
    page.uncheck("#tplMakeSty-scope-workbook")
    page.uncheck("#tplMakeSty-scope-dashboards")
    assert "Choose at least one thing to apply." in page.inner_text("#tplMakeSty-plan")
    assert page.is_disabled("#tplMakeBtn")
    page.check("#tplMakeSty-scope-workbook")
    page.wait_for_selector("#tplMakeSty-summary", timeout=10_000)
    assert page.is_enabled("#tplMakeBtn")


def test_the_workbook_source_and_the_titles_scope(gui, tmp_path):
    page = gui
    src = tmp_path / "t" / "format-titles-source.twb"
    src.parent.mkdir()
    shutil.copy(STYLE / "format-titles-source.twb", src)
    _templates(page, str(src), with_style=False)
    page.click("#tplMakeSty summary")
    page.check("#tplMakeSty-workbook")
    page.wait_for_selector("#tplMakeSty-summary", timeout=10_000)
    page.uncheck("#tplMakeSty-scope-workbook")
    page.uncheck("#tplMakeSty-scope-dashboards")
    page.check("#tplMakeSty-scope-titles")
    page.wait_for_selector("#tplMakeSty-summary", timeout=10_000)
    assert page.locator("#tplMakeSty-table tbody tr").count() > 0
    page.click("#tplMakeBtn")
    page.wait_for_selector("#tplMadeDownload", timeout=20_000)
    assert "Carries the style" in page.inner_text("#tplMade")
    assert page.js_errors == []


def test_the_formatting_card_has_a_titles_checkbox_off_by_default(gui, bare):
    page = gui
    _load(page, bare)
    _load_style_file(page)
    assert page.locator("#fmtScope-titles").count() == 1 and not page.is_checked("#fmtScope-titles")
    assert page.is_checked("#fmtScope-workbook") and page.is_checked("#fmtScope-dashboards")
    assert page.js_errors == []


def test_the_output_picker_writes_the_style_onto_the_workbook(gui, bare, tmp_path):
    page = gui
    _templates(page, bare)
    page.click("#tplMakeBtn")
    page.wait_for_selector("#tplMadeUse", timeout=20_000)
    page.click("#tplMadeUse")
    page.wait_for_selector("#tplCard1[data-state=done]", timeout=15_000)
    csv_path = tmp_path / "data.csv"
    # the header comes from the made template's own manifest, fetched through the made download
    raw = page.evaluate("fetch('/template/made').then(r => r.arrayBuffer()).then(b => Array.from(new Uint8Array(b)))")
    made = tmp_path / "made.twbx"
    made.write_bytes(bytes(raw))
    entry = next(e for e in load_template(str(made)).manifest["datasources"] if e["fields"])
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
    page.set_input_files("#tplDataPick", str(csv_path))
    page.wait_for_selector("#tplCard2[data-state=done]", timeout=15_000)
    page.wait_for_selector("#tplOutSty", timeout=10_000)
    assert "Style for this workbook (optional)" in page.inner_text("#tplOutSty summary")
    page.click("#tplOutSty summary")
    page.check("#tplOutSty-loaded")
    page.wait_for_selector("#tplOutSty-summary", timeout=10_000)
    assert "to add" in page.inner_text("#tplOutSty-summary")
    assert page.locator("#tplOutSty-table tbody tr").count() <= 100
    assert page.js_errors == []
