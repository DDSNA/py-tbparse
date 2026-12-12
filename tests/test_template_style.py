"""A template that carries a style: `make_template(style=)` and `apply_template(style=)` (WP7 slice 3, spec B8)."""

import csv
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from py_tbparse import (
    StyleError,
    TwbParser,
    apply_template,
    load_template,
    make_template,
    plan_style,
    validate_workbook,
)
from py_tbparse import templates
from py_tbparse.style import StyleClashError, StyleUsageError
from py_tbparse.templates import MANIFEST_NAME, read_answers

sys.path.insert(0, str(Path(__file__).parent))
from schema_check import new_schema_errors  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
STYLE = FIX / "style" / "format.style.json"
PUBLIC = FIX / "public"


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(templates, "_now", lambda: "2026-12-12T00:00:00+00:00")


def _copy(name, tmp_path, folder="style"):
    dst = tmp_path / name
    shutil.copy(FIX / folder / name, dst)
    return str(dst)


def _csv(template, folder, name="data.csv"):
    entry = next(e for e in template.manifest["datasources"] if e["fields"])
    path = Path(folder) / name
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
    return str(path), entry["name"]


def _twb(path):
    with zipfile.ZipFile(path) as z:
        return z.read(next(n for n in z.namelist() if n.endswith(".twb")))


def _plan_counts(parser):
    plan = plan_style(parser, str(STYLE))
    return plan["action"].value_counts().to_dict()


def _mk(tmp_path, name, **kw):
    book = _copy(name, tmp_path)
    return make_template(book, output_path=str(tmp_path / (name + ".template.twbx")), template_id="t-1", **kw)


def _apply(template, tmp_path, out="out.twbx", **kw):
    t = load_template(template) if isinstance(template, str) else template
    data, ds = _csv(t, tmp_path)
    return apply_template(t, data, datasource=ds, allow_missing=True, output_path=str(tmp_path / out), **kw)


# 1. style=None changes nothing ------------------------------------------------------------------------

def test_no_style_is_the_old_output(tmp_path):
    a = _mk(tmp_path, "format-bare.twb", overwrite=True)
    b = make_template(_copy("format-bare.twb", tmp_path), output_path=str(tmp_path / "b.twbx"), template_id="t-1",
                      style=None)
    with zipfile.ZipFile(a) as za, zipfile.ZipFile(b) as zb:
        assert za.namelist() == zb.namelist()
        assert json.loads(za.read(MANIFEST_NAME)).keys() == json.loads(zb.read(MANIFEST_NAME)).keys()
        assert "style" not in json.loads(zb.read(MANIFEST_NAME))
        assert [za.read(n) for n in za.namelist()] == [zb.read(n) for n in zb.namelist()]
    o1 = _apply(a, tmp_path, "o1.twbx")
    o2 = _apply(a, tmp_path, "o2.twbx", style=None)
    assert _twb(o1) == _twb(o2)
    assert "style" not in read_answers(o2)
    report = {}
    _apply(a, tmp_path, "o3.twbx", report=report)
    assert "style" not in report


# 2. apply with a style on a bare template ------------------------------------------------------------------

def test_apply_style_on_a_bare_template(tmp_path):
    tpl = _mk(tmp_path, "format-bare.twb")
    plain = _apply(tpl, tmp_path, "plain.twbx")
    expected = _plan_counts(TwbParser(plain))
    report = {}
    out = _apply(tpl, tmp_path, "styled.twbx", style=str(STYLE), report=report)
    s = report["style"]
    assert expected.get("add") == len(s["added"]) > 0 and not s["skipped"] and not s["failed"]
    assert s["name"] and len(s["sha256"]) == 64
    # the output has the formats: a second plan is all `same`
    again = _plan_counts(TwbParser(out))
    assert set(again) == {"same"} and again["same"] == expected["add"]
    answers = read_answers(out)
    assert answers["style"]["name"] == s["name"] and answers["style"]["sha256"] == s["sha256"]
    assert answers["style"]["scopes"] == ["workbook", "dashboards"] and answers["style"]["force"] is False
    assert answers["style"]["on_clash"] == "skip" and answers["style"]["applied"] == expected["add"]
    assert answers["version"] == 3          # a stored style is format version 3 (slice 4); without one it stays 2
    assert not new_schema_errors(plain, out)
    assert len(validate_workbook(out)) <= len(validate_workbook(plain))


