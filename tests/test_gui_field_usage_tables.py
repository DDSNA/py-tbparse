"""The Field usage table's `table` column and the Field usage by table view in real Chromium (#240), at desktop
and phone width, light and dark: both views are opened and the `table` and `affected` headers must be inside the
viewport without scrolling. Set `FIELD_USAGE_SHOTS=<folder>` to also save a screenshot of each."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from conftest import new_page
from test_gui_browser import _header, _load, _open, _wait_meta

DEMO = str(Path(__file__).parent / "fixtures" / "usage" / "coffee-shop-tables.twb")


def _go(pg, name, width):
    if width < 760:
        pg.select_option("#tableSel", name)
    else:
        _open(pg, name)
    pg.wait_for_selector("#tableWrap th", timeout=10_000)


def _in_view(pg, column):
    box = _header(pg, column).bounding_box()
    assert box is not None, column
    vw = pg.evaluate("() => window.innerWidth")
    assert box["x"] >= 0 and box["x"] + box["width"] <= vw + 1, (column, box, vw)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width,height", [(1366, 800), (375, 740)])
def test_both_views_show_table_and_affected_without_scrolling(browser, gui_server, scheme, width, height):
    pg = new_page(browser, gui_server, viewport={"width": width, "height": height}, color_scheme=scheme)
    shots = os.environ.get("FIELD_USAGE_SHOTS")
    try:
        _load(pg, DEMO)
        _go(pg, "field-usage", width)
        pg.wait_for_function("() => document.querySelector('#tableWrap').innerText.includes('[sales_usd]')",
                             timeout=10_000)
        _in_view(pg, "table")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
            pg.screenshot(path=str(Path(shots) / f"usage-{width}-{scheme}.png"))
        _go(pg, "field-usage-summary", width)
        _wait_meta(pg, "6 row(s)")
        assert "Orders" in pg.inner_text("#tableWrap")
        _in_view(pg, "table")
        _in_view(pg, "affected")
        assert pg.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
        if shots:
            pg.screenshot(path=str(Path(shots) / f"summary-{width}-{scheme}.png"))
        assert pg.js_errors == []
    finally:
        pg.ctx.close()
