"""`style apply` for the workbook scope (WP7 slice 2b): plan_style, build_styled, apply_style. A format the target
already has is explicit and is kept unless force; the output is always a new file. Nothing here was opened in
Tableau; the schema check proves structure only. Fixtures: tests/fixtures/style/format-*.twb (hand made)."""

import json
import os
import sys
import zipfile
from pathlib import Path

import pytest
from lxml import etree

sys.path.insert(0, str(Path(__file__).parent))

from schema_check import new_schema_errors   # noqa: E402

from py_tbparse import (   # noqa: E402
    StyleError,
    TwbParser,
    apply_style,
    build_styled,
    cli,
    extract_style,
    load_style,
    integrity_check,
    make_scaffold,
    apply_scaffold,
    plan_style,
    read_palettes,
)

FIX = Path(__file__).parent / "fixtures"
STYLE = FIX / "style"
SRC = str(STYLE / "format-source.twb")
TARGET = str(STYLE / "format-target.twb")
BARE = str(STYLE / "format-bare.twb")
V2 = STYLE / "format.style.json"
TWBX = str(FIX / "test_for_zip.twbx")

FONTS = {"all": {"font-family": "Segoe UI", "font-size": "10"}}


def _style(**sections):
    base = json.loads(V2.read_text(encoding="utf-8"))
    base.update(sections)
    return base


def _fonts_only(fonts=None, rules=None):
    return _style(fonts=fonts if fonts is not None else FONTS, workbook_rules=rules or [], dashboard={}, sheet_defaults=[])


def _doc(data: bytes):
    return etree.fromstring(data).getroottree()


def _rule(doc, element):
    return doc.xpath("/workbook/style/style-rule[@element=$e]", e=element)


def _formats(doc, element):
    return [(f.get("attr"), f.get("value"), f.get("scope")) for f in _rule(doc, element)[0].findall("format")]


def _c14n(path_or_bytes):
    root = etree.fromstring(path_or_bytes if isinstance(path_or_bytes, bytes) else Path(path_or_bytes).read_bytes())
    return etree.tostring(root, method="c14n")


def _actions(plan):
    return list(zip(plan["where"], plan["attr"], plan["action"]))


def test_apply_adds_missing_style_block(tmp_path):
    data = build_styled(BARE, _fonts_only(), scopes=("workbook",))
    doc = _doc(data)
    children = [c.tag for c in doc.getroot() if isinstance(c.tag, str)]
    i = children.index("style")
    assert children[i - 1] == "preferences" and children[i + 1] == "datasources"
    assert _formats(doc, "all") == [("font-family", "Segoe UI", None), ("font-size", "10", None)]
    out = tmp_path / "bare_styled.twb"
    out.write_bytes(data)
    assert new_schema_errors(BARE, str(out)) == []
    assert len(TwbParser(str(out)).get_datasources()) == len(TwbParser(BARE).get_datasources())
    # the rest of the workbook is as it was: dropping the new block gives back the input
    again = _doc(data)
    again.getroot().remove(again.getroot().find("style"))
    assert _c14n(etree.tostring(again)) == _c14n(BARE)
    # the block is indented like its neighbours
    text = data.decode("utf-8")
    assert "\n  <style>\n    <style-rule element=\"all\">\n      <format attr=\"font-family\" value=\"Segoe UI\"/>" in text


def test_apply_adds_rule_and_format():
    rep = {}
    data = build_styled(TARGET, _fonts_only(fonts={"title": {"font-family": "Arial", "color": "#1A3A5C"}, "tooltip": {"font-size": "9"}}),
                        scopes=("workbook",), report=rep)
    doc = _doc(data)
    assert _formats(doc, "title") == [("font-family", "Arial", None), ("color", "#1A3A5C", None)]   # appended at the end
    assert _formats(doc, "tooltip") == [("font-size", "9", None)]
    elements = [r.get("element") for r in doc.xpath("/workbook/style/style-rule")]
    assert elements == ["title", "tooltip"]                                                          # new rule after the last real one
    assert rep["added"] == ["workbook: title/color", "workbook: tooltip/font-size"] and rep["same"] == ["workbook: title/font-family"]
    assert new_schema_errors(TARGET, data) == []


def test_new_rule_goes_after_the_last_real_rule_and_first_in_a_flag_only_style(tmp_path):
    # SRC has real rules after a flag tag: the new rule goes after the last real one, the flag tag stays first
    data = build_styled(SRC, _fonts_only(fonts={}, rules=[{"element": "worksheet", "formats": [{"attr": "color", "value": "#000000"}]}]),
                        scopes=("workbook",))
    doc = _doc(data)
    kids = [c.tag for c in doc.xpath("/workbook/style")[0]]
    assert kids[0].startswith("_.fcp.") and kids[1:] == ["style-rule"] * 4
    assert _formats(doc, "worksheet")[-1] == ("color", "#000000", None)
    # a <style> holding only a flag tag gets the rule first
    wb = etree.parse(BARE)
    root = wb.getroot()
    st = etree.Element("style")
    etree.SubElement(st, "_.fcp.MarkAnimation.true...style-rule", element="animation")
    root.find("datasources").addprevious(st)
    p = tmp_path / "flag.twb"
    p.write_bytes(etree.tostring(wb, xml_declaration=True, encoding="utf-8"))
    kids = [c.tag for c in _doc(build_styled(str(p), _fonts_only(), scopes=("workbook",))).xpath("/workbook/style")[0]]
    assert kids == ["style-rule", "_.fcp.MarkAnimation.true...style-rule"]


def test_explicit_format_kept():
    rep = {}
    data = build_styled(TARGET, _fonts_only(fonts={"title": {"font-family": "Segoe UI Semibold"}}), scopes=("workbook",), report=rep)
    assert rep["skipped"] == ["workbook: title/font-family"] and rep["added"] == [] and rep["forced"] == []
    assert _c14n(data) == _c14n(TARGET)                               # nothing to write: the tree is unchanged
    assert _formats(_doc(data), "title") == [("font-family", "Arial", None)]
    # the same holds for a default-looking value: any present format is explicit
    plan = plan_style(TARGET, _fonts_only(fonts={"title": {"font-family": "Tableau Book"}}), scopes=("workbook",))
    assert list(plan["action"]) == ["skip"] and plan["current"][0] == "Arial"
    assert "--force" in plan["reason"][0]


def test_force_replaces_in_place():
    rep = {}
    style = _fonts_only(fonts={"title": {"font-family": "Segoe UI Semibold", "font-size": "14"}})
    data = build_styled(TARGET, style, scopes=("workbook",), force=True, report=rep)
    doc = _doc(data)
    assert _formats(doc, "title") == [("font-family", "Segoe UI Semibold", None), ("font-size", "14", None)]   # position kept
    assert rep["forced"] == ["workbook: title/font-family"] and rep["added"] == ["workbook: title/font-size"]
    assert rep["counts"]["workbook"]["applied"] == 2
    # a clash under force is still reported as force in the plan, never as skip
    assert list(plan_style(TARGET, style, scopes=("workbook",), force=True)["action"]) == ["force", "add"]


def test_same_value_is_same():
    # colour case does not matter; other strings are compared exactly
    style = _fonts_only(fonts={"title": {"color": "#1a3a5c"}})
    assert list(plan_style(SRC, style, scopes=("workbook",))["action"]) == ["same"]
    assert list(plan_style(SRC, _fonts_only(fonts={"title": {"font-family": "tableau semibold"}}), scopes=("workbook",))["action"]) == ["skip"]
    assert list(plan_style(SRC, _fonts_only(fonts={"all": {"font-size": "10"}}), scopes=("workbook",))["action"]) == ["same"]
    assert list(plan_style(SRC, _fonts_only(fonts={"all": {"font-size": "10.0"}}), scopes=("workbook",))["action"]) == ["skip"]