# 3. a template that already has formats ------------------------------------------------------------------

def test_apply_style_keeps_forces_or_fails(tmp_path):
    tpl = _mk(tmp_path, "format-target.twb")
    before = _plan_counts(TwbParser(_apply(tpl, tmp_path, "plain.twbx")))
    assert before.get("skip", 0) > 0
    keep = {}
    kept = _apply(tpl, tmp_path, "keep.twbx", style=str(STYLE), report=keep)
    assert len(keep["style"]["skipped"]) == before["skip"] and not keep["style"]["forced"]
    assert _plan_counts(TwbParser(kept)).get("skip") == before["skip"]      # values unchanged
    force = {}
    forced = _apply(tpl, tmp_path, "force.twbx", style=str(STYLE), style_force=True, report=force)
    assert len(force["style"]["forced"]) == before["skip"]
    assert set(_plan_counts(TwbParser(forced))) == {"same"}
    t = load_template(tpl)
    data, ds = _csv(t, tmp_path)
    with pytest.raises(StyleClashError):
        apply_template(t, data, datasource=ds, allow_missing=True, output_path=str(tmp_path / "fail.twbx"),
                       style=str(STYLE), style_on_clash="fail")
    assert not (tmp_path / "fail.twbx").exists()


# 4. usage errors ------------------------------------------------------------------------------------------

def test_style_usage_errors(tmp_path):
    tpl = _mk(tmp_path, "format-bare.twb")
    t = load_template(tpl)
    data, ds = _csv(t, tmp_path)
    kw = dict(datasource=ds, allow_missing=True)
    with pytest.raises(StyleUsageError):
        apply_template(t, data, output_path=str(tmp_path / "a.twbx"), style=str(STYLE), style_force=True,
                       style_on_clash="fail", **kw)
    with pytest.raises(StyleUsageError):
        make_template(_copy("format-bare.twb", tmp_path), output_path=str(tmp_path / "m.twbx"), style=str(STYLE),
                      style_force=True, style_on_clash="fail")
    with pytest.raises(StyleError):
        apply_template(t, data, output_path=str(tmp_path / "b.twbx"), style=str(FIX / "style" / "Preferences.tps"), **kw)
    with pytest.raises(StyleError, match="unknown scope"):
        apply_template(t, data, output_path=str(tmp_path / "c.twbx"), style=str(STYLE), style_scopes=("nope",), **kw)
    with pytest.raises(StyleError):
        make_template(_copy("format-bare.twb", tmp_path), output_path=str(tmp_path / "d.twbx"), style=str(STYLE),
                      style_scopes=("nope",))
    assert not list(tmp_path.glob("[abcdm].twbx"))


# 5. make_template(style=) ------------------------------------------------------------------------------

def test_make_template_with_style(tmp_path):
    plain = _mk(tmp_path, "format-bare.twb")
    assert "style" not in load_template(plain).manifest
    styled = make_template(_copy("format-bare.twb", tmp_path), output_path=str(tmp_path / "s.twbx"), template_id="t-1",
                           style=str(STYLE))
    t = load_template(styled)
    entry = t.manifest["style"]
    assert set(entry) == {"name", "sha256", "scopes", "force", "applied", "skipped", "palettes", "values"}
    assert entry["applied"] == _plan_counts(TwbParser(plain))["add"]
    assert entry["applied"] > 0 and entry["skipped"] == 0 and t.manifest["version"] == 3
    assert set(_plan_counts(t.parser)) == {"same"}
    # a revision made without a style does not inherit the entry; one made with a style has its own
    rev = make_template(styled, output_path=str(tmp_path / "rev.twbx"), revision_of=styled)
    assert "style" not in load_template(rev).manifest and load_template(rev).revision == 2
    rev2 = make_template(styled, output_path=str(tmp_path / "rev2.twbx"), revision_of=styled, style=str(STYLE))
    assert load_template(rev2).manifest["style"]["applied"] == 0       # nothing left to add
    # a template with formats already: kept by default, replaced with force
    target = make_template(_copy("format-target.twb", tmp_path), output_path=str(tmp_path / "t.twbx"), style=str(STYLE))
    assert load_template(target).manifest["style"]["skipped"] > 0
    tf = make_template(_copy("format-target.twb", tmp_path), output_path=str(tmp_path / "tf.twbx"), style=str(STYLE),
                       style_force=True)
    m = load_template(tf).manifest["style"]
    assert m["force"] is True and m["skipped"] == 0 and m["applied"] > 0
    # the template still holds no formatting in its manifest and no credentials
    assert "format-bare" not in json.dumps(entry)


