"""Q2 pinned (WP7 slice 4, docs/specs/wp7-4-style-followups.md section 2): any format a target already holds is
explicit, whatever its value (Tableau's own `margin 4` included), in every writer. Owner decision 2026-12-12:
"Yes, keep as shipped"; these tests fail if a writer ever overwrites a present format without `force`.
Fixtures are hand made from tests/fixtures/style; nothing here was opened in Tableau."""

import copy
import json
from pathlib import Path

import pytest
from lxml import etree

from py_tbparse import apply_template, build_styled, cli, make_template, plan_style

STYLE = Path(__file__).parent / "fixtures" / "style"
BARE = STYLE / "format-bare.twb"
V2 = STYLE / "format.style.json"


def _style(**sections):
    base = json.loads(V2.read_text(encoding="utf-8"))
    base.update(dict(fonts={}, workbook_rules=[], dashboard={}, sheet_defaults=[]))
    base.update(sections)
    return base


def _target(tmp_path, mutate, name="target.twb"):
    doc = etree.parse(str(BARE))
    mutate(doc)
    path = tmp_path / name
    doc.write(str(path), xml_declaration=True, encoding="utf-8")
    return str(path)


def _add_workbook_rule(doc, element, attr, value, field=None, scope=None):
    root = doc.getroot()
    style = root.find("style")
    if style is None:
        style = etree.Element("style")
        root.insert(0, style)
    rule = etree.SubElement(style, "style-rule", element=element)
    f = etree.SubElement(rule, "format", attr=attr, value=value)
    if field:
        f.set("field", field)
    if scope:
        f.set("scope", scope)


def _boilerplate_target(doc):
    _add_workbook_rule(doc, "all", "margin", "4")
    db = doc.xpath("/workbook/dashboards/dashboard")[0]
    rule = etree.SubElement(db.find("style"), "style-rule", element="dash-title")
    etree.SubElement(rule, "format", attr="padding", value="0")
    zone = db.xpath(".//zone[@id='6']")[0]
    zs = etree.SubElement(zone, "zone-style")
    etree.SubElement(zs, "format", attr="margin", value="4")
    etree.SubElement(zs, "format", attr="border-style", value="none")
    table = doc.xpath("/workbook/worksheets/worksheet[@name='Sheet 1']/table")[0]
    rule = etree.SubElement(table.find("style"), "style-rule", element="header")
    etree.SubElement(rule, "format", attr="border-width", value="0")


WANT = _style(
    workbook_rules=[{"element": "all", "formats": [{"attr": "margin", "value": "8"}]}],
    dashboard={"roles": {"title": {"margin": "8", "border-style": "solid"}},
               "rules": [{"element": "dash-title", "formats": [{"attr": "padding", "value": "2"}]}]},
    sheet_defaults=[{"element": "header", "formats": [{"attr": "border-width", "value": "2"}]}])
SCOPES = ("workbook", "dashboards", "sheets")
ONE = dict(sheets=["Sheet 1"])      # Sheet 2 has no header rule, so the style would add one there
BOILER = {("workbook", "margin"): "4", ("dashboards", "margin"): "4", ("dashboards", "border-style"): "none",
          ("dashboards", "padding"): "0", ("sheets", "border-width"): "0"}


def _c14n(doc):
    return etree.tostring(doc, method="c14n")


def test_boilerplate_is_explicit_per_writer(tmp_path):
    target = _target(tmp_path, _boilerplate_target)
    plan = plan_style(target, WANT, scopes=SCOPES, **ONE)
    got = {}
    for r in plan.to_dict("records"):
        if r["action"] in ("add", "force"):
            pytest.fail(f"a present format would be written: {r}")
        if r["action"] == "skip":
            got[(r["scope"], r["attr"])] = r["current"]
    assert got == BOILER
    # nothing else in the style is missing from the target here, so a default write changes nothing at all
    out = build_styled(target, WANT, scopes=SCOPES, **ONE)
    after = etree.fromstring(out).getroottree()
    before = etree.parse(target)
    for xp in ("/workbook/style/style-rule[@element='all']/format[@attr='margin']",
               "//dashboard//zone[@id='6']/zone-style/format",
               "//dashboard/style/style-rule[@element='dash-title']/format",
               "//worksheet[@name='Sheet 1']/table/style/style-rule[@element='header']/format"):
        assert [dict(f.attrib) for f in after.xpath(xp)] == [dict(f.attrib) for f in before.xpath(xp)]
    # the boilerplate rows were the only rows: the whole document is unchanged
    assert _c14n(after) == _c14n(before)
    # force replaces in place: same position, same other attributes
    forced = etree.fromstring(build_styled(target, WANT, scopes=SCOPES, force=True, **ONE)).getroottree()
    assert forced.xpath("/workbook/style/style-rule[@element='all']/format")[0].get("value") == "8"
    zone = forced.xpath("//zone[@id='6']/zone-style/format")
    assert [(f.get("attr"), f.get("value")) for f in zone] == [("margin", "8"), ("border-style", "solid")]
    assert forced.xpath("//dashboard/style/style-rule[@element='dash-title']/format")[0].get("value") == "2"
    assert forced.xpath("//worksheet[@name='Sheet 1']/table/style/style-rule/format")[0].get("value") == "2"


def test_same_value_is_same_not_skip(tmp_path):
    def mutate(doc):
        _add_workbook_rule(doc, "all", "background-color", "#aabbcc")
    target = _target(tmp_path, mutate)
    want = _style(workbook_rules=[{"element": "all", "formats": [{"attr": "background-color", "value": "#AABBCC"}]}])
    rows = plan_style(target, want).to_dict("records")
    assert [r["action"] for r in rows] == ["same"]
    assert _c14n(etree.fromstring(build_styled(target, want)).getroottree()) == _c14n(etree.parse(target))


