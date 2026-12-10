"""The source table of each field (`field_usage`'s `table` column) and the per-table summary
(`field_usage_summary`, the `field-usage-summary` table), issue #240.

Layers: unit tests on small workbooks written here (every case where the table is or is not known), the
demo workbook with table metadata added (`tests/fixtures/usage`, checked by hand against its XML), the CLI,
the library and the GUI's HTTP endpoints. Nothing here is checked in Tableau.
"""

import csv
import io
import json
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from conftest import xml_from_string
from py_tbparse import TwbParser, field_usage, field_usage_summary, webgui
from py_tbparse.cli import main
from py_tbparse.usage import SUMMARY_COLUMNS, USAGE_COLUMNS

FIXTURES = Path(__file__).parent / "fixtures"
DEMO = FIXTURES / "usage" / "coffee-shop-tables.twb"


def rec(local, parent, remote=None):
    parent_xml = f"<parent-name>{parent}</parent-name>" if parent is not None else ""
    return (f"<metadata-record class='column'><remote-name>{remote or local.strip('[]')}</remote-name>"
            f"<local-name>{local}</local-name>{parent_xml}<local-type>string</local-type></metadata-record>")


def book(records="", extra_columns="", sheets="", ds_name="ds", more_ds=""):
    return xml_from_string(
        "<workbook><datasources>"
        "<datasource name='Parameters'><column name='[P]' datatype='real' param-domain-type='range'>"
        "<calculation class='tableau' formula='1'/></column></datasource>"
        f"<datasource name='{ds_name}'><connection class='federated'><metadata-records>{records}"
        f"</metadata-records></connection>{extra_columns}</datasource>{more_ds}"
        f"</datasources><worksheets>{sheets}</worksheets></workbook>")


def sheet(name, ds, *cols):
    deps = "".join(f"<column name='{c}'/>" for c in cols)
    return (f"<worksheet name='{name}'><table><view><datasource-dependencies datasource='{ds}'>{deps}"
            f"</datasource-dependencies></view></table></worksheet>")


def tables(df):
    return dict(zip(df["field"], df["table"]))


def test_columns_put_table_right_after_datasource():
    assert USAGE_COLUMNS[:3] == ["datasource", "table", "field"]
    assert list(field_usage(book()).columns) == USAGE_COLUMNS
    assert list(field_usage_summary(book()).columns) == SUMMARY_COLUMNS


def test_join_two_tables_and_unused_field():
    doc = book(rec("[a]", "[Orders]") + rec("[b]", "[Customers]") + rec("[c]", "[Customers]"),
               sheets=sheet("S", "ds", "[a]", "[b]"))
    assert tables(field_usage(doc)) == {"[a]": "Orders", "[b]": "Customers", "[c]": "Customers", "[P]": ""}
    s = field_usage_summary(doc).set_index("table")
    assert s.loc["Orders", ["fields", "used_fields", "unused_fields", "sheets", "calculations", "affected"]].tolist() \
        == [1, 1, 0, 1, 0, 1]
    assert list(s.columns[:2]) == ["datasource", "affected"]
    assert s.loc["Customers", ["fields", "used_fields", "unused_fields", "sheets", "affected"]].tolist() \
        == [2, 1, 1, 1, 1]


def test_calculated_group_and_parameter_have_no_table():
    doc = book(rec("[a]", "[T]"),
               "<column name='[Calc]' datatype='real'><calculation class='tableau' formula='[a] + [Parameters].[P]'/></column>")
    u = field_usage(doc).set_index("field")
    assert u.loc["[Calc]", "table"] == "" and u.loc["[P]", "table"] == "" and u.loc["[a]", "table"] == "T"
    s = field_usage_summary(doc)
    assert s["table"].tolist() == ["T"]                  # the calculation and the parameter make no row
    assert s.iloc[0]["calculations"] == 1                # but the calculation counts as affected by T


def test_calculation_used_by_a_sheet_only_through_another_calculation():
    doc = book(rec("[a]", "[T]") + rec("[z]", "[U]"),
               "<column name='[C1]' datatype='real'><calculation class='tableau' formula='[a] * 2'/></column>"
               "<column name='[C2]' datatype='real'><calculation class='tableau' formula='[C1] + 1'/></column>",
               sheets=sheet("S", "ds", "[C2]"))
    s = field_usage_summary(doc).set_index("table")
    assert s.loc["T", ["used_fields", "sheets", "calculations", "affected"]].tolist() == [1, 1, 2, 3]
    assert s.loc["U", ["used_fields", "sheets", "calculations", "affected"]].tolist() == [0, 0, 0, 0]