# 6. a styled template survives apply ---------------------------------------------------------------------

def test_styled_template_keeps_its_formats_when_applied(tmp_path):
    styled = make_template(_copy("format-bare.twb", tmp_path), output_path=str(tmp_path / "s.twbx"), style=str(STYLE))
    out = _apply(styled, tmp_path)
    assert set(_plan_counts(TwbParser(out))) == {"same"}
    # applying the same style again to such a template plans nothing new
    report = {}
    _apply(styled, tmp_path, "again.twbx", style=str(STYLE), report=report)
    assert not report["style"]["added"] and not report["style"]["skipped"] and report["style"]["same"]


# 7. tokens and parameters --------------------------------------------------------------------------------

def test_tokens_and_parameters_still_work(tmp_path):
    book = tmp_path / "tok.twb"
    root = etree.parse(str(PUBLIC / "filtering.twb")).getroot()
    root.xpath("//worksheet/layout-options/title//run")[0].text = "Sales for {{customer}}"
    book.write_bytes(etree.tostring(root, xml_declaration=True, encoding="utf-8"))
    tpl = make_template(str(book), output_path=str(tmp_path / "tok.template.twbx"), style=str(STYLE),
                        tokens={"customer": "Default"})
    out = _apply(tpl, tmp_path, tokens={"customer": "ACME"}, style=str(STYLE))
    text = _twb(out).decode("utf-8")
    assert "Sales for ACME" in text and "{{customer}}" not in text
    assert read_answers(out)["tokens"] == {"customer": "ACME"}
    # a parameter is set and the style does not touch it
    cache = tmp_path / "Cache.twbx"
    shutil.copy(PUBLIC / "Cache.twbx", cache)
    t2 = load_template(make_template(str(cache), output_path=str(tmp_path / "c.template.twbx")))
    data, ds = _csv(t2, tmp_path, "c.csv")
    out2 = apply_template(t2, data, datasource=ds, allow_missing=True, params={"New Quota": "750000"},
                          output_path=str(tmp_path / "c.twbx"), style=str(STYLE))
    [quota] = TwbParser(out2).xml_doc.xpath("//datasource[@name='Parameters']/column[@caption='New Quota']")
    assert quota.get("value") == "750000" and quota.find("calculation").get("formula") == "750000"


# 8. idempotence ------------------------------------------------------------------------------------------

def test_applying_twice_plans_only_same_or_skip(tmp_path):
    tpl = _mk(tmp_path, "format-bare.twb")
    first = _apply(tpl, tmp_path, "one.twbx", style=str(STYLE))
    parser = TwbParser(first)
    second = make_template(parser, output_path=str(tmp_path / "two.twbx"), style=str(STYLE))
    assert set(_plan_counts(load_template(second).parser)) <= {"same", "skip"}
    assert load_template(second).manifest["style"]["applied"] == 0


# palettes and dry-run internals ---------------------------------------------------------------------------

def test_dry_run_plans_without_writing(tmp_path):
    tpl = _mk(tmp_path, "format-target.twb")
    t = load_template(tpl)
    data, ds = _csv(t, tmp_path)
    report = {}
    out = apply_template(t, data, datasource=ds, allow_missing=True, output_path=str(tmp_path / "x.twbx"),
                         style=str(STYLE), style_on_clash="fail", report=report, _dry_run=True)
    assert out == "" and not (tmp_path / "x.twbx").exists()
    plan = report["style_plan"]
    assert (plan["action"] == "fail").sum() > 0