def test_field_format_is_not_the_same_key():
    # SRC has worksheet/font-size bound to a field; a name-free worksheet font-size is a different key and is added
    plan = plan_style(SRC, _fonts_only(fonts={"worksheet": {"font-size": "9"}}), scopes=("workbook",))
    assert list(plan["action"]) == ["add"]
    doc = _doc(build_styled(SRC, _fonts_only(fonts={"worksheet": {"font-size": "9"}}), scopes=("workbook",)))
    fmts = doc.xpath("/workbook/style/style-rule[@element='worksheet']/format")
    assert [(f.get("attr"), f.get("field") is not None) for f in fmts] == [("background-color", False), ("font-size", True), ("font-size", False)]


def test_scope_attribute_keyed_separately():
    rules = [{"element": "worksheet", "formats": [{"attr": "color", "value": "#111111", "scope": "rows"},
                                                   {"attr": "color", "value": "#222222", "scope": "cols"}]}]
    data = build_styled(BARE, _fonts_only(fonts={}, rules=rules), scopes=("workbook",))
    assert _formats(_doc(data), "worksheet") == [("color", "#111111", "rows"), ("color", "#222222", "cols")]
    one = [{"element": "worksheet", "formats": [{"attr": "color", "value": "#111111", "scope": "rows"}]}]
    plan = plan_style(_write_tmp(data), _fonts_only(fonts={}, rules=one), scopes=("workbook",))
    assert list(plan["action"]) == ["same"] and plan["where"][0] == "worksheet (rows)"
    other = [{"element": "worksheet", "formats": [{"attr": "color", "value": "#333333", "scope": "cols"}]}]
    assert list(plan_style(_write_tmp(data), _fonts_only(fonts={}, rules=other), scopes=("workbook",))["action"]) == ["skip"]
    plain = [{"element": "worksheet", "formats": [{"attr": "color", "value": "#333333"}]}]
    assert list(plan_style(_write_tmp(data), _fonts_only(fonts={}, rules=plain), scopes=("workbook",))["action"]) == ["add"]


_TMP: list = []


def _write_tmp(data: bytes) -> str:
    import tempfile
    d = tempfile.mkdtemp(dir=_TMP[0]) if _TMP else tempfile.mkdtemp()
    p = Path(d) / "t.twb"
    p.write_bytes(data)
    return str(p)


@pytest.fixture(autouse=True)
def _tmpdir(tmp_path):
    _TMP[:] = [str(tmp_path)]
    yield
    _TMP.clear()


def test_on_clash_fail_writes_nothing(tmp_path, capsys):
    style = _fonts_only(fonts={"title": {"font-family": "Segoe UI Semibold"}, "all": {"font-size": "10"}})
    plan = plan_style(TARGET, style, scopes=("workbook",), on_clash="fail")
    assert list(plan["action"]) == ["fail", "add"]
    with pytest.raises(StyleError, match=r"title/font-family \(target has 'Arial'"):
        build_styled(TARGET, style, scopes=("workbook",), on_clash="fail")
    out = tmp_path / "x_styled.twb"
    with pytest.raises(StyleError):
        apply_style(TARGET, style, out, scopes=("workbook",), on_clash="fail")
    assert not out.exists()
    sj = tmp_path / "s.style.json"
    sj.write_text(json.dumps(style), encoding="utf-8")
    assert cli.main(["style", "apply", str(sj), TARGET, "--scope", "workbook", "--on-clash", "fail", "--write", "-o", str(out)]) == 5
    assert not out.exists() and "writes nothing" in capsys.readouterr().err
    with pytest.raises(StyleError, match="contradict"):
        plan_style(TARGET, style, force=True, on_clash="fail")
    with pytest.raises(StyleError, match="on_clash must be"):
        plan_style(TARGET, style, on_clash="rename")
    assert cli.main(["style", "apply", str(sj), TARGET, "--on-clash", "fail", "--force"]) == 4


def test_fcp_elements_byte_equal():
    before = etree.tostring(etree.parse(SRC).xpath("/workbook/style/*[starts-with(local-name(), '_.fcp.')]")[0])
    data = build_styled(SRC, _fonts_only(fonts={"all": {"font-family": "Arial"}, "tooltip": {"color": "#000000"}}),
                        scopes=("workbook",), force=True)
    after = _doc(data).xpath("/workbook/style/*[starts-with(local-name(), '_.fcp.')]")
    assert len(after) == 1 and etree.tostring(after[0]) == before
    # the manifest's flags and the datasource rules are untouched too
    assert _c14n(etree.tostring(_doc(data).xpath("/workbook/document-format-change-manifest")[0])) == \
        _c14n(etree.tostring(etree.parse(SRC).xpath("/workbook/document-format-change-manifest")[0]))


def test_unsupported_reported(tmp_path):
    plan = plan_style(BARE, V2)                                    # default scopes: workbook and dashboards
    by = {}
    for r in plan.itertuples():
        by.setdefault(r.scope, set()).add(r.action)
    assert by == {"workbook": {"add"}, "dashboards": {"add"}}      # dashboards are built since 2c
    sheets = plan_style(BARE, V2, scopes=("sheets",))              # built since 2d: one row per sheet and format
    assert set(sheets["action"]) == {"add"} and list(sheets["target"]) == ["Sheet 1", "Sheet 2"]
    rep = {}
    apply_style(BARE, V2, tmp_path / "o.twb", scopes=("workbook", "sheets"), report=rep)
    assert rep["counts"]["sheets"]["added"] == 2 and rep["counts"]["workbook"]["added"] == 6
    assert rep["unsupported"] == []
    # with the sheets scope only, no dashboard formatting reached the file
    assert _doc((tmp_path / "o.twb").read_bytes()).xpath("count(//dashboard//zone-style)") == \
        etree.parse(BARE).xpath("count(//dashboard//zone-style)")
    with pytest.raises(StyleError, match="unknown scope"):
        plan_style(BARE, V2, scopes=("everything",))


def test_self_apply_is_noop(tmp_path):
    for wb in (SRC, TARGET, BARE):
        style = extract_style(wb)
        rep = {}
        data = build_styled(wb, style, scopes=("workbook",), report=rep)
        assert rep["added"] == [] and rep["skipped"] == [] and rep["forced"] == []
        assert _c14n(data) == _c14n(wb), wb
        plan = plan_style(wb, style)                                # default scopes: same, or a kept mixed value
        assert set(plan["action"]) <= {"same", "skip", "no-target"}
        assert not (plan["scope"].eq("workbook") & plan["action"].eq("skip")).any()
    # a workbook given directly as the style is extracted on the fly: the same thing
    assert set(plan_style(SRC, SRC, scopes=("workbook",))["action"]) == {"same"}


def test_apply_extracted_style_to_other_workbook(tmp_path):
    out = apply_style(BARE, SRC, tmp_path / "bare_from_src.twb", scopes=("workbook",))
    assert extract_style(out, scopes=("workbook",))["fonts"] == extract_style(SRC, scopes=("workbook",))["fonts"]
    assert extract_style(out, scopes=("workbook",))["workbook_rules"] == extract_style(SRC, scopes=("workbook",))["workbook_rules"]
    assert new_schema_errors(BARE, out) == []


