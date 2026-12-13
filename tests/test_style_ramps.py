"""Slice 1b (docs/specs/wp7-1b-ramps-to-palettes.md): colour ramps written inside a workbook as named palettes.
Fixture tests/fixtures/style/ramps.twb is hand-made (palettes.twb plus ramps in three sheets); no corpus content."""

import json
import sys
from pathlib import Path

import pytest
from lxml import etree

sys.path.insert(0, str(Path(__file__).parent))
from schema_check import new_schema_errors   # noqa: E402

from py_tbparse import (
    StyleError,
    TwbParser,
    check_style_file,
    export_palettes,
    import_palettes,
    inline_ramps,
    palette_records,
    palettes_table,
    plan_palette_import,
    read_palettes,
)
from py_tbparse import cli
from py_tbparse.style import PALETTE_COLUMNS, PALETTE_COLUMNS_INLINE

STYLE = Path(__file__).parent / "fixtures" / "style"
RAMPS = str(STYLE / "ramps.twb")
NAMED = ["Acme Brand", "Acme Ramp", "Acme Diverging"]
# the ramps of the fixture in document order that are written (generated names, spec 3.3)
WRITTEN = [
    "ramps ramp 1",                  # in the datasource's own style, field `[Calculation_1]` has no datasource part
    "ramps Pop2020 ramp",            # sheet 1, caption from the datasource column
    "ramps Pop2020 ramp (2)",        # same field, other colours
    "ramps no data ramp",            # a derived field name with a caption
    "ramps Sheet B ramp",            # Calculation_<digits> without caption: the sheet name
    "ramps Zzz ramp",                # a bare field name
    "ramps 品牌 色 ramp",              # a non-Latin caption, double space collapsed
    "My Custom Ramp",                # a name in the workbook is used as given
    "ramps ramp 13",                 # a field that cannot be read
]


def code_of(argv):
    try:
        return cli.main([str(a) for a in argv])
    except SystemExit as e:
        return e.code


def _worksheets(path) -> list[bytes]:
    return [etree.tostring(w) for w in TwbParser(str(path)).xml_doc.xpath("/workbook/worksheets/worksheet")]


def test_inline_off_by_default(tmp_path):
    assert [p["name"] for p in read_palettes(RAMPS)] == NAMED
    assert list(palettes_table(RAMPS).columns) == PALETTE_COLUMNS
    assert all("origin" not in r for r in palette_records(RAMPS))
    out = tmp_path / "a.tps"
    export_palettes(RAMPS, out)
    assert [p["name"] for p in read_palettes(str(out))] == NAMED


def test_inline_ramps_found_in_order():
    got = read_palettes(RAMPS, include_inline=True)
    assert [p["name"] for p in got] == NAMED + WRITTEN
    ramp = next(p for p in got if p["name"] == "ramps Pop2020 ramp")
    assert ramp["type"] == "ordered-sequential" and ramp["colors"] == ["#F0F0F0", "#9ECAE1", "#08519C"]
    assert ramp["attrs"] == {"custom": "true"}
    assert next(p for p in got if p["name"] == "ramps Pop2020 ramp (2)")["type"] == "ordered-diverging"


def test_generated_names():
    names = {r["name"] for r in inline_ramps(RAMPS)}
    assert "ramps Pop2020 ramp" in names             # caption from the datasource named in the field
    assert "ramps no data ramp" in names             # `none:Calculation_...:nk` stripped, then its caption
    assert "ramps Sheet B ramp" in names             # Calculation_<digits>, no caption: the sheet name
    assert "ramps Zzz ramp" in names                 # no caption: the bare name
    assert "ramps 品牌 色 ramp" in names               # non-Latin kept, whitespace collapsed
    assert "ramps ramp 1" in names and "ramps ramp 13" in names      # unparsable field: position among all ramps
    assert "My Custom Ramp" in names                 # Q11


def test_duplicates_and_name_dedup():
    ramps = inline_ramps(RAMPS)
    dup = [r for r in ramps if r["status"] == "duplicate"]
    assert len(dup) == 2 and {r["sheet"] for r in dup} == {"Sheet B"}
    names = [r["name"] for r in ramps if r["status"] in ("ok", "warning")]
    assert len(names) == len(set(names)) == len(WRITTEN)
    assert "ramps Pop2020 ramp (2)" in names                      # a different ramp with the same base name
    assert [r["name"] for r in dup] == ["ramps Pop2020 ramp", "Acme Ramp"]     # the first sheet's ramp wins; a named palette with the same colours wins               # the first sheet's ramp wins


