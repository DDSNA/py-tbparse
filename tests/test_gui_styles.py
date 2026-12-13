"""The Styles view in real Chromium: the palette list with colour chips, the check results, export of the ticked
palettes (style file and Preferences.tps), adding palettes from a file with a clash policy, themes and phone width.

Skipped when Chromium cannot start; a skip is not a pass."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest
from lxml import etree

sys.path.insert(0, str(Path(__file__).parent))
from test_gui_a11y import failures, settle  # noqa: E402,F401  (the rendered-contrast audit)
from test_gui_browser import _load, _open, new_page  # noqa: E402,F401  (helpers and fixtures shared with the other GUI tests)

from py_tbparse import TwbParser, read_palettes  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
STYLE = FIX / "style"


@pytest.fixture
def wb(tmp_path):
    """Acme Brand, Acme Ramp, Acme Diverging."""
    d = tmp_path / "wb"
    d.mkdir()
    path = d / "palettes.twb"
    shutil.copy(STYLE / "palettes.twb", path)
    return str(path)


@pytest.fixture
def big(tmp_path):
    """130 palettes: more than one page."""
    root = etree.Element("workbook")
    prefs = etree.SubElement(root, "preferences")
    for i in range(130):
        pal = etree.SubElement(prefs, "color-palette", name=f"Palette {i:03d}", type="regular")
        for c in range(3):
            etree.SubElement(pal, "color").text = f"#{(i * 7 + c * 40) % 256:02X}{c * 50:02X}AA"
    d = tmp_path / "big"
    d.mkdir()
    path = d / "big.twb"
    path.write_bytes(etree.tostring(etree.ElementTree(root), xml_declaration=True, encoding="utf-8"))
    return str(path)


@pytest.fixture
def tps():
    return str(STYLE / "Preferences.tps")        # Acme Brand (other colours: a clash) and Retail Teal


def _styles(page, path):
    _load(page, path)
    _open(page, "styles")
    page.wait_for_selector("#styH1", timeout=10_000)


def _rows(page, n):
    page.wait_for_function("n => document.querySelectorAll('#styTable tbody tr').length === n", arg=n, timeout=10_000)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_styles_is_in_the_sidebar_and_lists_the_palettes_with_chips(page, wb):
    _styles(page, wb)
    assert page.inner_text("#viewTitle") == "Styles"
    assert page.evaluate("location.hash") == "#styles"
    assert page.locator("#styTable th").all_inner_texts()[1:] == ["Name", "Type", "Colours", "Count"]
    assert page.locator("#styTable tbody tr").count() == 3
    assert page.locator("#filter").is_hidden() and page.locator("#exportLink").is_hidden()
    first = page.locator("#styTable tbody tr").first
    assert "Acme Brand" in first.inner_text() and "Regular" in first.inner_text()
    assert first.locator(".sty-n").inner_text() == "4"
    chips = first.locator(".sty-chip")
    assert chips.count() == 4
    # the hex is the accessible name, not the colour alone
    assert [chips.nth(i).get_attribute("aria-label") for i in range(4)] == ["#1A3A5C", "#C9973A", "#7A9E7E", "#B5483A"]
    assert chips.nth(0).get_attribute("title") == "#1A3A5C"
    assert page.evaluate("() => getComputedStyle(document.querySelector('.sty-chip')).backgroundColor") == "rgb(26, 58, 92)"
    assert "#1A3A5C #C9973A" in first.locator(".sty-hex").inner_text() or first.locator(".sty-hex code").count() == 1
    assert "no problems" in page.inner_text("#styCheck").lower()
    assert "Nothing selected" in page.inner_text("#stySelected") and page.is_disabled("#styExport") and page.is_disabled("#styExportTps")
    assert page.js_errors == []


def test_rows_are_capped_at_one_page_and_paging_works(page, big):
    _styles(page, big)
    assert page.locator("#styTable tbody tr").count() == 100
    assert "Showing 1–100 of 130" in page.inner_text("#styCount")
    page.click("#styNext")
    _rows(page, 30)
    page.click("#styPrev")
    _rows(page, 100)
    page.fill("#styText", "Palette 12")
    _rows(page, 10)
    page.click("#stySelectAll")
    page.wait_for_function("() => document.getElementById('stySelected').textContent === '10 selected'")


def test_export_downloads_a_style_file_and_a_preferences_tps(page, wb, tmp_path):
    before = sorted(p.name for p in Path(wb).parent.iterdir())
    _styles(page, wb)
    page.check("#styRow0")
    page.check("#styRow2")
    page.fill("#styName", "Two palettes")
    with page.expect_download() as info:
        page.click("#styExport")
    assert info.value.suggested_filename == "Two_palettes.style.json"
    style = json.loads(Path(info.value.path()).read_text(encoding="utf-8"))
    assert [p["name"] for p in style["palettes"]] == ["Acme Brand", "Acme Diverging"]
    with page.expect_download() as info:
        page.click("#styExportTps")
    assert info.value.suggested_filename == "Preferences_palettes.tps"
    root = etree.fromstring(Path(info.value.path()).read_bytes())
    assert [e.get("name") for e in root.xpath("/workbook/preferences/color-palette")] == ["Acme Brand", "Acme Diverging"]
    page.wait_for_function("() => document.getElementById('status').textContent.includes('never replaces your Preferences.tps')")
    assert sorted(p.name for p in Path(wb).parent.iterdir()) == before
    assert page.js_errors == []


def test_adding_palettes_defaults_to_fail_shows_the_clash_and_blocks_the_download(page, wb, tps):
    _styles(page, wb)
    assert page.locator("#styFile").count() == 1 and page.locator("#stylePolicy").count() == 0
    page.set_input_files("#styFile", tps)
    page.wait_for_selector("#styPlanSummary", timeout=10_000)
    assert page.is_checked('#stylePolicy input[value="fail"]')
    assert page.get_attribute("#styPlanSummary", "data-blocked") == "true"
    assert page.locator("#styClashes tbody tr").count() == 1
    assert "Acme Brand" in page.inner_text("#styClashes tbody tr") and "Stops the import" in page.inner_text("#styClashes tbody tr")
    assert page.is_disabled("#styAdd")
    assert page.locator("#styPlan tbody tr").count() == 2
    assert page.locator("#styPlan .sty-chip").count() == 4              # chips in the plan too, with names


def test_rename_adds_a_copy_the_open_workbook_is_untouched_and_nothing_is_written(page, wb, tps, tmp_path):
    before = sorted(p.name for p in Path(wb).parent.iterdir())
    digest = _sha(wb)
    _styles(page, wb)
    page.set_input_files("#styFile", tps)
    page.wait_for_selector("#styPlanSummary", timeout=10_000)
    page.check('#stylePolicy input[value="rename"]')
    page.wait_for_function("() => document.getElementById('styPlanSummary').dataset.blocked === 'false'", timeout=10_000)
    assert "Added as Acme Brand (2)" in page.inner_text("#styClashes tbody tr")
    page.wait_for_function("() => !document.getElementById('styAdd').disabled")
    with page.expect_download() as info:
        page.click("#styAdd")
    assert info.value.suggested_filename == "palettes_palettes.twb"
    out = tmp_path / "saved.twb"
    info.value.save_as(str(out))
    names = [p["name"] for p in read_palettes(TwbParser(str(out)))]
    assert names == ["Acme Brand", "Acme Ramp", "Acme Diverging", "Acme Brand (2)", "Retail Teal"]
    assert _sha(wb) == digest and sorted(p.name for p in Path(wb).parent.iterdir()) == before
    page.wait_for_function("() => document.getElementById('status').textContent.includes('open workbook is unchanged')")


def test_replace_and_skip_policies(page, wb, tps):
    _styles(page, wb)
    page.set_input_files("#styFile", tps)
    page.wait_for_selector("#styPlanSummary", timeout=10_000)
    page.check('#stylePolicy input[value="skip"]')
    page.wait_for_function("() => document.getElementById('styPlanSummary').textContent.includes('skipped for a clash')", timeout=10_000)
    assert "Skip, keep existing" in page.inner_text("#styClashes tbody tr") and not page.is_disabled("#styAdd")
    page.check('#stylePolicy input[value="replace"]')
    page.wait_for_function("() => document.getElementById('styPlanSummary').textContent.includes('to replace')", timeout=10_000)
    assert "Replace existing" in page.inner_text("#styClashes tbody tr")


def test_a_file_that_is_not_a_palette_file_is_refused_with_a_reason(page, wb, tmp_path):
    bad = tmp_path / "notes.json"
    bad.write_text('{"hello": 1}', encoding="utf-8")
    _styles(page, wb)
    page.set_input_files("#styFile", str(bad))
    page.wait_for_function("() => document.getElementById('status').textContent.includes('expected a .style.json')", timeout=10_000)
    assert page.locator("#stylePolicy").count() == 0 and page.locator("#styLoaded").count() == 0


def test_check_results_show_unusable_palettes_and_they_cannot_be_ticked(page, tmp_path):
    root = etree.parse(str(STYLE / "bad.tps")).getroot()
    doc = etree.parse(str(FIX / "test_for_wenjie.twb"))
    prefs = doc.xpath("/workbook/preferences")[0]
    for el in root.xpath("/workbook/preferences/color-palette"):
        prefs.append(el)
    path = tmp_path / "badpal.twb"
    doc.write(str(path), xml_declaration=True, encoding="utf-8")
    _styles(page, str(path))
    assert "problem" in page.inner_text("#styCheck") and "Bad colour" in page.inner_text("#styCheck")
    bad = page.locator('#styTable tbody tr[data-status="invalid"]').first
    assert bad.locator("input[type=checkbox]").is_disabled()
    assert "Not usable" in bad.inner_text()


def test_opening_another_workbook_resets_the_view(page, wb, big, tps):
    _styles(page, wb)
    page.check("#styRow0")
    page.set_input_files("#styFile", tps)
    page.wait_for_selector("#styPlanSummary", timeout=10_000)
    _load(page, big)
    page.wait_for_function("() => document.querySelectorAll('#styTable tbody tr').length === 100", timeout=10_000)
    assert "Nothing selected" in page.inner_text("#stySelected") and page.locator("#styLoaded").count() == 0


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_contrast_in_both_themes_with_a_clash_report(browser, gui_server, wb, tps, scheme):
    pg = new_page(browser, gui_server, color_scheme=scheme, viewport={"width": 1280, "height": 900})
    try:
        _styles(pg, wb)
        pg.check("#styRow0")
        pg.set_input_files("#styFile", tps)
        pg.wait_for_selector("#styClashes", timeout=10_000)
        settle(pg)
        found = failures(pg, f"styles ({scheme}), blocked by a clash")
        pg.check('#stylePolicy input[value="rename"]')
        pg.wait_for_function("() => document.getElementById('styPlanSummary').dataset.blocked === 'false'", timeout=10_000)
        settle(pg)
        found += failures(pg, f"styles ({scheme}), rename")
        assert found == []
        assert pg.js_errors == []
    finally:
        pg.ctx.close()


def test_a_phone_gets_a_readable_page_without_sideways_scroll(browser, gui_server, wb, tps):
    pg = new_page(browser, gui_server, viewport={"width": 390, "height": 800})
    try:
        _load(pg, wb)
        pg.select_option("#tableSel", "styles")           # the sidebar is a select on a phone
        pg.wait_for_selector("#styTable", timeout=10_000)
        pg.set_input_files("#styFile", tps)
        pg.wait_for_selector("#styClashes", timeout=10_000)
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert pg.evaluate("() => getComputedStyle(document.querySelector('#styTable tr')).display") == "block"
        labels = pg.evaluate("() => Array.from(document.querySelector('#styTable tbody tr').cells, (td) => getComputedStyle(td, '::before').content)")
        assert labels == ["none", "none", '"Type: "', '"Colours: "', '"Count: "']   # #142
        assert pg.evaluate("() => document.getElementById('tableWrap').scrollWidth <= document.getElementById('tableWrap').clientWidth + 1")
        assert pg.is_visible("#styAdd") and pg.is_visible("#styExport")
        assert pg.js_errors == []
    finally:
        pg.ctx.close()


# ---- the Formatting card ----

@pytest.fixture
def fmt_source(tmp_path):
    d = tmp_path / "fsrc"
    d.mkdir()
    path = d / "source.twb"
    shutil.copy(STYLE / "format-source.twb", path)
    return str(path)


@pytest.fixture
def fmt_target(tmp_path):
    d = tmp_path / "ftgt"
    d.mkdir()
    path = d / "target.twb"
    shutil.copy(STYLE / "format-target.twb", path)
    return str(path)


FORMAT_FILE = str(STYLE / "format.style.json")


def _format_rows(page, n):
    page.wait_for_function("n => document.querySelectorAll('#fmtTable tbody tr:not(.fmt-group)').length === n", arg=n, timeout=10_000)


def test_formatting_card_lists_formats_one_page_at_a_time(page, fmt_source):
    _styles(page, fmt_source)
    page.wait_for_selector("#fmtTable", timeout=10_000)
    first = page.locator("#fmtTable tbody tr:not(.fmt-group)").count()
    assert 0 < first <= 100
    assert page.locator("#fmtTable tbody tr.fmt-group").count() >= 2          # fonts, dashboard roles ...
    # a colour shows its hex as text, not only as a chip
    text = page.inner_text("#fmtTable")
    assert "#F5F5F5" in text and "#1A3A5C" in text
    assert page.locator("#fmtTable .fmt-chip").count() > 0
    page.fill("#fmtText", "segoe")
    page.wait_for_function("() => !document.getElementById('fmtTable').innerText.includes('#F5F5F5')", timeout=10_000)
    assert "Segoe UI" in page.inner_text("#fmtTable")
    assert page.js_errors == []


def test_formatting_card_pages_a_long_list(page, fmt_source):
    """The page never holds more than one answer: a long list is served 100 rows at a time."""
    rows = [{"source": "w", "section": "dashboard", "where": f"role {i:03d}", "attr": "margin", "scope": "", "value": str(i), "note": ""}
            for i in range(230)]

    def fake(route):
        from urllib.parse import parse_qs, urlparse
        qs = parse_qs(urlparse(route.request.url).query)
        off, lim = int(qs["offset"][0]), min(100, int(qs["limit"][0]))
        route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"total": 230, "matching": 230, "offset": off, "limit": lim, "rows": rows[off:off + lim], "mixed": [], "counts": {}}))
    page.route("**/style/formats*", fake)
    _styles(page, fmt_source)
    _format_rows(page, 100)
    assert "Showing 1–100 of 230" in page.inner_text("#fmtCount")
    page.click("#fmtNext")
    page.wait_for_function("() => document.getElementById('fmtCount').textContent.includes('101–200')", timeout=10_000)
    _format_rows(page, 100)
    page.click("#fmtNext")
    _format_rows(page, 30)
    assert page.locator("#fmtNext").is_disabled()
    page.click("#fmtPrev")
    _format_rows(page, 100)


def test_formatting_plan_before_download(page, fmt_target, tmp_path):
    before = _sha(fmt_target)
    names = sorted(p.name for p in Path(fmt_target).parent.iterdir())
    _styles(page, fmt_target)
    assert page.locator("#fmtApply").count() == 0                        # nothing to apply without a file
    page.set_input_files("#styFile", FORMAT_FILE)
    page.wait_for_selector("#fmtPlanSummary", timeout=10_000)
    assert page.is_checked("#fmtScope-workbook") and page.is_checked("#fmtScope-dashboards")
    assert not page.is_checked("#fmtScope-sheets")
    assert not page.is_checked("#fmtForce") and page.is_checked('#fmtPolicy input[value="skip"]')
    assert page.locator("#fmtPlan tbody tr").count() > 0 and "to add" in page.inner_text("#fmtPlanSummary")
    page.wait_for_function("() => !document.getElementById('fmtApply').disabled", timeout=10_000)
    page.check("#fmtForce")                                              # the plan is made again, with replacements
    page.wait_for_function("() => document.getElementById('fmtPlanSummary').textContent.includes('to replace')", timeout=10_000)
    page.uncheck("#fmtForce")
    page.check('#fmtPolicy input[value="fail"]')
    page.wait_for_function("() => document.getElementById('fmtPlanSummary').dataset.blocked === 'true'", timeout=10_000)
    assert page.is_disabled("#fmtApply")                                 # blocked: the clash is shown, not downloaded
    page.check('#fmtPolicy input[value="skip"]')
    page.wait_for_function("() => document.getElementById('fmtPlanSummary').dataset.blocked === 'false' && !document.getElementById('fmtApply').disabled", timeout=10_000)
    with page.expect_download() as info:
        page.click("#fmtApply")
    assert info.value.suggested_filename == "target_styled.twb"
    out = tmp_path / "saved.twb"
    info.value.save_as(str(out))
    assert TwbParser(str(out)) is not None
    assert _sha(fmt_target) == before and sorted(p.name for p in Path(fmt_target).parent.iterdir()) == names
    page.wait_for_function("() => document.getElementById('status').textContent.includes('not opened in Tableau')")


def test_a_palette_only_file_gives_no_formatting_controls(page, fmt_target, tps):
    _styles(page, fmt_target)
    page.set_input_files("#styFile", tps)
    page.wait_for_selector("#fmtNone", timeout=10_000)
    assert page.locator("#fmtApply").count() == 0


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_formatting_card_contrast_in_both_themes(browser, gui_server, fmt_target, scheme):
    pg = new_page(browser, gui_server, color_scheme=scheme, viewport={"width": 1280, "height": 900})
    try:
        _styles(pg, fmt_target)
        pg.wait_for_selector("#fmtTable", timeout=10_000)
        pg.set_input_files("#styFile", FORMAT_FILE)
        pg.wait_for_selector("#fmtPlan", timeout=10_000)
        settle(pg)
        found = failures(pg, f"formatting ({scheme})")
        pg.check('#fmtPolicy input[value="fail"]')
        pg.wait_for_function("() => document.getElementById('fmtPlanSummary').dataset.blocked === 'true'", timeout=10_000)
        settle(pg)
        found += failures(pg, f"formatting ({scheme}), blocked")
        assert found == []
        assert pg.js_errors == []
    finally:
        pg.ctx.close()


def test_formatting_card_on_a_phone(browser, gui_server, fmt_target):
    pg = new_page(browser, gui_server, viewport={"width": 390, "height": 800})
    try:
        _load(pg, fmt_target)
        pg.select_option("#tableSel", "styles")
        pg.wait_for_selector("#fmtTable", timeout=10_000)
        pg.set_input_files("#styFile", FORMAT_FILE)
        pg.wait_for_selector("#fmtPlan", timeout=10_000)
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert pg.evaluate("() => document.getElementById('tableWrap').scrollWidth <= document.getElementById('tableWrap').clientWidth + 1")
        assert pg.evaluate("() => getComputedStyle(document.querySelector('#fmtPlan tbody tr')).display") == "block"
        assert pg.is_visible("#fmtApply") and pg.is_visible("#fmtExport")
        assert pg.js_errors == []
    finally:
        pg.ctx.close()


def test_no_path_in_any_payload(page, fmt_target, tmp_path):
    seen = []
    page.on("request", lambda r: seen.append((r.url, r.method, r.post_data or "")) if "/style/" in r.url else None)
    _styles(page, fmt_target)
    page.set_input_files("#styFile", FORMAT_FILE)
    page.wait_for_selector("#fmtPlanSummary", timeout=10_000)
    page.check("#fmtScope-sheets")
    page.wait_for_function("() => document.getElementById('fmtPlanSummary') !== null", timeout=10_000)
    page.wait_for_function("() => !document.getElementById('fmtApply').disabled", timeout=10_000)
    with page.expect_download():
        page.click("#fmtApply")
    with page.expect_download():
        page.click("#fmtExport")
    urls = [u for u, _, _ in seen]
    assert any(u.endswith("/style/format-plan") for u in urls) and any(u.endswith("/style/format-apply") for u in urls)
    assert any(u.endswith("/style/format-export") for u in urls)
    for url, method, body in seen:
        if method == "POST" and not url.endswith("/style/upload"):
            payload = json.loads(body)
            assert "path" not in payload and "output" not in payload, url


def test_formatting_card_contrast_in_every_colour_theme(browser, gui_server, fmt_target):
    from py_tbparse import webgui
    pg = new_page(browser, gui_server, viewport={"width": 1280, "height": 900})
    try:
        _styles(pg, fmt_target)
        pg.set_input_files("#styFile", FORMAT_FILE)
        pg.wait_for_selector("#fmtPlan", timeout=10_000)
        found = []
        for theme in webgui.THEMES:
            for mode in ("light", "dark"):
                pg.evaluate("([t, m]) => { const d = document.documentElement; d.dataset.theme = t; d.dataset.mode = m; d.dataset.pref = m; }", [theme, mode])
                settle(pg)
                found += failures(pg, f"formatting {theme} {mode}")
        assert found == []
        assert pg.js_errors == []
    finally:
        pg.ctx.close()


# ---- slice 1b: colour ramps inside sheets (checkbox, origin text, export only) ----

@pytest.fixture
def ramps(tmp_path):
    d = tmp_path / "ramps"
    d.mkdir()
    path = d / "ramps.twb"
    shutil.copy(STYLE / "ramps.twb", path)
    return str(path)


def test_ramps_checkbox_lists_the_ramps_with_their_sheet_and_exports_them(page, ramps):
    before = sorted(p.name for p in Path(ramps).parent.iterdir())
    digest = _sha(ramps)
    _styles(page, ramps)
    _rows(page, 3)
    assert not page.is_checked("#styInline")
    assert "12 colour ramps" in page.inner_text("#styInlineCount")
    assert page.locator('label.sty-inline').inner_text().strip() == "Also list the colour ramps inside sheets"
    page.check("#styInline")
    _rows(page, 3 + 11)
    assert page.get_attribute("#styInlineCount", "aria-live") == "polite"
    row = page.locator('#styTable tbody tr[data-name="ramps Pop2020 ramp"]')
    assert "ramp on sheet Sheet 1" in row.inner_text()
    assert page.locator('#styTable tbody tr[data-name="Acme Ramp"] .sty-origin').count() == 0
    # an unusable ramp is listed, not tickable
    assert page.is_disabled('#styTable tbody tr[data-name="ramps Pop2010 ramp"] input')
    page.check('#styTable tbody tr[data-name="ramps Zzz ramp"] input')
    page.check('#styTable tbody tr[data-name="Acme Ramp"] input')
    with page.expect_download() as info:
        page.click("#styExport")
    style = json.loads(Path(info.value.path()).read_text(encoding="utf-8"))
    assert [p["name"] for p in style["palettes"]] == ["Acme Ramp", "ramps Zzz ramp"] and style["version"] == 1
    # unticking the box drops the ticked ramp and keeps the named palette
    page.uncheck("#styInline")
    _rows(page, 3)
    page.wait_for_function("() => document.getElementById('stySelected').textContent === '1 selected'")
    assert page.evaluate("document.activeElement.id") == "styInline"
    assert _sha(ramps) == digest and sorted(p.name for p in Path(ramps).parent.iterdir()) == before
    assert page.js_errors == []


def test_a_workbook_without_ramps_says_so(page, wb, tmp_path):
    plain = tmp_path / "plain.twb"
    shutil.copy(FIX / "test_for_wenjie.twb", plain)
    _styles(page, str(plain))
    page.check("#styInline")
    page.wait_for_function("() => document.getElementById('styInlineCount').textContent.includes('no colour ramps inside its sheets')")
    assert page.js_errors == []


def test_ramps_view_has_no_writing_action(page, ramps):
    _styles(page, ramps)
    page.check("#styInline")
    _rows(page, 3 + 11)
    texts = " ".join(page.locator("button").all_inner_texts()).lower()
    assert "download workbook" not in texts and "add ramps" not in texts