def test_never_overwrites_files(tmp_path):
    work = tmp_path / "t.twb"
    work.write_bytes(Path(BARE).read_bytes())
    before = work.read_bytes()
    style = _fonts_only()
    with pytest.raises(FileExistsError, match="the input"):
        apply_style(str(work), style, work, overwrite=True)
    with pytest.raises(FileExistsError, match="the input"):
        apply_style(str(work), style, work)
    assert work.read_bytes() == before
    default = apply_style(str(work), style, scopes=("workbook",))
    assert Path(default).name == "t_styled.twb" and Path(default).parent == tmp_path
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        apply_style(str(work), style)
    first = Path(default).read_bytes()
    apply_style(str(work), _fonts_only(fonts={"all": {"font-size": "12"}}), overwrite=True, scopes=("workbook",))
    assert Path(default).read_bytes() != first and work.read_bytes() == before
    with pytest.raises(StyleError, match="must end in .twb"):
        apply_style(str(work), style, tmp_path / "o.twbx")
    tps = STYLE / "Preferences.tps"
    with pytest.raises(StyleError, match="no formatting"):
        apply_style(str(tps), style, tmp_path / "o.tps")
    with pytest.raises(StyleError, match="no formatting"):
        plan_style(str(tps), style)
    assert not (tmp_path / "o.tps").exists() and not (tmp_path / "o.twbx").exists()
    with pytest.raises(StyleError, match="style must be"):
        plan_style(BARE, str(tps))


def test_hard_link_to_the_input_is_refused(tmp_path):
    work = tmp_path / "t.twb"
    work.write_bytes(Path(BARE).read_bytes())
    link = tmp_path / "link.twb"
    try:
        os.link(work, link)
    except (OSError, NotImplementedError, AttributeError):
        pytest.skip("hard links are not available here")
    before = work.read_bytes()
    with pytest.raises(FileExistsError, match="the input"):
        apply_style(str(work), _fonts_only(), link, overwrite=True)
    assert work.read_bytes() == before and link.read_bytes() == before


def test_twbx_members_copied(tmp_path):
    out = apply_style(TWBX, _fonts_only(), tmp_path / "zip_styled.twbx", scopes=("workbook",))
    with zipfile.ZipFile(TWBX) as a, zipfile.ZipFile(out) as b:
        assert a.namelist() == b.namelist()
        twb = next(n for n in a.namelist() if n.endswith(".twb"))
        for n in a.namelist():
            if n != twb:
                assert a.read(n) == b.read(n), n
        assert b.read(twb) != a.read(twb)
        assert b"font-family" in b.read(twb)
    assert TwbParser(out).xml_doc.xpath("/workbook/style/style-rule[@element='all']")


def test_flagged_style_block_is_kept_and_reported(tmp_path):
    # test_for_zip.twbx, like 90 of 200 corpus workbooks, has its style only as <_.fcp.X.false...style>
    flagged = "_.fcp.AnimationOnByDefault.false...style"
    with zipfile.ZipFile(TWBX) as z:
        twb = z.read(next(n for n in z.namelist() if n.endswith(".twb")))
    before = etree.tostring(etree.fromstring(twb).find(flagged))
    rep = {}
    out = apply_style(TWBX, _fonts_only(), tmp_path / "f.twbx", scopes=("workbook",), report=rep)
    with zipfile.ZipFile(out) as z:
        root = etree.fromstring(z.read(next(n for n in z.namelist() if n.endswith(".twb"))))
    assert etree.tostring(root.find(flagged)) == before                 # never edited
    tags = [c.tag for c in root if isinstance(c.tag, str)]
    # the plain style goes after the flagged block: the other way round the 2026.2 schema rejects the flagged element
    assert tags.index("preferences") < tags.index(flagged) < tags.index("style") < tags.index("datasources")
    assert any("feature-flagged" in w for w in rep["warnings"])
    plan = plan_style(TWBX, _fonts_only(), scopes=("workbook",))
    assert "feature-flagged" in plan["reason"][0] and "unverified" in plan["reason"][0]


FLAG = "_.fcp.AnimationOnByDefault.false..."


def _flagged_wb(tmp_path):
    """format-bare.twb with its only workbook style held as a flagged block that sets all/font-size=14."""
    doc = etree.parse(BARE)
    assert doc.getroot().find("style") is None
    block = etree.Element(FLAG + "style")
    rule = etree.SubElement(block, FLAG + "style-rule", element="all")
    etree.SubElement(rule, FLAG + "format", attr="font-size", value="14")
    doc.getroot().find("preferences").addnext(block)
    p = tmp_path / "flagged.twb"
    p.write_bytes(etree.tostring(doc, xml_declaration=True, encoding="utf-8"))
    return str(p)


def _size(value):
    return _fonts_only(fonts={"all": {"font-size": value}})


def test_flagged_block_value_is_current_and_skipped(tmp_path):
    # the flagged block sets all/font-size=14; a plain <style> beside it would shadow that value
    wb = _flagged_wb(tmp_path)
    plan = plan_style(wb, _size("10"), scopes=("workbook",))
    assert list(plan["action"]) == ["skip"] and list(plan["current"]) == ["14"]
    assert "feature-flagged" in plan["reason"][0]
    rep = {}
    data = build_styled(wb, _size("10"), scopes=("workbook",), report=rep)
    root = etree.fromstring(data)
    assert root.find("style") is None                      # no plain <style> was added
    assert rep["counts"]["workbook"]["skipped"] == 1 and rep["counts"]["workbook"]["applied"] == 0
    assert etree.tostring(root.find(FLAG + "style")) == etree.tostring(etree.parse(wb).getroot().find(FLAG + "style"))
    assert list(plan_style(wb, _size("10"), scopes=("workbook",), on_clash="fail")["action"]) == ["fail"]


def test_flagged_block_same_value_and_force(tmp_path):
    wb = _flagged_wb(tmp_path)
    assert list(plan_style(wb, _size("14"), scopes=("workbook",))["action"]) == ["same"]
    forced = plan_style(wb, _size("10"), scopes=("workbook",), force=True)
    assert list(forced["action"]) == ["add"] and "feature-flagged" in forced["reason"][0]
    other = plan_style(wb, _fonts_only(fonts={"all": {"font-family": "Arial"}}), scopes=("workbook",))
    assert list(other["action"]) == ["add"]                # a key the flagged block does not set is still added


def test_report_counts():
    rep = {}
    style = _fonts_only(fonts={"all": {"font-size": "10", "font-weight": "bold"}, "title": {"font-family": "Arial", "font-size": "20"}},
                        rules=[{"element": "worksheet", "formats": [{"attr": "background-color", "value": "#fff"}]}])
    build_styled(TARGET, style, scopes=("workbook",), report=rep)
    c = rep["counts"]["workbook"]
    assert c == {"added": 4, "same": 1, "skipped": 0, "forced": 0, "unsupported": 0, "no_target": 0, "applied": 4}
    assert rep["warnings"] and all("may not exist" in w for w in rep["warnings"])
    rep = {}
    build_styled(SRC, _fonts_only(fonts={"title": {"font-family": "Arial", "color": "#1A3A5C"}}), scopes=("workbook",), report=rep)
    assert rep["counts"]["workbook"]["skipped"] == 1 and rep["counts"]["workbook"]["same"] == 1
    assert list(rep["counts"]) == ["workbook"]


def test_unknown_names_raise():
    with pytest.raises(StyleError, match="no dashboard called 'Nope'"):
        plan_style(SRC, V2, dashboards=["Nope"])
    with pytest.raises(StyleError, match="no sheet called 'Nope'"):
        plan_style(SRC, V2, sheets=["Sheet 1", "Nope"])
    assert len(plan_style(SRC, V2, dashboards=["setTest"], sheets=["Sheet 1"], scopes=("workbook",))) == 6


