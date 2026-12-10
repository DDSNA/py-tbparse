"""The Field usage table's `table` column and the Field usage by table view in real Chromium (#240), at desktop
and phone width, light and dark. Set `FIELD_USAGE_SHOTS=<folder>` to also save a screenshot of each."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from conftest import new_page
from test_gui_browser import _load, _open

DEMO = str(Path(__file__).parent / "fixtures" / "usage" / "coffee-shop-tables.twb")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width,height", [(1366, 800), (375, 740)])
def test_summary_view_and_table_column(browser, gui_server, scheme, width, height):
    pg = new_page(browser, gui_server, viewport={"width": width, "height": height}, color_scheme=scheme)
    try:
        _load(pg, DEMO)
        if width < 760:
            pg.select_option("#tableSel", "field-usage-summary") if pg.locator("#tableSel").count() else None
        else:
            _open(pg, "field-usage-summary")
        pg.wait_for_selector("#tableWrap table, #tableWrap [role=row]", timeout=10_000)
        text = pg.inner_text("#tableWrap")
        assert "Orders" in text and "affected" in text
        assert pg.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
        shots = os.environ.get("FIELD_USAGE_SHOTS")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
            pg.screenshot(path=str(Path(shots) / f"summary-{width}-{scheme}.png"))
        if width >= 760:
            _open(pg, "field-usage")
            pg.wait_for_function("() => document.querySelector('#tableWrap').innerText.includes('[sales_usd]')",
                                 timeout=10_000)
            assert "table" in pg.inner_text("#tableWrap").lower()
            if shots:
                pg.screenshot(path=str(Path(shots) / f"usage-{width}-{scheme}.png"))
        assert pg.js_errors == []
    finally:
        pg.ctx.close()
