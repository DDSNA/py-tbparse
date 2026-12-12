"""Title run formatting (WP7 slice 4, docs/specs/wp7-4-style-followups.md section 3): the opt-in `titles` scope copies
`fontname`, `fontsize`, `fontcolor`, `bold`, `italic` and `underline` of `<run>` elements, never `fontalignment` and
never any text. `new_schema_errors` proves structure only; nothing here was opened in Tableau."""

import json
import re
import sys
from pathlib import Path

import pytest
from lxml import etree

sys.path.insert(0, str(Path(__file__).parent))

from schema_check import new_schema_errors   # noqa: E402

from py_tbparse import StyleError, apply_style, build_styled, cli, extract_style, plan_style, save_style   # noqa: E402
from py_tbparse import style as style_mod   # noqa: E402

STYLE = Path(__file__).parent / "fixtures" / "style"
SRC = str(STYLE / "format-titles-source.twb")
TARGET = str(STYLE / "format-titles-target.twb")
BARE = str(STYLE / "format-bare.twb")
V2 = STYLE / "format.style.json"
XSD = Path(__file__).parent / "schemas" / "twb_2026.2.0.xsd"
SECRET = ("Customer Name", "Quarterly review", "{{customer}}")      # text in SRC that must never reach a style


def _runs(path_or_bytes):
    doc = etree.parse(path_or_bytes) if isinstance(path_or_bytes, (str, Path)) else etree.fromstring(path_or_bytes).getroottree()
    return doc.xpath("//layout-options/title/formatted-text/run | //zone[@type-v2='title']/formatted-text/run")


def _texts(path_or_bytes):
    return ["".join(r.itertext()) for r in _runs(path_or_bytes)]


def test_run_attributes_are_in_the_xsd():
    text = XSD.read_text(encoding="utf-8")
    block = text[text.index('name="FormattedText-G"'):]
    block = block[:block.index("</xs:group>")]
    names = set(re.findall(r'<xs:attribute name="([^"]+)"', block))
    assert set(style_mod.TITLE_RUN_ATTRS) <= names, set(style_mod.TITLE_RUN_ATTRS) - names
    assert "fontalignment" in names and "fontalignment" not in style_mod.TITLE_RUN_ATTRS


def test_extract_titles_reads_formatting_never_text():
    rep: dict = {}
    style = extract_style(SRC, scopes=("titles",), palettes=False, report=rep)
    assert style["version"] == 3
    assert style["title_runs"] == {
        "sheet": {"fontname": "Tableau Bold", "fontsize": "16", "fontcolor": "#1A3A5C", "bold": "true"},
        "dashboard": {"fontname": "Tableau Medium", "fontsize": "20", "fontcolor": "#222222"}}
    assert rep["counts"]["title_runs"] == 7
    plan = plan_style(TARGET, style, scopes=("titles",))
    for what in (json.dumps(style, ensure_ascii=False), repr(rep), plan.to_string(), repr(plan.attrs)):
        for secret in SECRET + ("Selection", "Set Result", "fontalignment"):
            assert secret not in what, secret
    # the format table (what `style show` prints) carries attributes only
    table = style_mod.format_table(SRC, scopes=("titles",))
    assert set(table["section"]) == {"title_runs"} and len(table) == 7
    assert not any(s in table.to_string() for s in SECRET)


def test_extract_titles_mixed_values_are_listed(tmp_path):
    doc = etree.parse(SRC)
    runs = doc.xpath("//worksheet/layout-options/title/formatted-text/run")
    runs[0].set("fontsize", "12")
    path = tmp_path / "m.twb"
    doc.write(str(path), xml_declaration=True, encoding="utf-8")
    rep: dict = {}
    style = extract_style(str(path), scopes=("titles",), palettes=False, report=rep)
    assert style["title_runs"]["sheet"]["fontsize"] == "12"            # a tie goes to the first in document order
    assert rep["mixed"] == ["titles sheet/fontsize: 12, 16"]


def test_extract_titles_leaves_out_values_that_are_not_formatting(tmp_path):
    doc = etree.parse(SRC)
    run = doc.xpath("//worksheet/layout-options/title/formatted-text/run")[0]
    run.set("fontname", "<[ds].[Field]>")
    run.set("fontcolor", "red")
    path = tmp_path / "bad.twb"
    doc.write(str(path), xml_declaration=True, encoding="utf-8")
    rep: dict = {}
    style = extract_style(str(path), scopes=("titles",), palettes=False, report=rep)
    assert style["title_runs"]["sheet"]["fontname"] == "Tableau Bold"     # the other sheet's value stays
    assert "sheet title run/fontname" in rep["unsupported"] and "sheet title run/fontcolor" in rep["unsupported"]
    assert "<[" not in json.dumps(style)