def test_style_from_v1_file_and_palettes(tmp_path):
    v1 = {"format": "py-tbparse-style", "version": 1, "name": "old", "description": "", "created": "x", "py_tbparse_version": "0",
          "sources": [], "palettes": [{"name": "A", "type": "regular", "colors": ["#112233"], "attrs": {}}]}
    p = tmp_path / "old.style.json"
    p.write_text(json.dumps(v1), encoding="utf-8")
    assert plan_style(BARE, p).empty
    plain = apply_style(BARE, p, tmp_path / "plain.twb")
    assert read_palettes(plain) == []                                  # palettes are ignored unless asked
    withp = apply_style(BARE, p, tmp_path / "withp.twb", palettes=True)
    assert [x["name"] for x in read_palettes(withp)] == ["A"]
    # palettes and formatting together, in one file; the palette clash policy is its own
    rep = {}
    both = apply_style(BARE, V2, tmp_path / "both.twb", scopes=("workbook",), palettes=True, report=rep)
    assert [x["name"] for x in read_palettes(both)] == ["Acme Brand"] and rep["palettes"]["added"] == ["Acme Brand"]
    assert extract_style(both, scopes=("workbook",))["fonts"]["all"]["font-size"] == "10"
    assert new_schema_errors(BARE, both) == []
    with pytest.raises(StyleError, match="palette name already used"):
        build_styled(both, _style(palettes=[{"name": "Acme Brand", "type": "regular", "colors": ["#000000"], "attrs": {}}]),
                     scopes=("workbook",), palettes=True)
    # a bad dict is refused before anything is planned
    with pytest.raises(StyleError):
        plan_style(BARE, _style(fonts={"all": {"nope": "1"}}))


# -------------------------------------------------------------------- CLI --

def test_cli_plan_only_writes_nothing(tmp_path, capsys):
    before = set(STYLE.iterdir())
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "workbook"]) == 0
    cap = capsys.readouterr()
    assert "font-family" in cap.out and "add" in cap.out and "plan only, nothing written" in cap.err
    assert set(STYLE.iterdir()) == before                                  # no _styled file beside the target
    assert cli.main(["style", "apply", str(V2), TARGET, "--scope", "workbook", "--format", "json"]) == 0
    cap = capsys.readouterr()
    rows = json.loads(cap.out)
    assert {r["action"] for r in rows} == {"add", "skip"} and "would be kept" in cap.err


def test_cli_write_exit_codes(tmp_path, capsys):
    out = tmp_path / "o.twb"
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "workbook", "--write", "-o", str(out)]) == 0
    err = capsys.readouterr().err
    assert "wrote" in err and "workbook: applied 6 (added 6, forced 0), same 0, skipped 0" in err
    assert "nothing here has been opened in Tableau" in err and "marks keep their colours" in err
    assert "font family 'Segoe UI' may not exist" in err
    # exit 1: existing output, the input, a missing target, an unknown dashboard, a tps target, a bad style
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "workbook", "--write", "-o", str(out)]) == 5
    assert "refusing to overwrite" in capsys.readouterr().err
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "workbook", "--write", "-o", BARE, "--overwrite"]) == 5
    assert cli.main(["style", "apply", str(V2), str(tmp_path / "missing.twb")]) == 4
    assert cli.main(["style", "apply", str(V2), BARE, "--dashboard", "Nope"]) == 4
    assert cli.main(["style", "apply", str(V2), str(STYLE / "Preferences.tps")]) == 4
    assert cli.main(["style", "apply", str(STYLE / "bad-format.style.json"), BARE]) == 4
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "elsewhere"]) == 4
    capsys.readouterr()
    # exit 7: something had no target (a dashboard without a title zone) but the rest was written
    out2 = tmp_path / "o2.twb"
    no_title = _variant(tmp_path, BARE, lambda t: [z.getparent().remove(z) for z in t.xpath("//dashboard//zone[@type-v2='title']")], "nt.twb")
    assert cli.main(["style", "apply", str(V2), no_title, "--scope", "dashboards", "--write", "-o", str(out2)]) == 7
    err = capsys.readouterr().err
    assert out2.exists() and "no target 1" in err and "not written (unsupported or no target)" in err
    # a skip is not an error: the format was kept and it says so
    out3 = tmp_path / "o3.twb"
    assert cli.main(["style", "apply", str(V2), TARGET, "--scope", "workbook", "--write", "-o", str(out3)]) == 0
    err = capsys.readouterr().err
    assert "skipped 1" in err and "kept (the target already sets them): workbook: title/font-family" in err
    assert cli.main(["style", "apply", str(V2), TARGET, "--scope", "workbook", "--force", "--write", "-o", str(tmp_path / "o4.twb")]) == 0
    assert "forced 1" in capsys.readouterr().err
    assert _formats(_doc((tmp_path / "o4.twb").read_bytes()), "title")[0] == ("font-family", "Segoe UI Semibold", None)


def test_cli_palettes_flag(tmp_path, capsys):
    out = tmp_path / "p.twb"
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "workbook", "--palettes", "--write", "-o", str(out)]) == 0
    assert "palettes: added 1" in capsys.readouterr().err and read_palettes(out)
    off = tmp_path / "np.twb"
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "workbook", "--write", "-o", str(off)]) == 0
    assert read_palettes(off) == [] and load_style(V2)["version"] == 2


# ---- WP7-2c: dashboard roles and rules --------------------------------------------------------------------------

ROLE_STYLE = _style(fonts={}, workbook_rules=[], sheet_defaults=[])
D_ONLY = ("dashboards",)


def _zone(doc, zid, db="setTest"):
    return doc.xpath("/workbook/dashboards/dashboard[@name=$d]//zones//zone[@id=$i]", d=db, i=str(zid))[0]


def _variant(tmp_path, source, edit, name="v.twb"):
    """A copy of a fixture with `edit(tree)` applied (the fixtures stay as they are)."""
    tree = etree.parse(source)
    edit(tree)
    path = tmp_path / name
    path.write_bytes(etree.tostring(tree, xml_declaration=True, encoding="utf-8"))
    return str(path)


def _two_dashboards(tree):
    dashboards = tree.xpath("/workbook/dashboards")[0]
    second = etree.fromstring(etree.tostring(dashboards[0]))
    second.set("name", "other")
    for sid in second.xpath(".//simple-id"):
        sid.set("uuid", "{00000000-0000-0000-0000-000000000001}")
    dashboards.append(second)


def test_roles_classified():
    plan = plan_style(TARGET, ROLE_STYLE, scopes=D_ONLY, force=True)
    roles = {}
    for r in plan.itertuples():
        role, _, zid = r.where.split(" ")[0], None, r.where.split(" ")[-1]
        roles.setdefault(role, set()).add(zid)
    assert roles == {"root": {"4"}, "container": {"7", "8"}, "sheet": {"3", "5", "9"}, "title": {"6"}} \
        or (set(roles) == {"root", "container", "sheet", "title", "dash-title"} and "10" not in str(roles))
    assert not plan["where"].str.endswith(" 10").any() and not plan["where"].str.endswith(" 11").any()
    assert not plan["where"].str.startswith("filter").any()