def test_extract_wrapper_is_not_a_table_and_custom_sql_keeps_its_relation_name():
    doc = book(rec("[a]", "[Extract]") + rec("[b]", "[Custom SQL Query]"))
    assert tables(field_usage(doc)) == {"[a]": "", "[b]": "Custom SQL Query", "[P]": ""}
    s = field_usage_summary(doc)
    assert sorted(s["table"]) == ["", "Custom SQL Query"]       # the unknown fields share one row


def test_field_in_two_tables_or_without_parent_is_left_empty():
    doc = book(rec("[a]", "[T1]") + rec("[a]", "[T2]") + rec("[b]", None) + rec("[c]", "  "))
    assert tables(field_usage(doc)) == {"[a]": "", "[b]": "", "[c]": "", "[P]": ""}


def test_object_model_copy_with_hash_suffix_gives_the_plain_name():
    h = "A" * 32
    doc = book(rec("[a]", f"[Orders_{h}]") + rec("[a]", "[Orders]") + rec("[b]", f"[Only_{h}]"))
    assert tables(field_usage(doc))["[a]"] == "Orders"
    assert tables(field_usage(doc))["[b]"] == "Only"


def test_union_names_unicode_and_duplicate_table_names_in_two_datasources():
    more = ("<datasource name='ds2'><connection class='federated'><metadata-records>"
            + rec("[a]", "[Zażółć]") + "</metadata-records></connection></datasource>")
    doc = book(rec("[a]", "[Zażółć]") + rec("[b]", "[Union]"), more_ds=more,
               sheets=sheet("S", "ds", "[a]") + sheet("S2", "ds2", "[a]"))
    s = field_usage_summary(doc)
    assert len(s) == 3                                         # same table name, two datasources: two rows
    rows = {(r.datasource, r.table): r for r in s.itertuples()}
    assert rows[("ds", "Zażółć")].sheets == 1 and rows[("ds2", "Zażółć")].sheets == 1
    assert rows[("ds", "Union")].fields == 1


def test_datasource_with_zero_tables_and_workbook_without_datasources():
    doc = book()
    assert field_usage_summary(doc).empty
    empty = xml_from_string("<workbook/>")
    assert list(field_usage_summary(empty).columns) == SUMMARY_COLUMNS and field_usage_summary(empty).empty


def test_blended_datasource_fields_count_for_their_own_table():
    more = ("<datasource name='ds2'><connection class='federated'><metadata-records>"
            + rec("[k]", "[Other]") + "</metadata-records></connection></datasource>")
    doc = book(rec("[a]", "[T]"), more_ds=more, sheets=(
        "<worksheet name='S'><table><view>"
        "<datasource-dependencies datasource='ds'><column name='[a]'/></datasource-dependencies>"
        "<datasource-dependencies datasource='ds2'><column name='[k]'/></datasource-dependencies>"
        "</view></table></worksheet>"))
    s = field_usage_summary(doc).set_index("table")
    assert s.loc["T", "sheets"] == 1 and s.loc["Other", "sheets"] == 1


def test_counts_add_up_to_the_physical_fields():
    p = TwbParser(str(FIXTURES / "test_for_wenjie.twb"))
    u, s = field_usage(p), field_usage_summary(p)
    assert s["fields"].sum() == (u["kind"] == "physical").sum()
    assert (s["used_fields"] + s["unused_fields"] == s["fields"]).all()
    assert (s["affected"] == s["sheets"] + s["calculations"]).all()
    assert set(s["table"]) == {"Sheet1", "Municipal_Boundaries_of_NJ"}