def test_default_scopes_never_read_title_runs():
    assert "title_runs" not in extract_style(SRC, palettes=False)
    style = extract_style(SRC, scopes=("workbook", "dashboards", "sheets"), palettes=False)
    assert "title_runs" not in style and style["version"] in (1, 2)


def test_title_runs_validator(tmp_path):
    ok = {"sheet": {"fontname": "Tableau Book", "fontsize": "9"}}
    style_mod.make_style([], title_runs=ok)                            # accepted
    for bad, why in (({"sheet": {"fontalignment": "1"}}, "not one of"),
                     ({"sheet": {"fontname": "<[ds].[f]>"}}, "field reference"),
                     ({"sheet": {"fontname": "[ds]"}}, "field reference"),
                     ({"sheet": {"fontname": "{{customer}}"}}, "field reference"),
                     ({"sheet": {"fontname": "a\x07b"}}, "control character"),
                     ({"sheet": {"fontname": "_.fcp.X.true...fontname"}}, "feature-flag"),
                     ({"sheet": {"fontcolor": "blue"}}, "fontcolor"),
                     ({"sheet": {"fontsize": "big"}}, "fontsize"),
                     ({"sheet": {"bold": "yes"}}, "true or false"),
                     ({"sheet": {}}, "expected an object"),
                     ({"worksheet": {"bold": "true"}}, "not one of"),
                     ({"sheet": {"text": "Revenue"}}, "not one of"),
                     ({"sheet": {"fontname": ""}}, "non-empty"),
                     (["sheet"], "keyed")):
        with pytest.raises(StyleError, match=why):
            style_mod.make_style([], title_runs=bad)
    # a hand-made v3 file goes through the same checks when it is read
    doc = style_mod.make_style([], title_runs=ok)
    doc["title_runs"]["sheet"]["fontname"] = "{{x}}"
    path = tmp_path / "x.style.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(StyleError, match="field reference"):
        style_mod.load_style(path)


def test_style_v3_only_when_title_runs(tmp_path):
    with_titles = extract_style(SRC, scopes=("titles",), palettes=False)
    assert with_titles["version"] == 3 and set(with_titles) >= {"fonts", "title_runs"}
    # nothing found: not version 3, and nothing new in the file
    none_found = extract_style(BARE, scopes=("titles",), palettes=False)
    assert none_found["version"] == 1 and "title_runs" not in none_found
    formatted = extract_style(SRC, scopes=("workbook", "dashboards", "sheets"), palettes=False)
    assert formatted["version"] == 2 and "title_runs" not in formatted
    both = extract_style(SRC, scopes=("workbook", "dashboards", "titles"), palettes=False)
    assert both["version"] == 3
    # a version 2 file with the section is refused; a v1/v2 file without it still loads
    v2 = json.loads(V2.read_text(encoding="utf-8"))
    v2["title_runs"] = {"sheet": {"bold": "true"}}
    with pytest.raises(StyleError, match="title_runs need style version 3"):
        style_mod._check_style(v2)
    out = tmp_path / "t.style.json"
    save_style(with_titles, out)
    assert style_mod.load_style(out)["version"] == 3
    assert style_mod.load_style(V2)["version"] == 2


def test_old_reader_message(monkeypatch, tmp_path):
    out = tmp_path / "t.style.json"
    save_style(extract_style(SRC, scopes=("titles",), palettes=False), out)
    monkeypatch.setattr(style_mod, "STYLE_VERSION", 2)                 # what 0.6.1 reads
    with pytest.raises(StyleError, match=r"style file version 3 is newer than this py-tbparse reads \(version 2\)"):
        style_mod.load_style(out)
    assert cli.main(["style", "check", str(out)]) == 1               # the check lists it as a problem
    assert cli.main(["style", "apply", str(out), TARGET, "--scope", "titles"]) == 4     # applying with it is an error


def test_titles_scope_opt_in():
    style = extract_style(SRC, scopes=("titles",), palettes=False)
    default = build_styled(TARGET, style)
    assert [etree.tostring(r) for r in _runs(default)] == [etree.tostring(r) for r in _runs(TARGET)]
    for scopes in (("workbook", "dashboards"), ("workbook", "dashboards", "sheets")):
        out = build_styled(TARGET, style, scopes=scopes)
        assert [etree.tostring(r) for r in _runs(out)] == [etree.tostring(r) for r in _runs(TARGET)]
    assert plan_style(TARGET, style).empty