def test_bare_target_gets_zone_styles(tmp_path):
    data = build_styled(BARE, ROLE_STYLE, scopes=D_ONLY)
    doc = _doc(data)
    for zid, expect in (("4", ["background-color", "margin"]), ("6", ["background-color", "padding"]),
                        ("3", ["border-color", "border-style", "border-width", "margin"]), ("7", ["margin"])):
        z = _zone(doc, zid)
        assert z[-1].tag == "zone-style", zid                      # last child of the zone
        assert [f.get("attr") for f in z[-1]] == expect
    assert new_schema_errors(BARE, data) == []
    out = tmp_path / "o.twb"
    out.write_bytes(data)
    parser = TwbParser(str(out))
    assert parser.xml_doc.xpath("count(//dashboard)") == 1
    assert integrity_check(parser.xml_doc) == integrity_check(TwbParser(BARE).xml_doc)


def test_zone_style_is_last_child():
    doc = _doc(build_styled(BARE, ROLE_STYLE, scopes=D_ONLY))
    z = _zone(doc, 7)
    assert [c.tag for c in z] == ["zone", "zone", "zone-style"]
    root = _zone(doc, 4)
    assert root[-1].tag == "zone-style" and [c.tag for c in root][:3] == ["zone", "zone", "zone"]


def test_background_only_on_root():
    style = _style(fonts={}, workbook_rules=[], sheet_defaults=[], dashboard={"background": "#EEEEEE"})
    doc = _doc(build_styled(BARE, style, scopes=D_ONLY))
    got = doc.xpath("//dashboard//zone-style/format[@attr='background-color']")
    assert [f.getparent().getparent().get("id") for f in got] == ["4"] and got[0].get("value") == "#EEEEEE"


def test_unnamed_role_zones_untouched():
    before = _doc(Path(BARE).read_bytes())
    after = _doc(build_styled(BARE, ROLE_STYLE, scopes=D_ONLY))
    for zid in (10, 11):
        assert etree.tostring(_zone(before, zid), with_tail=False) == etree.tostring(_zone(after, zid), with_tail=False)
    tfter = _doc(build_styled(TARGET, ROLE_STYLE, scopes=D_ONLY, force=True))
    assert etree.tostring(_zone(etree.parse(TARGET), 10), with_tail=False) == etree.tostring(_zone(tfter, 10), with_tail=False)


def test_device_layouts_untouched(tmp_path):
    block = ("<devicelayouts><devicelayout name='Phone' auto-generated='true'><zones><zone h='100000' id='20' "
             "type-v2='layout-basic' w='100000' x='0' y='0'><zone-style><format attr='margin' value='4' />"
             "</zone-style></zone></zones></devicelayout></devicelayouts>")
    text = Path(BARE).read_text(encoding="utf-8").replace("</zones>\n", "</zones>\n" + block + "\n", 1)
    assert block in text
    path = tmp_path / "dev.twb"
    path.write_text(text, encoding="utf-8")
    plan = plan_style(str(path), ROLE_STYLE, scopes=D_ONLY, force=True)
    assert not plan["where"].str.endswith(" 20").any()
    data = build_styled(str(path), ROLE_STYLE, scopes=D_ONLY, force=True)
    old = etree.tostring(etree.parse(str(path)).xpath("//devicelayouts")[0])
    assert etree.tostring(_doc(data).xpath("//devicelayouts")[0]) == old
    assert new_schema_errors(str(path), data) == []


def test_missing_title_zone_is_no_target(tmp_path):
    def drop(tree):
        z = _zone(tree, 6)
        z.getparent().remove(z)
    path = _variant(tmp_path, TARGET, drop)
    plan = plan_style(path, ROLE_STYLE, scopes=D_ONLY)
    gone = plan[plan["action"] == "no-target"]
    assert list(gone["where"]) == ["title"] and "no title zone" in gone["reason"].iloc[0]
    rep = {}
    data = build_styled(path, ROLE_STYLE, scopes=D_ONLY, report=rep)
    assert rep["counts"]["dashboards"]["no_target"] == 1 and rep["no_target"] == ["dashboards: title/"]
    assert _doc(data).xpath("count(//zone[@type-v2='title'])") == 0


def test_dashboard_filter_and_unknown_name(tmp_path):
    path = _variant(tmp_path, BARE, _two_dashboards)
    data = build_styled(path, ROLE_STYLE, scopes=D_ONLY, dashboards=["setTest"])
    doc = _doc(data)
    assert doc.xpath("count(//dashboard[@name='setTest']//zone-style)") > 0
    assert doc.xpath("count(//dashboard[@name='other']//zone-style)") == 0
    assert set(plan_style(path, ROLE_STYLE, scopes=D_ONLY, dashboards=["other"])["target"]) == {"other"}
    with pytest.raises(StyleError, match="setTest"):
        plan_style(path, ROLE_STYLE, scopes=D_ONLY, dashboards=["Nope"])


def test_explicit_zone_format_kept():
    style = _style(fonts={}, workbook_rules=[], sheet_defaults=[], dashboard={"roles": {"sheet": {"margin": "4"}}})
    plan = plan_style(TARGET, style, scopes=D_ONLY)
    assert set(plan["action"]) == {"skip"} and set(plan["current"]) == {"1"}
    kept = _doc(build_styled(TARGET, style, scopes=D_ONLY))
    assert kept.xpath("//zone[@id='3']/zone-style/format[@attr='margin']/@value") == ["1"]
    idx = [f.get("attr") for f in etree.parse(TARGET).xpath("//zone[@id='3']/zone-style")[0]].index("margin")
    forced = _doc(build_styled(TARGET, style, scopes=D_ONLY, force=True))
    fmts = forced.xpath("//zone[@id='3']/zone-style")[0]
    assert fmts[idx].get("attr") == "margin" and fmts[idx].get("value") == "4"
    assert set(plan_style(TARGET, style, scopes=D_ONLY, force=True)["action"]) == {"force"}


def test_boilerplate_counted(tmp_path):
    def boiler(tree):
        z = _zone(tree, 3)
        zs = etree.SubElement(z, "zone-style")
        etree.SubElement(zs, "format", attr="margin", value="4")
    path = _variant(tmp_path, BARE, boiler)
    style = _style(fonts={}, workbook_rules=[], sheet_defaults=[], dashboard={"roles": {"sheet": {"margin": "8"}}})
    rep = {}
    plan = plan_style(path, style, scopes=D_ONLY)
    assert sorted(plan["action"]) == ["add", "add", "skip"]
    build_styled(path, style, scopes=D_ONLY, report=rep)
    assert rep["boilerplate_kept"] == 1 and rep["counts"]["dashboards"]["skipped"] == 1
    other = {}
    build_styled(TARGET, style, scopes=D_ONLY, report=other)       # margin 1 is not boilerplate
    assert other["boilerplate_kept"] == 0


def test_same_value_is_same_for_zones(tmp_path):
    def lower(tree):
        z = _zone(tree, 6)
        zs = etree.SubElement(z, "zone-style")
        etree.SubElement(zs, "format", attr="background-color", value="#1a3a5c")
    path = _variant(tmp_path, BARE, lower)
    plan = plan_style(path, ROLE_STYLE, scopes=D_ONLY)
    row = plan[(plan["where"] == "title zone 6") & (plan["attr"] == "background-color")]
    assert list(row["action"]) == ["same"]