def test_invalid_and_warning_ramps(tmp_path):
    ramps = {r["name"]: r for r in inline_ramps(RAMPS)}
    bad = [r for r in ramps.values() if r["status"] == "invalid"]
    assert sorted(r["reason"].split()[0] for r in bad) == ["colour", "the"]
    assert "more than 20 colours" in ramps["ramps Sheet B ramp"]["reason"] and len(ramps["ramps Sheet B ramp"]["colors"]) == 23
    assert "alpha" in ramps["ramps Zzz ramp"]["reason"]
    rep = {}
    assert [p["name"] for p in read_palettes(RAMPS, rep, include_inline=True)].count("ramps Pop2010 ramp") == 0
    assert rep["inline"]["invalid"] == 2 and rep["inline"]["warnings"] == 2 and rep["inline"]["duplicates"] == 2


def test_settings_dropped_and_reported(tmp_path):
    ramps = {r["name"]: r for r in reversed(inline_ramps(RAMPS))}      # the first of a duplicated name wins
    assert ramps["ramps Pop2020 ramp"]["settings"] == ["reverse"]
    assert ramps["ramps no data ramp"]["settings"] == ["num-steps", "center"]
    rep = {}
    out = tmp_path / "r.tps"
    export_palettes(RAMPS, out, include_inline=True, report=rep, on_clash="fail")
    assert rep["inline"] == {"found": 13, "exported": 9, "duplicates": 2, "invalid": 2, "warnings": 2, "settings_dropped": 2}
    text = out.read_text(encoding="utf-8")
    assert "reverse" not in text and "num-steps" not in text and "center" not in text


def test_export_roundtrip(tmp_path):
    rep = {}
    tps, js = tmp_path / "r.tps", tmp_path / "r.style.json"
    export_palettes(RAMPS, tps, include_inline=True, report=rep)
    export_palettes(RAMPS, js, include_inline=True)
    assert rep["inline"]["found"] == 13 and rep["inline"]["exported"] == 9
    assert all(x.startswith("warning:") for x in check_style_file(str(tps)))
    assert all(x.startswith("warning:") for x in check_style_file(str(js)))
    want = read_palettes(RAMPS, include_inline=True)
    assert read_palettes(str(tps)) == want and read_palettes(str(js)) == want
    style = json.loads(js.read_text(encoding="utf-8"))
    assert style["version"] == 1 and set(style) == {"format", "version", "name", "description", "created", "py_tbparse_version", "sources", "palettes"} \
        and all(set(p) == {"name", "type", "colors", "attrs"} for p in style["palettes"])


def test_select_by_generated_name(tmp_path):
    out = tmp_path / "one.tps"
    export_palettes(RAMPS, out, select=["ramps Zzz ramp"], include_inline=True)
    assert [p["name"] for p in read_palettes(str(out))] == ["ramps Zzz ramp"]
    with pytest.raises(StyleError):
        export_palettes(RAMPS, tmp_path / "x.tps", select=["no such ramp"], include_inline=True)
    assert code_of(["style", "export", RAMPS, "--include-inline", "--palette", "no such ramp", "-o", tmp_path / "y.tps"]) == 4


def test_include_inline_on_tps_and_json_sources(tmp_path):
    tps = str(STYLE / "Preferences.tps")
    assert read_palettes(tps, include_inline=True) == read_palettes(tps)
    assert inline_ramps(tps) == []
    out = tmp_path / "m.style.json"
    export_palettes([tps, RAMPS], out, include_inline=True, on_clash="skip")
    assert code_of(["style", "show", tps, "--include-inline"]) == 0


def test_style_file_versions_unchanged(tmp_path):
    """`style extract` ignores inline ramps (Q7): the palettes in its style file are the named ones."""
    out = tmp_path / "x.style.json"
    assert code_of(["style", "extract", RAMPS, "-o", out]) == 0
    assert [p["name"] for p in json.loads(out.read_text(encoding="utf-8"))["palettes"]] == NAMED
    assert code_of(["style", "extract", RAMPS, "-o", tmp_path / "y.style.json", "--include-inline"]) == 2
    assert code_of(["style", "apply", str(STYLE / "format.style.json"), RAMPS, "--include-inline"]) == 2


def _self_import(src, out, **kw):
    rep = {}
    import_palettes(src, read_palettes_records(src), out, report=rep, **kw)
    return rep


def read_palettes_records(src):
    return [r for r in palette_records(src, include_inline=True) if not r.get("_skip")]