def test_markdown_page_has_a_style_line(tmp_path):
    from py_tbparse.docgen import template_markdown
    styled = load_template(make_template(_copy("format-bare.twb", tmp_path), output_path=str(tmp_path / "s.twbx"),
                                         style=str(STYLE)))
    plain = load_template(_mk(tmp_path, "format-target.twb"))
    page = template_markdown(styled)
    assert "| Style |" in page and styled.manifest["style"]["sha256"][:12] in page
    assert "| Style |" not in template_markdown(plain)


# 9. apply_template_folder -------------------------------------------------------------------------------

def _folder(tmp_path, template, n=2):
    t = load_template(template)
    d = tmp_path / "data"
    d.mkdir()
    for i in range(n):
        _csv(t, d, f"d{i}.csv")
    return d


def test_apply_folder_with_style(tmp_path):
    import pandas as pd
    from py_tbparse import apply_template_folder
    tpl = _mk(tmp_path, "format-bare.twb")
    d = _folder(tmp_path, tpl)
    table = apply_template_folder(tpl, d, output_dir=tmp_path / "o", min_mapped=0.0, style=str(STYLE))
    assert list(table["status"]) == ["ok", "ok"]
    assert {"style_added", "style_kept", "style_forced", "style_unwritten"} <= set(table.columns)
    assert (table["style_added"] > 0).all() and (table["style_kept"] == 0).all()
    for out in table["output"]:
        assert set(_plan_counts(TwbParser(str(tmp_path / "o" / out)))) == {"same"}
    csv_cols = list(pd.read_csv(tmp_path / "o" / "summary.csv").columns)
    assert csv_cols[-4:] == ["style_added", "style_kept", "style_forced", "style_unwritten"]
    # without a style: the old columns only
    plain = apply_template_folder(tpl, d, output_dir=tmp_path / "p", min_mapped=0.0)
    assert not any(c.startswith("style_") for c in plain.columns)
    with pytest.raises(StyleUsageError):
        apply_template_folder(tpl, d, output_dir=tmp_path / "q", style=str(STYLE), style_force=True, style_on_clash="fail")
    assert not (tmp_path / "q").exists()


def test_apply_folder_fail_row_is_an_error_row(tmp_path):
    from py_tbparse import apply_template_folder
    tpl = _mk(tmp_path, "format-target.twb")
    d = _folder(tmp_path, tpl)
    table = apply_template_folder(tpl, d, output_dir=tmp_path / "o", min_mapped=0.0, style=str(STYLE),
                                  style_on_clash="fail")
    assert list(table["status"]) == ["error", "error"] and "already set" in table["error"].iloc[0]
    assert not list((tmp_path / "o").glob("*.twbx"))


# 10. CLI ------------------------------------------------------------------------------------------------

from py_tbparse.cli import main  # noqa: E402


def _cli(argv, capsys):
    code = main([str(a) for a in argv])
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def test_cli_make_with_style(tmp_path, capsys):
    out = tmp_path / "t.twbx"
    code, _, err = _cli(["template", "make", _copy("format-target.twb", tmp_path), "--with-style", STYLE, "-o", out], capsys)
    assert code == 0 and "written into the template's workbook" in err and "--style-force replaces them" in err
    assert "nothing here has been opened in Tableau" in err and "works in Tableau" not in err
    assert load_template(out).manifest["style"]["skipped"] > 0


def test_cli_dry_run_prints_the_plan_and_exits_0_or_1(tmp_path, capsys):
    tpl = _mk(tmp_path, "format-target.twb")
    data, _ = _csv(load_template(tpl), tmp_path)
    code, out, err = _cli(["template", "apply", tpl, "--data", data, "--style", STYLE, "--allow-missing"], capsys)
    assert code == 0 and "Style plan:" in out and "skip" in out and "would be kept" in err and "--style-force" in err
    assert not (tmp_path / "format-target.twb.template_data.twbx").exists()
    code, out, err = _cli(["template", "apply", tpl, "--data", data, "--style", STYLE, "--style-on-clash", "fail",
                           "--allow-missing"], capsys)
    assert code == 1 and "fail" in out