def test_dashboard_rules_written(tmp_path):
    style = _style(fonts={}, workbook_rules=[], sheet_defaults=[], dashboard={"rules": ROLE_STYLE["dashboard"]["rules"]})
    doc = _doc(build_styled(BARE, style, scopes=D_ONLY))
    db = doc.xpath("//dashboard")[0]
    assert len(db.findall("style")) == 1                           # the empty <style /> was reused
    kids = [c.tag for c in db if isinstance(c.tag, str)]
    assert kids.index("style") + 1 == kids.index("size")
    assert db.xpath("style/style-rule[@element='dash-title']/format/@value") == ["Segoe UI Semibold"]
    assert new_schema_errors(BARE, etree.tostring(doc)) == []

    def no_style(tree):
        st = tree.xpath("//dashboard/style")[0]
        st.getparent().remove(st)
    path = _variant(tmp_path, BARE, no_style)
    data = build_styled(path, style, scopes=D_ONLY)
    db = _doc(data).xpath("//dashboard")[0]
    kids = [c.tag for c in db if isinstance(c.tag, str)]
    assert kids[:2] == ["style", "size"] and len(db.findall("style")) == 1
    assert new_schema_errors(path, data) == []


def test_dashboard_rule_kept_and_forced():
    style = _style(fonts={}, workbook_rules=[], sheet_defaults=[], dashboard={"rules": [
        {"element": "dash-title", "formats": [{"attr": "font-family", "value": "Other Face"}]}]})
    rows = plan_style(SRC, style, scopes=D_ONLY)
    assert list(rows["action"]) == ["skip"]
    forced = plan_style(SRC, style, scopes=D_ONLY, force=True)
    assert list(forced["action"]) == ["force"]
    doc = _doc(build_styled(SRC, style, scopes=D_ONLY, force=True))
    assert doc.xpath("//dashboard/style/style-rule[@element='dash-title']/format[@attr='font-family']/@value") == ["Other Face"]


def test_on_clash_fail_on_zone_writes_nothing(tmp_path):
    out = tmp_path / "o.twb"
    with pytest.raises(StyleError, match="already set"):
        apply_style(TARGET, ROLE_STYLE, out, scopes=D_ONLY, on_clash="fail")
    assert not out.exists()


def test_self_apply_is_noop_for_dashboards():
    for wb in (SRC, TARGET, BARE):
        style = extract_style(wb)
        plan = plan_style(wb, style, scopes=D_ONLY)
        assert set(plan["action"]) <= {"same", "skip", "no-target"}, wb
        before = etree.tostring(etree.parse(wb).getroot())
        data = build_styled(wb, style, scopes=D_ONLY)
        assert _c14n(data) == _c14n(before), wb


def test_storyboard_and_zoneless_report(tmp_path):
    def odd(tree):
        dashboards = tree.xpath("/workbook/dashboards")[0]
        story = etree.fromstring(etree.tostring(dashboards[0]))
        story.set("name", "story")
        story.set("type", "storyboard")
        zoneless = etree.fromstring(etree.tostring(dashboards[0]))
        zoneless.set("name", "nozones")
        zoneless.remove(zoneless.find("zones"))
        dashboards.extend([story, zoneless])
    path = _variant(tmp_path, BARE, odd)
    plan = plan_style(path, ROLE_STYLE, scopes=D_ONLY)
    for name, why in (("story", "storyboard"), ("nozones", "no zones")):
        mine = plan[(plan["target"] == name) & (plan["attr"] == "")]
        assert set(mine["action"]) == {"no-target"} and len(mine) == 4 and why in mine["reason"].iloc[0]
    assert set(plan[plan["target"] == "setTest"]["action"]) == {"add"}
    build_styled(path, ROLE_STYLE, scopes=D_ONLY)


def test_scaffold_still_works(tmp_path):
    out = tmp_path / "styled.twb"
    apply_style(BARE, ROLE_STYLE, out, scopes=D_ONLY)
    scaffold = make_scaffold(str(out), "setTest")
    new = apply_scaffold(str(out), scaffold, "Copy", ["Sheet 1", "Sheet 2"], output_path=tmp_path / "scaf.twb", allow_empty=True)
    assert integrity_check(TwbParser(new).xml_doc) == []


def test_twbx_dashboard_restyle(tmp_path):
    src = tmp_path / "w.twbx"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("w.twb", Path(BARE).read_bytes())
        z.writestr("Data/readme.txt", b"member")
    out = apply_style(str(src), ROLE_STYLE, tmp_path / "w_styled.twbx", scopes=D_ONLY)
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(out) as b:
        assert a.namelist() == b.namelist()
        assert a.read("Data/readme.txt") == b.read("Data/readme.txt")
        assert b"zone-style" in b.read("w.twb") and a.read("w.twb") != b.read("w.twb")


def test_cli_dashboards_scope(tmp_path, capsys):
    out = tmp_path / "d.twb"
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "dashboards", "--write", "-o", str(out)]) == 0
    err = capsys.readouterr().err
    assert "dashboards: applied 19 (added 19, forced 0)" in err and "has been opened in Tableau" in err
    assert out.exists() and new_schema_errors(BARE, out.read_bytes()) == []
    # a plan on the target keeps formats: the boilerplate line appears when kept values are Tableau's defaults
    assert cli.main(["style", "apply", str(V2), TARGET, "--scope", "dashboards"]) == 0
    err = capsys.readouterr().err
    assert "would be kept" in err
    o2 = tmp_path / "d2.twb"
    assert cli.main(["style", "apply", str(V2), TARGET, "--scope", "dashboards", "--write", "-o", str(o2)]) == 0
    err = capsys.readouterr().err
    assert "skipped" in err
    assert cli.main(["style", "apply", str(V2), TARGET, "--scope", "dashboards", "--dashboard", "Nope"]) == 4


def test_cli_prints_boilerplate_line(tmp_path, capsys):
    def boiler(tree):
        zs = etree.SubElement(_zone(tree, 3), "zone-style")
        etree.SubElement(zs, "format", attr="margin", value="4")
    path = _variant(tmp_path, BARE, boiler)
    sty = tmp_path / "m.style.json"
    sty.write_text(json.dumps(_style(fonts={}, workbook_rules=[], sheet_defaults=[],
                                     dashboard={"roles": {"sheet": {"margin": "8"}}})), encoding="utf-8")
    assert cli.main(["style", "apply", str(sty), path, "--scope", "dashboards"]) == 0
    assert "1 of them are values Tableau writes by default" in capsys.readouterr().err
    assert cli.main(["style", "apply", str(sty), path, "--scope", "dashboards", "--write", "-o", str(tmp_path / "o.twb")]) == 0
    err = capsys.readouterr().err
    assert "1 of the kept formats are values Tableau writes by default (margin 4, no border); --force replaces them" in err


def _flag(tag):
    return "_.fcp.Test.false..." + tag


def test_feature_flagged_dashboard_formats_count_as_explicit(tmp_path):
    def flagged(tree):
        db = tree.xpath("//dashboard")[0]
        blk = etree.SubElement(db, _flag("style"))          # position is irrelevant to the planner
        rule = etree.SubElement(blk, _flag("style-rule"), element="dash-title")
        etree.SubElement(rule, _flag("format"), attr="font-family", value="Flagged Face")
        zs = etree.SubElement(_zone(tree, 3), _flag("zone-style"))
        etree.SubElement(zs, _flag("format"), attr="margin", value="1")
    path = _variant(tmp_path, BARE, flagged)
    plan = plan_style(path, ROLE_STYLE, scopes=D_ONLY)
    rule_row = plan[plan["where"] == "dash-title"].iloc[0]
    assert rule_row["action"] == "skip" and rule_row["current"] == "Flagged Face" and "feature-flagged" in rule_row["reason"]
    z = plan[(plan["where"] == "sheet zone 3") & (plan["attr"] == "margin")].iloc[0]
    assert z["action"] == "skip" and z["current"] == "1"
    kept = _doc(build_styled(path, ROLE_STYLE, scopes=D_ONLY))
    assert kept.xpath("//dashboard/style/style-rule[@element='dash-title']") == []
    assert kept.xpath("//zone[@id='3']/zone-style/format[@attr='margin']") == []
    assert set(plan_style(path, ROLE_STYLE, scopes=D_ONLY, on_clash="fail")["action"]) >= {"fail"}
    forced = plan_style(path, ROLE_STYLE, scopes=D_ONLY, force=True)
    assert forced[forced["where"] == "dash-title"].iloc[0]["action"] == "add"
    same = _style(fonts={}, workbook_rules=[], sheet_defaults=[], dashboard={"roles": {"sheet": {"margin": "1"}}})
    assert set(plan_style(path, same, scopes=D_ONLY)[lambda d: d["where"] == "sheet zone 3"]["action"]) == {"same"}