def test_import_into_same_workbook(tmp_path):
    out = tmp_path / "self" / "ramps.twb"
    out.parent.mkdir()
    rep = _self_import(RAMPS, out)
    assert rep["counts"]["added"] == 9 and rep["counts"]["skipped_identical"] == 3 and rep["counts"]["invalid"] == 2
    assert _worksheets(out) == _worksheets(RAMPS)
    before, after = etree.parse(RAMPS), etree.parse(str(out))
    assert new_schema_errors(etree.tostring(before), etree.tostring(after)) == []
    assert [e.get("name") for e in after.xpath("/workbook/preferences/color-palette")] == NAMED + WRITTEN
    TwbParser(str(out))
    # the datasource-level ramp and every sheet ramp are still where they were
    assert len(after.xpath("/workbook//encoding/color-palette")) == len(before.xpath("/workbook//encoding/color-palette"))


def test_import_idempotent(tmp_path):
    """Names carry the workbook's file name, so a second import is all `skip-identical` for the same file name."""
    out = tmp_path / "self" / "ramps.twb"
    out.parent.mkdir()
    _self_import(RAMPS, out)
    plan = plan_palette_import(str(out), read_palettes_records(str(out)), on_clash="fail")
    assert set(plan["action"]) == {"skip-identical", "invalid"} and (plan["action"] == "invalid").sum() == 2
    assert code_of(["style", "import", out, out, "--include-inline"]) == 0
    (tmp_path / "second").mkdir()
    assert code_of(["style", "import", out, out, "--include-inline", "--write", "-o", tmp_path / "second" / "ramps.twb"]) == 7


def test_clash_policies_for_ramps(tmp_path):
    target = tmp_path / "target.tps"
    from py_tbparse import make_style, tps_bytes
    target.write_bytes(tps_bytes([{"name": "ramps Zzz ramp", "type": "ordered-sequential", "colors": ["#000000", "#FFFFFF"], "attrs": {}}]))
    lib = read_palettes_records(RAMPS)
    plan = plan_palette_import(str(target), lib, on_clash="fail")
    assert (plan["action"] == "fail").sum() == 1
    assert code_of(["style", "import", RAMPS, target, "--include-inline"]) == 1
    out = tmp_path / "o.tps"
    assert code_of(["style", "import", RAMPS, target, "--include-inline", "--write", "-o", out]) == 5
    assert not out.exists()
    for policy, action in (("skip", "skip"), ("rename", "rename"), ("replace", "replace")):
        rows = plan_palette_import(str(target), lib, on_clash=policy)
        assert (rows["action"] == action).sum() == 1
    done = tmp_path / "rep.tps"
    import_palettes(str(target), lib, done, on_clash="replace")
    assert read_palettes(str(done))[0]["name"] == "ramps Zzz ramp" and read_palettes(str(done))[0]["colors"][-1] == "#08519CFF"


def test_cli_exit_codes_and_dry_run(tmp_path, capsys):
    assert code_of(["style", "show", RAMPS, "--include-inline"]) == 0
    capsys.readouterr()
    code_of(["style", "show", RAMPS, "--include-inline", "--format", "json"])
    rows = json.loads(capsys.readouterr().out)
    assert {"origin", "sheet", "field"} <= set(rows[0]) and {r["origin"] for r in rows} == {"workbook", "inline"}
    code_of(["style", "show", RAMPS, "--format", "json"])
    assert "origin" not in json.loads(capsys.readouterr().out)[0]
    out = tmp_path / "s.tps"
    assert code_of(["style", "export", RAMPS, "--include-inline", "-o", out]) == 7        # invalid ramps, the rest written
    err = capsys.readouterr().err
    assert "9 colour ramp(s) written as named palettes" in err and "2 ramps had some" in err
    assert code_of(["style", "export", RAMPS, "--include-inline", "-o", out]) == 5        # exists
    assert code_of(["style", "export", RAMPS, "--include-inline", "-o", tmp_path / "e.txt"]) == 2
    assert code_of(["style", "export", str(tmp_path / "none.twb"), "--include-inline", "-o", tmp_path / "n.tps"]) == 4
    # dry run writes nothing
    before = sorted(p.name for p in tmp_path.iterdir())
    assert code_of(["style", "import", RAMPS, RAMPS, "--include-inline"]) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    # nothing usable to export (a workbook without palettes): pinned as found (spec risk 7: the spec saw 1 with `python -m`; the installed code returns 4, the scheme's code for unusable input)
    plain = str(Path(__file__).parent / "fixtures" / "test_for_wenjie.twb")
    assert code_of(["style", "export", plain, "-o", tmp_path / "p1.tps"]) == code_of(["style", "export", plain, "--include-inline", "-o", tmp_path / "p2.tps"]) == 4