def test_cli_write_codes(tmp_path, capsys):
    tpl = _mk(tmp_path, "format-target.twb")
    data, _ = _csv(load_template(tpl), tmp_path)
    o = tmp_path / "w.twbx"
    code, _, err = _cli(["template", "apply", tpl, "--data", data, "--style", STYLE, "--allow-missing", "--write", o], capsys)
    assert code == 0 and o.exists() and "kept (the template already sets them" in err
    f = tmp_path / "f.twbx"
    code, _, _ = _cli(["template", "apply", tpl, "--data", data, "--style", STYLE, "--style-on-clash", "fail",
                       "--allow-missing", "--write", f], capsys)
    assert code == 5 and not f.exists()
    code, _, _ = _cli(["template", "apply", tpl, "--data", data, "--style", STYLE, "--allow-missing", "--write", o], capsys)
    assert code == 5                                                      # the output exists
    code, _, _ = _cli(["template", "apply", tpl, "--data", data, "--style", tmp_path / "none.style.json",
                       "--allow-missing", "--write", tmp_path / "n.twbx"], capsys)
    assert code == 4


def test_cli_usage_errors_are_2(tmp_path, capsys):
    tpl = _mk(tmp_path, "format-bare.twb")
    data, _ = _csv(load_template(tpl), tmp_path)
    book = _copy("format-bare.twb", tmp_path)
    for argv in (["template", "apply", tpl, "--data", data, "--style-force"],
                 ["template", "apply", tpl, "--data", data, "--style", STYLE, "--style-force", "--style-on-clash", "fail"],
                 ["template", "apply", tpl, "--data", data, "--style", STYLE, "--style-scope", "pages"],
                 ["template", "make", book, "--style-palettes"],
                 ["template", "make", book, "--with-style", STYLE, "--style-force", "--style-on-clash", "fail"],
                 ["template", "apply-folder", tpl, str(tmp_path), "--style-on-clash", "skip"]):
        with pytest.raises(SystemExit) as e:
            main([str(a) for a in argv])
        assert e.value.code == 2, argv
        capsys.readouterr()


def test_cli_unsupported_rows_on_write_exit_7(tmp_path, capsys):
    tree = etree.parse(str(FIX / "style" / "format-bare.twb"))
    for z in tree.xpath("//dashboard//zone[@type-v2='title']"):      # a dashboard without a title zone: no target
        z.getparent().remove(z)
    book = tmp_path / "no-title.twb"
    book.write_bytes(etree.tostring(tree, xml_declaration=True, encoding="utf-8"))
    tpl = make_template(str(book), output_path=str(tmp_path / "nt.twbx"))
    data, _ = _csv(load_template(tpl), tmp_path)
    o = tmp_path / "nt-out.twbx"
    code, _, err = _cli(["template", "apply", tpl, "--data", data, "--style", STYLE, "--allow-missing", "--write", o], capsys)
    assert code == 7 and o.exists() and "not written (unsupported or no target)" in err


def test_cli_apply_folder_exit_7_and_summary(tmp_path, capsys):
    tpl = _mk(tmp_path, "format-target.twb")
    d = _folder(tmp_path, tpl)
    code, _, err = _cli(["template", "apply-folder", tpl, d, "-o", tmp_path / "ok", "--min-mapped", "0", "--style", STYLE],
                        capsys)
    assert code == 0 and "style:" in err and "kept" in err
    code, _, _ = _cli(["template", "apply-folder", tpl, d, "-o", tmp_path / "bad", "--min-mapped", "0", "--style", STYLE,
                       "--style-on-clash", "fail"], capsys)
    assert code == 7
    code, _, _ = _cli(["template", "apply-folder", tpl, d, "-o", tmp_path / "bad2", "--style", tmp_path / "x.style.json"],
                      capsys)
    assert code == 4