# ------------------------------------------------------------- WP7-2d: sheets scope --

def _sd(*rules):
    """A style holding only `sheet_defaults`; each rule is `(element, [(attr, value[, scope])...])`."""
    out = [{"element": e, "formats": [dict(attr=f[0], value=f[1], **({"scope": f[2]} if len(f) > 2 else {})) for f in fs]}
           for e, fs in rules]
    return _style(fonts={}, workbook_rules=[], dashboard={}, sheet_defaults=out)


def _sheet_styles(doc):
    return doc.xpath("/workbook/worksheets/worksheet/table/style")


def _sheet_fmts(doc, sheet, element):
    return [(f.get("attr"), f.get("value"), f.get("scope"), f.get("field"))
            for f in doc.xpath("/workbook/worksheets/worksheet[@name=$n]/table/style/style-rule[@element=$e]/format", n=sheet, e=element)]


BOLD = _sd(("header", [("font-weight", "bold")]))


def test_sheets_scope_is_opt_in(tmp_path):
    assert "sheets" not in set(plan_style(BARE, V2)["scope"])
    out = apply_style(BARE, V2, tmp_path / "d.twb")
    assert [etree.tostring(e) for e in _sheet_styles(etree.parse(out))] == [etree.tostring(e) for e in _sheet_styles(etree.parse(BARE))]
    err_out = tmp_path / "c.twb"
    assert cli.main(["style", "apply", str(V2), BARE, "--write", "-o", str(err_out)]) == 0
    assert [etree.tostring(e) for e in _sheet_styles(etree.parse(str(err_out)))] == [etree.tostring(e) for e in _sheet_styles(etree.parse(BARE))]


def test_sheet_apply_schema_and_opens(tmp_path):
    out = apply_style(BARE, V2, tmp_path / "s.twb", scopes=("sheets",))
    assert new_schema_errors(BARE, out) == []
    TwbParser(out)
    doc = etree.parse(out)
    for name in ("Sheet 1", "Sheet 2"):
        assert _sheet_fmts(doc, name, "header") == [("font-weight", "bold", None, None)]
    # `<style />` stayed between view and panes, and the pane style is byte-equal
    kids = [c.tag for c in doc.xpath("/workbook/worksheets/worksheet[1]/table")[0]]
    assert kids.index("view") < kids.index("style") < kids.index("panes")
    before = [etree.tostring(e) for e in etree.parse(BARE).xpath("//table/panes/pane/style")]
    assert [etree.tostring(e) for e in doc.xpath("//table/panes/pane/style")] == before


def test_sheet_style_created_between_view_and_panes(tmp_path):
    wb = _variant(tmp_path, BARE, lambda t: [s.getparent().remove(s) for s in t.xpath("//table/style")])
    out = apply_style(wb, BOLD, tmp_path / "n.twb", scopes=("sheets",))
    assert new_schema_errors(wb, out) == []
    kids = [c.tag for c in etree.parse(out).xpath("/workbook/worksheets/worksheet[1]/table")[0]]
    assert kids.index("view") + 1 == kids.index("style") == kids.index("panes") - 1


def test_scope_rows_cols_keyed_separately(tmp_path):
    wb = _variant(tmp_path, BARE, lambda t: _put(t, "Sheet 1", "header", [("font-size", "12", "rows")]))
    style = _sd(("header", [("font-size", "9")]))
    plan = plan_style(wb, style, scopes=("sheets",), sheets=["Sheet 1"])
    assert list(plan["action"]) == ["add"] and list(plan["where"]) == ["header"]
    other = _sd(("header", [("font-size", "9", "rows")]))
    plan = plan_style(wb, other, scopes=("sheets",), sheets=["Sheet 1"])
    assert list(plan["action"]) == ["skip"] and list(plan["current"]) == ["12"] and list(plan["where"]) == ["header (rows)"]
    doc = etree.parse(apply_style(wb, style, tmp_path / "r.twb", scopes=("sheets",), sheets=["Sheet 1"]))
    assert _sheet_fmts(doc, "Sheet 1", "header") == [("font-size", "12", "rows", None), ("font-size", "9", None, None)]


def _put(tree, sheet, element, formats, field=None):
    ws = tree.xpath("/workbook/worksheets/worksheet[@name=$n]", n=sheet)[0]
    style_el = ws.find("table/style")
    rule = style_el.find(f"style-rule[@element='{element}']")
    if rule is None:
        rule = etree.SubElement(style_el, "style-rule", element=element)
    for attr, value, *scope in formats:
        f = etree.SubElement(rule, "format", attr=attr, value=value)
        if scope and scope[0]:
            f.set("scope", scope[0])
        if field:
            f.set("field", field)


def test_sheet_explicit_kept_force_replaces(tmp_path):
    wb = _variant(tmp_path, BARE, lambda t: _put(t, "Sheet 1", "header", [("font-weight", "normal")]))
    plan = plan_style(wb, BOLD, scopes=("sheets",))
    assert list(zip(plan["target"], plan["action"])) == [("Sheet 1", "skip"), ("Sheet 2", "add")]
    kept = etree.parse(apply_style(wb, BOLD, tmp_path / "k.twb", scopes=("sheets",)))
    assert _sheet_fmts(kept, "Sheet 1", "header") == [("font-weight", "normal", None, None)]
    forced = etree.parse(apply_style(wb, BOLD, tmp_path / "f.twb", scopes=("sheets",), force=True))
    assert _sheet_fmts(forced, "Sheet 1", "header") == [("font-weight", "bold", None, None)]     # in place
    assert _sheet_fmts(forced, "Sheet 2", "header") == [("font-weight", "bold", None, None)]
    with pytest.raises(StyleError, match="already set"):
        build_styled(wb, BOLD, scopes=("sheets",), on_clash="fail")


def test_field_format_is_not_the_same_key_for_sheets(tmp_path):
    field = "[federated.x].[sum:Number of Records:qk]"
    wb = _variant(tmp_path, BARE, lambda t: _put(t, "Sheet 1", "header", [("font-weight", "normal")], field=field))
    plan = plan_style(wb, BOLD, scopes=("sheets",), sheets=["Sheet 1"])
    assert list(plan["action"]) == ["add"]
    doc = etree.parse(build_to(tmp_path, wb, BOLD, sheets=["Sheet 1"]))
    assert _sheet_fmts(doc, "Sheet 1", "header") == [("font-weight", "normal", None, field), ("font-weight", "bold", None, None)]
    assert all(f[3] is None for f in _sheet_fmts(doc, "Sheet 2", "header"))


def build_to(tmp_path, wb, style, **kw):
    out = tmp_path / "built.twb"
    apply_style(wb, style, out, scopes=("sheets",), overwrite=True, **kw)
    return str(out)