def test_titles_add_skip_force(tmp_path):
    style = extract_style(SRC, scopes=("titles",), palettes=False)
    plan = plan_style(TARGET, style, scopes=("titles",))
    # a bare run: everything is added
    sheet1 = plan[plan.target == "Sheet 1"]
    assert set(sheet1.action) == {"add"} and len(sheet1) == 4
    # Sheet 2's run says fontname 'Tableau Book' and fontsize '9' (Tableau's own defaults): explicit, kept
    sheet2 = plan[plan.target == "Sheet 2"].set_index("attr")
    assert sheet2.loc["fontname", "action"] == "skip" and sheet2.loc["fontname", "current"] == "Tableau Book"
    assert sheet2.loc["fontsize", "action"] == "skip" and sheet2.loc["fontsize", "current"] == "9"
    assert sheet2.loc["fontcolor", "action"] == "add" and sheet2.loc["bold", "action"] == "add"
    # the written file keeps the kept values and adds the others
    out = build_styled(TARGET, style, scopes=("titles",))
    run2 = etree.fromstring(out).xpath("//worksheet[@name='Sheet 2']/layout-options/title/formatted-text/run")[0]
    assert dict(run2.attrib) == {"fontname": "Tableau Book", "fontsize": "9", "fontcolor": "#1A3A5C", "bold": "true"}
    # same value is `same`; force replaces in place
    again = plan_style(_write(tmp_path, "o.twb", out), style, scopes=("titles",))
    assert set(again[again.target == "Sheet 1"].action) == {"same"}
    forced = etree.fromstring(build_styled(TARGET, style, scopes=("titles",), force=True))
    run2 = forced.xpath("//worksheet[@name='Sheet 2']/layout-options/title/formatted-text/run")[0]
    assert run2.get("fontname") == "Tableau Bold" and run2.get("fontsize") == "16"
    assert list(run2.attrib)[:2] == ["fontname", "fontsize"]          # replaced in place, position kept
    with pytest.raises(StyleError, match="contradict"):
        plan_style(TARGET, style, scopes=("titles",), force=True, on_clash="fail")
    fail = plan_style(TARGET, style, scopes=("titles",), on_clash="fail")
    assert "fail" in set(fail.action) and "skip" not in set(fail.action)


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def test_titles_text_unchanged(tmp_path):
    style = extract_style(SRC, scopes=("titles",), palettes=False)
    for force in (False, True):
        out = build_styled(TARGET, style, scopes=("titles",), force=force)
        assert _texts(out) == _texts(TARGET)
    out = _write(tmp_path, "s.twb", build_styled(SRC, style, scopes=("workbook", "dashboards", "sheets", "titles"), force=True))
    assert _texts(out) == _texts(SRC)                                  # also a title with field-looking text
    # only attributes of existing runs changed: remove them and the documents are equal
    a, b = etree.parse(TARGET), etree.fromstring(build_styled(TARGET, style, scopes=("titles",), force=True)).getroottree()
    for run in a.xpath("//run") + b.xpath("//run"):
        for attr in style_mod.TITLE_RUN_ATTRS:
            run.attrib.pop(attr, None)
    assert etree.tostring(a, method="c14n") == etree.tostring(b, method="c14n")


def test_titles_no_target_never_creates_title(tmp_path):
    style = extract_style(SRC, scopes=("titles",), palettes=False)
    doc = etree.parse(BARE)
    for lo in doc.xpath("//worksheet/layout-options"):
        lo.getparent().remove(lo)                                       # sheets without any title
    bare = _write(tmp_path, "nt.twb", etree.tostring(doc))
    plan = plan_style(bare, style, scopes=("titles",))
    assert set(plan.action) == {"no-target"} and len(plan) >= 4
    assert any("a title is never created" in r for r in plan.reason) and any("the title zone has no run" in r for r in plan.reason)
    out = build_styled(bare, style, scopes=("titles",))
    before = etree.parse(bare)
    after = etree.fromstring(out).getroottree()
    assert len(after.xpath("//layout-options/title")) == len(before.xpath("//layout-options/title"))
    assert after.xpath("//zone[@type-v2='title']/formatted-text") == []
    assert etree.tostring(after, method="c14n") == etree.tostring(before, method="c14n")
    # a dashboard with no title zone at all is the same
    doc = etree.parse(TARGET)
    for zone in doc.xpath("//zone[@type-v2='title']"):
        zone.getparent().remove(zone)
    no_zone = plan_style(_write(tmp_path, "z.twb", etree.tostring(doc)), style, scopes=("titles",))
    assert "no title zone in this dashboard" in " ".join(no_zone.reason)
    # a title-less style (dashboard side only) does not produce sheet rows
    only_dash = style_mod.make_style([], title_runs={"dashboard": {"bold": "true"}})
    assert set(plan_style(TARGET, only_dash, scopes=("titles",)).target) == {"setTest"}