def test_demo_with_tables_matches_the_xml_by_hand():
    # Worked by hand from tests/fixtures/usage/coffee-shop-tables.twb: Orders fields are used by the sheets
    # Profit Trend, Sales by Region, Top Products and Returns Detail (4), and by the calculations Profit Ratio,
    # Margin Band (through Profit Ratio), Loyalty Score, Old Discount and Net Sales (5): 9 affected.
    s = field_usage_summary(TwbParser(str(DEMO))).set_index("table")
    assert list(s.index) == ["Orders", "Customers", "Products", "Suppliers", "Returns", "Stores"]
    assert s.loc["Orders", ["fields", "used_fields", "sheets", "calculations", "affected"]].tolist() \
        == [8, 5, 4, 5, 9]
    assert s.loc["Customers", ["fields", "used_fields", "affected"]].tolist() == [4, 1, 1]
    assert s.loc["Products", "affected"] == 1 and s.loc["Returns", "affected"] == 1
    assert s.loc[["Suppliers", "Stores"], "affected"].tolist() == [0, 0]


def test_the_plain_demo_has_no_table_metadata_so_one_unknown_row():
    s = field_usage_summary(TwbParser(str(FIXTURES.parent.parent / "docs" / "demo" / "coffee-shop.twb")))
    assert s["table"].tolist() == [""] and s.iloc[0]["fields"] == 22


def test_parser_getter_and_library_agree():
    p = TwbParser(str(DEMO))
    assert p.get_field_usage_summary().drop(columns="datasource").equals(
        field_usage_summary(p).drop(columns="datasource"))


# ---- CLI --------------------------------------------------------------------

def test_cli_table_csv_and_json(capsys):
    assert main([str(DEMO), "field-usage-summary", "-f", "csv"]) == 0
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert rows[0]["table"] == "Orders" and rows[0]["affected"] == "9"
    assert main([str(DEMO), "field-usage-summary", "-f", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["table"] == "Orders" and data[0]["affected"] == 9 and len(data) == 6
    assert main([str(DEMO), "field-usage-summary"]) == 0
    assert "Orders" in capsys.readouterr().out


def test_cli_field_usage_has_the_table_column(capsys):
    assert main([str(DEMO), "field-usage", "-f", "csv"]) == 0
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    by = {r["field"]: r for r in rows}
    assert by["[sales_usd]"]["table"] == "Orders" and by["[Net Sales]"]["table"] == ""
    assert main([str(DEMO), "tables"]) == 0
    assert "field-usage-summary" in capsys.readouterr().out


# ---- GUI over HTTP ----------------------------------------------------------

@pytest.fixture
def server():
    webgui._STATE["parser"] = None
    webgui._STATE["path"] = None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webgui.Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://%s:%s" % srv.server_address
    finally:
        srv.shutdown()
        thread.join(timeout=2)


def _json(base, path, payload=None):
    req = urllib.request.Request(base + path, data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"},
                                 method="GET" if payload is None else "POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def test_gui_serves_both_tables_and_lists_the_view(server):
    load = _json(server, "/load", {"path": str(DEMO)})
    assert load["counts"]["field-usage-summary"] == 6
    summary = _json(server, "/table?name=field-usage-summary")
    assert summary["columns"][0] == "table" and summary["rows"] == 6
    row = dict(zip(summary["columns"], summary["data"][0]))
    assert row["table"] == "Orders" and row["affected"] == 9
    usage = _json(server, "/table?name=field-usage")
    assert usage["columns"][0] == "table"
    assert "field-usage-summary" in _json(server, "/tables")["tables"]
    with urllib.request.urlopen(server + "/static/app.js") as r:
        js = r.read().decode()
    assert "'field-usage-summary'" in js


def test_summary_puts_affected_right_after_table_and_escaped_bracket_is_unescaped():
    assert SUMMARY_COLUMNS[:3] == ["datasource", "table", "affected"]
    doc = book(rec("[a]", "[We]]ird]"))
    assert tables(field_usage(doc))["[a]"] == "We]ird"
    # a plain table name wins over its hex-suffixed copy, whichever record comes first
    h = "B" * 32
    doc = book(rec("[a]", f"[Orders_{h}]") + rec("[a]", "[Orders]"))
    assert tables(field_usage(doc))["[a]"] == "Orders"


def test_cli_summary_csv_starts_with_table_then_affected(capsys):
    assert main([str(DEMO), "field-usage-summary", "-f", "csv"]) == 0
    assert capsys.readouterr().out.splitlines()[0].startswith("table,affected,fields")
    assert main([str(DEMO), "field-usage", "-f", "csv"]) == 0
    assert capsys.readouterr().out.startswith("table,field,caption")