def test_sheet_field_formats_never_copied(tmp_path):
    style = extract_style(SRC, scopes=("sheets",), palettes=False)
    assert "field" not in json.dumps(style)
    out = apply_style(BARE, style, tmp_path / "x.twb", scopes=("sheets",))
    assert etree.parse(out).xpath("count(//worksheet/table/style//format[@field])") == 0
    assert extract_style(out, scopes=("sheets",), palettes=False)["sheet_defaults"] == style["sheet_defaults"]


def test_unknown_sheet_name_raises():
    with pytest.raises(StyleError, match="Sheet 1.*Sheet 2"):
        plan_style(BARE, BOLD, scopes=("sheets",), sheets=["Nope"])
    with pytest.raises(StyleError, match="no sheet called 'Nope'"):
        build_styled(BARE, BOLD, scopes=("sheets",), sheets=["Nope"])


def test_sheet_filter_narrows(tmp_path):
    doc = etree.parse(build_to(tmp_path, BARE, BOLD, sheets=["Sheet 2"]))
    assert _sheet_fmts(doc, "Sheet 1", "header") == [] and len(_sheet_fmts(doc, "Sheet 2", "header")) == 1


def test_sheet_title_runs_untouched(tmp_path):
    def runs(tree):
        return [etree.tostring(e) for e in tree.xpath("/workbook/worksheets/worksheet/layout-options/title")]
    out = build_to(tmp_path, SRC, _sd(("header", [("font-weight", "bold")]), ("title", [("font-size", "20")])), )
    assert runs(etree.parse(out)) == runs(etree.parse(SRC))
    forced = apply_style(SRC, BOLD, tmp_path / "ff.twb", scopes=("sheets",), force=True)
    assert runs(etree.parse(forced)) == runs(etree.parse(SRC))


def test_pane_style_untouched(tmp_path):
    out = apply_style(SRC, _sd(("header", [("font-weight", "normal")]), ("cell", [("text-align", "right")])),
                      tmp_path / "p.twb", scopes=("sheets",), force=True)
    panes = lambda p: [etree.tostring(e) for e in etree.parse(p).xpath("//table/panes/pane/style")]   # noqa: E731
    assert panes(out) == panes(SRC) and panes(SRC)


def test_sheet_flagged_block_is_explicit(tmp_path):
    def flag(tree):
        table = tree.xpath("/workbook/worksheets/worksheet[1]/table")[0]
        block = etree.Element("_.fcp.SomeFlag.true...style")
        rule = etree.SubElement(block, "_.fcp.SomeFlag.true...style-rule", element="header")
        etree.SubElement(rule, "format", attr="font-weight", value="normal")
        table.find("style").addprevious(block)
    wb = _variant(tmp_path, BARE, flag)
    plan = plan_style(wb, BOLD, scopes=("sheets",), sheets=["Sheet 1"])
    assert list(plan["action"]) == ["skip"] and list(plan["current"]) == ["normal"] and "feature-flagged" in plan["reason"][0]
    same = plan_style(wb, _sd(("header", [("font-weight", "normal")])), scopes=("sheets",), sheets=["Sheet 1"])
    assert list(same["action"]) == ["same"]
    out = apply_style(wb, BOLD, tmp_path / "ff.twb", scopes=("sheets",), sheets=["Sheet 1"], force=True)
    doc = etree.parse(out)
    assert doc.xpath("count(//worksheet[1]/table/*[starts-with(local-name(), '_.fcp.')])") == 1
    assert etree.tostring(doc.xpath("//worksheet[1]/table/*[starts-with(name(), '_.fcp.')]")[0]) == \
        etree.tostring(etree.parse(wb).xpath("//worksheet[1]/table/*[starts-with(name(), '_.fcp.')]")[0])
    assert _sheet_fmts(doc, "Sheet 1", "header") == [("font-weight", "bold", None, None)]
    assert new_schema_errors(wb, out) == []


def test_self_apply_is_noop_for_sheets(tmp_path):
    both = _variant(tmp_path, BARE, lambda t: [_put(t, n, "header", [("font-weight", "bold"), ("font-size", "9", "rows")])
                                               for n in ("Sheet 1", "Sheet 2")])
    for wb in (both, TARGET, BARE):
        style = extract_style(wb, scopes=("sheets",), palettes=False)
        plan = plan_style(wb, style, scopes=("sheets",))
        assert set(plan["action"]) <= {"same", "skip"}
        assert _c14n(build_styled(wb, style, scopes=("sheets",))) == _c14n(wb), wb
    # a workbook with the format on one sheet only: the other sheet gets it (added), the first is unchanged
    style = extract_style(SRC, scopes=("sheets",), palettes=False)
    plan = plan_style(SRC, style, scopes=("sheets",))
    assert list(zip(plan["target"], plan["action"])) == [("Sheet 1", "same"), ("Sheet 2", "add")]


def test_sheets_all_scopes_together_and_report(tmp_path):
    rep = {}
    out = apply_style(BARE, V2, tmp_path / "all.twb", scopes=("workbook", "dashboards", "sheets"), report=rep)
    assert rep["counts"]["sheets"]["applied"] == 2 and set(rep["counts"]) == {"workbook", "dashboards", "sheets"}
    assert new_schema_errors(BARE, out) == []


def test_cli_sheets(tmp_path, capsys):
    out = tmp_path / "o.twb"
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "sheets", "--write", "-o", str(out)]) == 0
    err = capsys.readouterr().err
    assert "sheets: applied 2" in err
    assert _sheet_fmts(etree.parse(str(out)), "Sheet 1", "header") == [("font-weight", "bold", None, None)]
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "sheets", "--sheet", "Nope"]) == 4
    assert cli.main(["style", "apply", str(V2), BARE, "--scope", "sheets", "--write", "-o", str(out)]) == 5
    # end to end: extract with sheets, apply onto the bare workbook
    st = tmp_path / "x.style.json"
    assert cli.main(["style", "extract", SRC, "-o", str(st), "--scope", "sheets", "--no-palettes"]) == 0
    out2 = tmp_path / "o2.twb"
    assert cli.main(["style", "apply", str(st), BARE, "--scope", "sheets", "--write", "-o", str(out2)]) == 0
    assert new_schema_errors(BARE, str(out2)) == []


def test_force_never_replaces_a_field_format_for_sheets(tmp_path):
    field = "[federated.x].[sum:Number of Records:qk]"
    def edit(t):
        _put(t, "Sheet 1", "header", [("font-weight", "normal")], field=field)
        _put(t, "Sheet 1", "header", [("font-weight", "italic")])
    wb = _variant(tmp_path, BARE, edit)
    plan = plan_style(wb, BOLD, scopes=("sheets",), sheets=["Sheet 1"], force=True)
    assert list(plan["action"]) == ["force"] and list(plan["current"]) == ["italic"]
    doc = etree.parse(build_to(tmp_path, wb, BOLD, sheets=["Sheet 1"], force=True))
    assert _sheet_fmts(doc, "Sheet 1", "header") == [("font-weight", "normal", None, field), ("font-weight", "bold", None, None)]
    # a rows-scoped format with the same attr is another key too
    wb2 = _variant(tmp_path, BARE, lambda t: (_put(t, "Sheet 1", "header", [("font-weight", "normal", "rows")], field=field),
                                              _put(t, "Sheet 1", "header", [("font-weight", "normal", "rows")])), "v2.twb")
    one = _sd(("header", [("font-weight", "bold", "rows")]))
    doc2 = etree.parse(build_to(tmp_path, wb2, one, sheets=["Sheet 1"], force=True))
    assert _sheet_fmts(doc2, "Sheet 1", "header") == [("font-weight", "normal", "rows", field), ("font-weight", "bold", "rows", None)]