def test_flagged_block_is_explicit_in_every_scope(tmp_path):
    fcp = "_.fcp.TestFlag.false...{}"

    def mutate(doc):
        root = doc.getroot()
        blk = etree.Element(fcp.format("style"))
        rule = etree.SubElement(blk, fcp.format("style-rule"), element="all")
        etree.SubElement(rule, fcp.format("format"), attr="margin", value="4")
        root.insert(0, blk)
        db = doc.xpath("/workbook/dashboards/dashboard")[0]
        dblk = etree.Element(fcp.format("style"))
        drule = etree.SubElement(dblk, fcp.format("style-rule"), element="dash-title")
        etree.SubElement(drule, fcp.format("format"), attr="padding", value="0")
        db.insert(0, dblk)
        table = doc.xpath("/workbook/worksheets/worksheet[@name='Sheet 1']/table")[0]
        sblk = etree.Element(fcp.format("style"))
        srule = etree.SubElement(sblk, fcp.format("style-rule"), element="header")
        etree.SubElement(srule, fcp.format("format"), attr="border-width", value="0")
        table.insert(0, sblk)
    target = _target(tmp_path, mutate)
    want = copy.deepcopy(WANT)
    want["dashboard"] = {"rules": want["dashboard"]["rules"]}
    rows = plan_style(target, want, scopes=SCOPES, **ONE).to_dict("records")
    assert [r["action"] for r in rows] == ["skip"] * 3
    assert all("feature-flagged" in r["reason"] and "kept" in r["reason"] for r in rows)
    assert [r["current"] for r in rows] == ["4", "0", "0"]


def test_boilerplate_kept_counts_all_scopes(tmp_path, capsys):
    target = _target(tmp_path, _boilerplate_target)
    report: dict = {}
    build_styled(target, WANT, scopes=SCOPES, report=report, **ONE)
    assert report["boilerplate_kept"] == 5
    for scopes, n in ((("workbook",), 1), (("dashboards",), 3), (("sheets",), 1)):
        rep: dict = {}
        build_styled(target, WANT, scopes=scopes, report=rep, **ONE)
        assert rep["boilerplate_kept"] == n
    # the CLI line shows when the count is above zero, for a workbook-scope run too
    style_path = tmp_path / "want.style.json"
    style_path.write_text(json.dumps(WANT), encoding="utf-8")
    rc = cli.main(["style", "apply", str(style_path), target, "--scope", "workbook,sheets", "--sheet", "Sheet 1"])
    err = capsys.readouterr().err
    assert rc == 0
    assert "2 of them are values Tableau writes by default" in err
    # a target with no boilerplate: no line
    rc = cli.main(["style", "apply", str(style_path), str(BARE), "--scope", "workbook,sheets", "--sheet", "Sheet 1"])
    assert rc == 0
    assert "Tableau writes by default" not in capsys.readouterr().err


def test_default_scopes_unchanged():
    import inspect
    from py_tbparse import apply_style
    for fn in (plan_style, build_styled, apply_style, make_template, apply_template):
        params = inspect.signature(fn).parameters
        name = "scopes" if "scopes" in params else "style_scopes"
        assert tuple(params[name].default) == ("workbook", "dashboards"), fn.__name__
    ap = cli.build_style_arg_parser()
    assert ap.parse_args(["apply", "s.style.json", "t.twb"]).scope == "workbook,dashboards"


def test_field_bound_present_counted(tmp_path, capsys):
    def mutate(doc):
        _add_workbook_rule(doc, "all", "margin", "4", field="[ds].[none:x:nk]")
        db = doc.xpath("/workbook/dashboards/dashboard")[0]
        zone = db.xpath(".//zone[@id='6']")[0]
        zs = etree.SubElement(zone, "zone-style")
        etree.SubElement(zs, "format", attr="margin", value="4", field="[ds].[none:x:nk]")
        table = doc.xpath("/workbook/worksheets/worksheet[@name='Sheet 1']/table")[0]
        rule = etree.SubElement(table.find("style"), "style-rule", element="header")
        etree.SubElement(rule, "format", attr="border-width", value="0", field="[ds].[none:x:nk]")
    target = _target(tmp_path, mutate)
    plan = plan_style(target, WANT, scopes=SCOPES, **ONE)
    byattr = {(r["scope"], r["attr"]): r["action"] for r in plan.to_dict("records")}
    assert byattr[("workbook", "margin")] == "add"           # another key: still added beside the bound one
    assert byattr[("dashboards", "margin")] == "add"
    assert byattr[("sheets", "border-width")] == "add"
    assert plan.attrs["field_bound_present"] == {"workbook": 1, "dashboards": 1, "sheets": 1}
    report: dict = {}
    out = etree.fromstring(build_styled(target, WANT, scopes=SCOPES, report=report, **ONE)).getroottree()
    assert report["field_bound_present"] == {"workbook": 1, "dashboards": 1, "sheets": 1}
    bound = out.xpath("//format[@field]")
    assert len(bound) == 3 and all(f.get("value") in ("4", "0") for f in bound)
    # a target without one counts zero
    rep0: dict = {}
    build_styled(str(BARE), WANT, scopes=SCOPES, report=rep0, **ONE)
    assert rep0["field_bound_present"] == {"workbook": 0, "dashboards": 0, "sheets": 0}
    style_path = tmp_path / "want.style.json"
    style_path.write_text(json.dumps(WANT), encoding="utf-8")
    cli.main(["style", "apply", str(style_path), target, "--scope", "workbook,dashboards,sheets", "--sheet", "Sheet 1"])
    assert "3 key(s) also have a format bound to a field; those are not touched" in capsys.readouterr().err