def test_titles_multi_run_rows():
    style = style_mod.make_style([], title_runs={"dashboard": {"bold": "true", "fontsize": "18"}})
    plan = plan_style(TARGET, style, scopes=("titles",))
    rows = {(r.where, r.attr): (r.action, r.current) for r in plan.itertuples()}
    assert rows == {("dashboard title zone 6 run 1", "bold"): ("add", ""),
                    ("dashboard title zone 6 run 1", "fontsize"): ("add", ""),
                    ("dashboard title zone 6 run 2", "bold"): ("same", "true"),
                    ("dashboard title zone 6 run 2", "fontsize"): ("add", "")}
    out = etree.fromstring(build_styled(TARGET, style, scopes=("titles",)))
    runs = out.xpath("//zone[@type-v2='title']/formatted-text/run")
    assert [dict(r.attrib) for r in runs] == [{"bold": "true", "fontsize": "18"}, {"bold": "true", "fontsize": "18"}]
    assert ["".join(r.itertext()) for r in runs] == ["Dashboard ", "title"]


def test_titles_flagged_block_is_explicit(tmp_path):
    doc = etree.parse(TARGET)
    title = doc.xpath("//worksheet[@name='Sheet 1']/layout-options/title")[0]
    ft = title.find("formatted-text")
    title.remove(ft)
    flagged = etree.SubElement(title, "_.fcp.TitleFlag.false...formatted-text")
    etree.SubElement(flagged, "run").text = "x"
    path = _write(tmp_path, "f.twb", etree.tostring(doc))
    style = style_mod.make_style([], title_runs={"sheet": {"bold": "true"}})
    row = plan_style(path, style, scopes=("titles",), sheets=["Sheet 1"]).iloc[0]
    assert row.action == "skip" and "feature-flagged" in row.reason
    assert plan_style(path, style, scopes=("titles",), sheets=["Sheet 1"], on_clash="fail").iloc[0].action == "fail"


def test_titles_output_is_schema_valid_against_input(tmp_path):
    style = extract_style(SRC, scopes=("titles",), palettes=False)
    for force in (False, True):
        out = apply_style(TARGET, style, tmp_path / f"o{force}.twb", scopes=("titles",), force=force)
        assert new_schema_errors(TARGET, out) == []


def test_titles_cli(tmp_path, capsys):
    style_path = tmp_path / "titles.style.json"
    assert cli.main(["style", "extract", SRC, "-o", str(style_path), "--scope", "titles", "--no-palettes"]) == 0
    err = capsys.readouterr().err
    assert "7 title run attribute(s) (names and values only, never the text)" in err
    assert json.loads(style_path.read_text(encoding="utf-8"))["version"] == 3
    # default scopes: nothing written for titles, plan empty
    assert cli.main(["style", "apply", str(style_path), TARGET]) == 0
    capsys.readouterr()
    out = tmp_path / "o.twb"
    assert cli.main(["style", "apply", str(style_path), TARGET, "--scope", "titles", "--write", "-o", str(out)]) == 0
    assert _texts(out) == _texts(TARGET)
    # a style for a workbook with no title runs: written, but rows had no target: exit 7
    out2 = tmp_path / "o2.twb"
    assert cli.main(["style", "apply", str(style_path), BARE, "--scope", "titles", "--write", "-o", str(out2)]) == 7
    # a style that cannot be read: exit 4
    assert cli.main(["style", "apply", str(tmp_path / "missing.style.json"), TARGET, "--scope", "titles"]) == 4
    # --on-clash fail finds a kept attribute: dry run 1, write 5
    assert cli.main(["style", "apply", str(style_path), TARGET, "--scope", "titles", "--on-clash", "fail"]) == 1
    assert cli.main(["style", "apply", str(style_path), TARGET, "--scope", "titles", "--on-clash", "fail", "--write",
                     "-o", str(tmp_path / "o3.twb")]) == 5
    # style show lists them
    assert cli.main(["style", "show", SRC, "--what", "formats", "--scope", "titles", "--format", "csv"]) == 0
    shown = capsys.readouterr().out
    assert "title_runs" in shown and "Customer" not in shown
