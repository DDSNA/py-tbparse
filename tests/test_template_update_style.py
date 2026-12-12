"""`template update` carries the style (WP7 slice 4, docs/specs/wp7-4-style-followups.md section 5): the style values
are stored with a template (`--with-style`) and with every output (`--style`), format version 3 only then; update applies
a stored style again unless `--no-style`, `--style` replaces it. Nothing here was opened in Tableau."""

import copy
import csv
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from py_tbparse import (
    TemplateError,
    TwbParser,
    apply_template,
    check_template,
    cli,
    load_template,
    make_template,
    plan_style,
    template_update_report,
    update_from_answers,
)
from py_tbparse import templates
from py_tbparse.style import StyleClashError, StyleUsageError, load_style
from py_tbparse.templates import (
    ANSWERS_NAME,
    MANIFEST_NAME,
    load_answers,
    read_answers,
    stored_style_values,
    style_values_sha256,
)

FIX = Path(__file__).parent / "fixtures" / "style"
STYLE = str(FIX / "format.style.json")
TITLES = str(FIX / "format-titles-source.twb")


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(templates, "_now", lambda: "2026-12-12T00:00:00+00:00")


def _style(**sections):
    base = json.loads(Path(STYLE).read_text(encoding="utf-8"))
    base.update(sections)
    return base


# a second style that wants another root margin than format.style.json (8) and another header weight
OTHER = _style(dashboard={"roles": {"root": {"margin": "9"}}}, fonts={}, workbook_rules=[],
               sheet_defaults=[{"element": "header", "formats": [{"attr": "font-weight", "value": "normal"}]}])


def _csv(template, folder, name="data.csv"):
    entry = next(e for e in template.manifest["datasources"] if e["fields"])
    path = Path(folder) / name
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
    return str(path), entry["name"]


class Set:
    """A bare template (revision 1), a second revision, and a data file."""

    def __init__(self, tmp_path, source="format-bare.twb", **rev2):
        self.dir = tmp_path
        self.book = str(tmp_path / source)
        shutil.copy(FIX / source, self.book)
        self.v1 = make_template(self.book, output_path=str(tmp_path / "v1.twbx"), template_id="t-1")
        self.rev2_kw = rev2
        self.t1 = load_template(self.v1)
        self.data, self.ds = _csv(self.t1, tmp_path)

    def apply(self, out="old.twbx", **kw):
        return apply_template(self.t1, self.data, datasource=self.ds, allow_missing=True,
                              output_path=str(self.dir / out), **kw)

    def rev2(self, out="v2.twbx", **kw):
        return make_template(self.book, output_path=str(self.dir / out), revision_of=self.v1,
                             description="second revision", **kw)

    def update(self, template, old, out="new.twbx", **kw):
        report = kw.pop("report", {})
        path = update_from_answers(template, old, output_path=str(self.dir / out), data=self.data,
                                   datasource=self.ds, allow_missing=True, old=self.v1, report=report, **kw)
        return path, report


def _main(argv):
    """cli.main's exit code; a usage error (argparse) exits the process with 2."""
    try:
        return cli.main(argv)
    except SystemExit as e:
        return e.code


def _doc(path):
    with zipfile.ZipFile(path) as z:
        return etree.fromstring(z.read(next(n for n in z.namelist() if n.endswith(".twb")))).getroottree()


def _counts(path, style=STYLE, **kw):
    plan = plan_style(TwbParser(path), style, **kw)
    return plan["action"].value_counts().to_dict()


def _zip_json(path, name):
    with zipfile.ZipFile(path) as z:
        return json.loads(z.read(name))


def _rewrite(path, out, name, edit):
    """A copy of a zip with the JSON member `name` changed by `edit`."""
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == name:
                doc = json.loads(data)
                edit(doc)
                data = json.dumps(doc, indent=2).encode("utf-8")
            dst.writestr(info.filename, data)
    return str(out)


# --- what is stored -------------------------------------------------------------------------------------

def test_stored_values_in_answers_and_manifest(tmp_path):
    s = Set(tmp_path)
    out = s.apply(style=STYLE)
    entry = read_answers(out)["style"]
    resolved = load_style(STYLE)
    values = stored_style_values(resolved, palettes=False)
    assert entry["values"] == values and entry["sha256"] == style_values_sha256(values)
    for section in ("fonts", "workbook_rules", "dashboard", "sheet_defaults"):
        assert values[section] == resolved[section]
    assert values["palettes"] == [] and "created" not in values and "sources" not in values
    # formatting only: no text, no path, no credentials; load_answers runs the credential check
    blob = json.dumps(entry)
    assert str(tmp_path) not in blob and ".twb" not in blob and "Brand" not in blob
    assert "values" in load_answers(out)["style"]
    # the template carries its own definition
    tpl = load_template(s.rev2(style=STYLE))
    assert tpl.manifest["style"]["values"] == values and tpl.manifest["style"]["sha256"] == entry["sha256"]
    # palettes are stored only when they were applied
    with_pal = read_answers(s.apply("pal.twbx", style=STYLE, style_palettes=True))["style"]
    assert [p["name"] for p in with_pal["values"]["palettes"]] == ["Acme Brand"] and with_pal["palettes"] is True
    assert with_pal["sha256"] != entry["sha256"]


def test_stored_style_hash_is_the_same_for_every_run(tmp_path):
    s = Set(tmp_path)
    a = read_answers(s.apply("a.twbx", style=STYLE))["style"]
    b = read_answers(s.apply("b.twbx", style=load_style(STYLE)))["style"]
    c = read_answers(s.apply("c.twbx", style=str(FIX / "format-source.twb")))["style"]       # extracted: new `created` each time
    d = read_answers(s.apply("d.twbx", style=str(FIX / "format-source.twb")))["style"]
    assert a["sha256"] == b["sha256"] and c["sha256"] == d["sha256"] and a["sha256"] != c["sha256"]


def test_stored_style_v3_and_old_reader_refuses(tmp_path, monkeypatch):
    s = Set(tmp_path)
    out = s.apply(style=STYLE)
    tpl = s.rev2(style=STYLE)
    assert _zip_json(tpl, MANIFEST_NAME)["version"] == 3 and read_answers(out)["version"] == 3
    monkeypatch.setattr(templates, "MANIFEST_VERSION", 2)
    monkeypatch.setattr(templates, "ANSWERS_VERSION", 2)        # what 0.6.1 and earlier read
    with pytest.raises(TemplateError, match="newer py-tbparse"):
        load_template(tpl)
    with pytest.raises(TemplateError, match="answers were made by a newer py-tbparse"):
        load_answers(out)
    assert _main(["template", "show", tpl]) == 4


def test_no_style_keeps_versions_2(tmp_path):
    s = Set(tmp_path)
    plain = s.apply()
    assert read_answers(plain)["version"] == 2 and "style" not in read_answers(plain)
    assert _zip_json(s.v1, MANIFEST_NAME)["version"] == 2 and "style" not in _zip_json(s.v1, MANIFEST_NAME)
    assert _zip_json(s.rev2(), MANIFEST_NAME)["version"] == 2
    again = s.apply("again.twbx")
    with zipfile.ZipFile(plain) as a, zipfile.ZipFile(again) as b:
        assert a.namelist() == b.namelist() and [a.read(n) for n in a.namelist()] == [b.read(n) for n in b.namelist()]


def test_titles_scope_in_the_manifest(tmp_path):
    s = Set(tmp_path, source="format-titles-target.twb")
    titles = tmp_path / "titles.style.json"
    _main(["style", "extract", TITLES, "-o", str(titles), "--scope", "titles", "--no-palettes"])
    entry = load_template(s.rev2(style=str(titles), style_scopes=("titles",))).manifest["style"]
    assert entry["titles"] is True and entry["scopes"] == ["titles"] and entry["applied"] > 0
    assert entry["values"]["version"] == 3 and entry["values"]["title_runs"]["sheet"]["bold"] == "true"
    blob = json.dumps(entry)
    assert "Customer" not in blob and "Quarterly" not in blob and "{{" not in blob
    plain = load_template(s.rev2("p.twbx", style=STYLE)).manifest["style"]
    assert "titles" not in plain


def test_stored_style_size_is_reported(tmp_path):
    s = Set(tmp_path)
    entry = read_answers(s.apply(style=STYLE))["style"]
    size = len(json.dumps(entry["values"], sort_keys=True))
    assert 0 < size < 1024 * 1024        # the style file limit (MAX_STYLE_BYTES in the GUI is 1 MB); a few KB for this fixture
    print(f"stored style size for format.style.json: {size} bytes")


# --- update ------------------------------------------------------------------------------------------------

def test_update_reapplies_stored_style_without_flag(tmp_path):
    s = Set(tmp_path)
    old = s.apply(style=STYLE)
    assert set(_counts(old)) == {"same"}
    new, rep = s.update(s.rev2(), old)
    assert set(_counts(new)) == {"same"}                            # the formats are back
    assert rep["style"]["source"] == "stored" and rep["style"]["name"] == "Acme"
    assert any("re-applied the style" in n and "stored with the old workbook" in n for n in rep["style_notes"])
    rows = rep["changes"][rep["changes"]["kind"] == "style"]
    assert list(rows["change"]) == ["style-reapplied"] and list(rows["impact"]) == ["re-applied"]
    answers = read_answers(new)
    assert answers["style"]["sha256"] == read_answers(old)["style"]["sha256"] and answers["version"] == 3
    assert answers["style"]["values"] == read_answers(old)["style"]["values"]
    # an update without a stored style does nothing about style
    plain_old = s.apply("plain.twbx")
    plain_new, rep2 = s.update(s.rev2("v2b.twbx"), plain_old, "plain_new.twbx")
    assert "style" not in rep2 and "style" not in read_answers(plain_new) and read_answers(plain_new)["version"] == 2
    assert not _counts(plain_new).get("same")


def test_update_style_flag_overrides_stored(tmp_path):
    s = Set(tmp_path)
    old = s.apply(style=STYLE)
    new, rep = s.update(s.rev2(), old, style=OTHER)
    assert rep["style"]["source"] == "given"
    assert read_answers(new)["style"]["name"] == OTHER["name"] and read_answers(new)["style"]["values"]["dashboard"] == OTHER["dashboard"]
    doc = _doc(new)
    assert doc.xpath("//zone[@type-v2='title']/zone-style/format[@attr='background-color']") == []     # the old style was not applied too
    assert doc.xpath("/workbook/dashboards/dashboard/zones/zone/zone-style/format[@attr='margin']/@value") == ["9"]
    rows = rep["changes"][rep["changes"]["kind"] == "style"]
    assert list(rows["change"]) == ["style-changed"] and list(rows["impact"]) == ["re-applied"]
    # the same style again: said so
    same, rep2 = s.update(s.rev2("v2c.twbx"), old, "same.twbx", style=STYLE)
    assert any("same style as before" in n for n in rep2["style_notes"])
    assert list(rep2["changes"].query("kind == 'style'")["change"]) == ["style-reapplied"]
    assert set(_counts(same)) == {"same"}
    # given with nothing stored: added
    plain_old = s.apply("plain.twbx")
    _, rep3 = s.update(s.rev2("v2d.twbx"), plain_old, "added.twbx", style=STYLE)
    assert list(rep3["changes"].query("kind == 'style'")["change"]) == ["style-added"]


def test_update_baked_and_stored_conflict_keep_and_force(tmp_path):
    s = Set(tmp_path)
    baked = s.rev2(style=STYLE)                       # revision 2 carries format.style.json (root margin 8)
    # stored: OTHER wants root margin 9 and header weight normal; not forced: the baked margin stays, the gap is filled
    old = s.apply(style=OTHER)
    new, rep = s.update(baked, old)
    doc = _doc(new)
    assert doc.xpath("/workbook/dashboards/dashboard/zones/zone/zone-style/format[@attr='margin']/@value")[0] == "8"
    notes = " ".join(rep["style_notes"])
    assert "also carries the baked style" in notes and "kept" in notes
    assert rep["style"]["source"] == "stored"
    assert list(rep["changes"].query("kind == 'style'")["change"]) == ["style-added", "style-reapplied"] or \
        set(rep["changes"].query("kind == 'style'")["change"]) == {"style-added", "style-reapplied"}
    # recorded force is respected: the stored style replaces the baked formats
    old_f = s.apply("old_f.twbx", style=OTHER, style_force=True)
    new_f, rep_f = s.update(baked, old_f, "new_f.twbx")
    assert _doc(new_f).xpath("/workbook/dashboards/dashboard/zones/zone/zone-style/format[@attr='margin']/@value")[0] == "9"
    assert "force" in " ".join(rep_f["style_notes"]) and read_answers(new_f)["style"]["force"] is True
    # an old revision with a baked style and a new one without: said in words
    old_baked_tpl = s.rev2("b1.twbx", style=STYLE)
    base_old = make_template  # noqa: F841
    bare_new = make_template(s.book, output_path=str(tmp_path / "b2.twbx"), revision_of=old_baked_tpl, description="no style")
    old_out = apply_template(load_template(old_baked_tpl), s.data, datasource=s.ds, allow_missing=True,
                             output_path=str(tmp_path / "from_baked.twbx"))
    _, rep_r = update_from_answers(bare_new, old_out, output_path=str(tmp_path / "r.twbx"), data=s.data, datasource=s.ds,
                                   allow_missing=True, report=(r := {})), r
    assert any('had a baked style "Acme"; the new one has none' in n for n in r["style_notes"])
    assert "style-removed" in set(r["changes"].query("kind == 'style'")["change"])


def test_update_no_style_switch(tmp_path):
    s = Set(tmp_path)
    old = s.apply(style=STYLE)
    new, rep = s.update(s.rev2(), old, no_style=True)
    assert "style" not in rep and "style" not in read_answers(new) and read_answers(new)["version"] == 2
    assert not _counts(new).get("same")
    assert any("--no-style" in n for n in rep["style_notes"])
    rows = rep["changes"].query("kind == 'style'")
    assert list(rows["change"]) == ["style-removed"] and list(rows["impact"]) == [""]
    with pytest.raises(StyleUsageError):
        s.update(s.rev2("v2x.twbx"), old, "x.twbx", style=STYLE, no_style=True)
    assert _main(["template", "update", s.rev2("v2y.twbx"), old, "--old", s.v1, "--no-style", "--style", STYLE]) == 2


def test_update_stored_hash_mismatch_exit_4_and_rule_t011(tmp_path, capsys):
    s = Set(tmp_path)
    old = s.apply(style=STYLE)
    bad = _rewrite(old, tmp_path / "bad.twbx", ANSWERS_NAME,
                   lambda a: a["style"]["values"]["fonts"]["all"].update({"font-size": "99"}))
    v2 = s.rev2()
    with pytest.raises(TemplateError, match="does not match its hash"):
        update_from_answers(v2, bad, output_path=str(tmp_path / "n.twbx"), data=s.data, datasource=s.ds, allow_missing=True, old=s.v1)
    assert not (tmp_path / "n.twbx").exists()
    assert _main(["template", "update", v2, bad, "--old", s.v1, "--write", str(tmp_path / "n.twbx")]) == 4
    capsys.readouterr()
    # the way out: give a style, or drop the stored one
    new, rep = s.update(v2, bad, "ok.twbx", style=STYLE)
    assert rep["style"]["source"] == "given"
    new2, rep2 = s.update(s.rev2("v2z.twbx"), bad, "ok2.twbx", no_style=True)
    assert "style" not in rep2
    # a not-valid style in the answers is the same
    worse = _rewrite(old, tmp_path / "worse.twbx", ANSWERS_NAME, lambda a: a["style"]["values"].update({"fonts": []}))
    with pytest.raises(TemplateError, match="not a valid style|need|fonts"):
        update_from_answers(v2, worse, output_path=str(tmp_path / "w.twbx"), data=s.data, datasource=s.ds, allow_missing=True, old=s.v1)
    # rule T011 on a template whose stored style was edited
    tpl = s.rev2("t11.twbx", style=STYLE)
    assert "T011" not in set(check_template(tpl)["rule"])
    tampered = _rewrite(tpl, tmp_path / "t11b.twbx", MANIFEST_NAME, lambda m: m["style"]["values"]["fonts"]["all"].update({"font-size": "99"}))
    found = check_template(tampered, only=["T011"])
    assert list(found["rule"]) == ["T011"] and "does not match its hash" in found["detail"].iloc[0]
    invalid = _rewrite(tpl, tmp_path / "t11c.twbx", MANIFEST_NAME, lambda m: m["style"]["values"].update({"fonts": []}))
    assert "not a valid style" in check_template(invalid, only=["T011"])["detail"].iloc[0]


def test_update_b8_entry_without_values(tmp_path):
    s = Set(tmp_path)
    old = s.apply(style=STYLE)

    def b8(a):
        a["version"] = 2
        del a["style"]["values"]
        del a["style"]["palettes"]
    legacy = _rewrite(old, tmp_path / "legacy.twbx", ANSWERS_NAME, b8)
    before = Path(legacy).read_bytes()
    assert load_answers(legacy)["style"]["name"] == "Acme"             # readable
    v2 = s.rev2()
    table = template_update_report(v2, legacy, old=s.v1, data=s.data)
    rows = table[table["kind"] == "style"]
    assert list(rows["impact"]) == ["needs-style"]
    new, rep = s.update(v2, legacy)
    assert "style" not in rep and "style" not in read_answers(new)
    assert any("not its values" in n and "cannot be applied again" in n for n in rep["style_notes"])
    assert not _counts(new).get("same")
    assert Path(legacy).read_bytes() == before                         # nothing was rewritten
    # giving a style is the way out
    new2, rep2 = s.update(s.rev2("v2k.twbx"), legacy, "n2.twbx", style=STYLE)
    assert set(_counts(new2)) == {"same"} and read_answers(new2)["version"] == 3


def test_force_with_fail_is_usage_error(tmp_path, capsys):
    s = Set(tmp_path)
    old = s.apply(style=STYLE)
    v2 = s.rev2()
    with pytest.raises(StyleUsageError, match="contradict"):
        s.update(v2, old, style=STYLE, style_force=True, style_on_clash="fail")
    with pytest.raises(StyleUsageError, match="need a style"):
        s.update(v2, old, "o.twbx", style_force=True)
    assert _main(["template", "update", v2, old, "--old", s.v1, "--style", STYLE, "--style-force",
                     "--style-on-clash", "fail", "--write", str(tmp_path / "x.twbx")]) == 2
    assert _main(["template", "update", v2, old, "--old", s.v1, "--style-force", "--write", str(tmp_path / "y.twbx")]) == 2
    assert not (tmp_path / "x.twbx").exists() and not (tmp_path / "y.twbx").exists()


def test_report_style_row_kinds(tmp_path):
    s = Set(tmp_path)
    old = s.apply(style=STYLE)
    plain = s.apply("plain.twbx")
    v1_baked = s.rev2("vb.twbx", style=STYLE)
    other_baked = make_template(s.book, output_path=str(tmp_path / "vc.twbx"), revision_of=s.v1, description="c", style=OTHER)

    def kinds(template, workbook, **kw):
        table = template_update_report(template, workbook, old=s.v1, data=s.data, **kw)
        return [(r.change, r.impact) for r in table[table["kind"] == "style"].itertuples()]

    assert kinds(s.rev2("v2.twbx"), old) == [("style-reapplied", "re-applied")]
    assert kinds(s.rev2("v2n.twbx"), old, no_style=True) == [("style-removed", "")]
    assert kinds(s.rev2("v2g.twbx"), plain, style=STYLE) == [("style-added", "re-applied")]
    assert kinds(s.rev2("v2h.twbx"), old, style=OTHER) == [("style-changed", "re-applied")]
    assert kinds(v1_baked, plain) == [("style-added", "auto-carry")]
    assert kinds(other_baked, plain) == [("style-added", "auto-carry")]
    assert kinds(v1_baked, old) == [("style-added", "auto-carry"), ("style-reapplied", "re-applied")]


def test_a_dashboard_style_needs_no_data_to_report(tmp_path):
    # the stage A report reads manifests and answers only: it plans nothing and never opens the workbook
    s = Set(tmp_path)
    old = s.apply(style=STYLE)
    table = template_update_report(s.rev2(), old, old=s.v1)
    assert (table["kind"] == "style").sum() == 1


# --- the command line -------------------------------------------------------------------------------------

def test_cli_update_dry_run_prints_the_plan_and_writes_nothing(tmp_path, capsys):
    s = Set(tmp_path)
    old = s.apply(style=STYLE)
    v2 = s.rev2()
    assert _main(["template", "update", v2, old, "--old", s.v1, "--data", s.data]) == 0
    out = capsys.readouterr()
    assert "style-reapplied" in out.out and "Style plan:" in out.out and "style plan only, nothing written" in out.err
    assert not (tmp_path / "old_r2.twbx").exists()
    # a plan with a fail row: exit 1
    old_target = Set(tmp_path / "t", source="format-target.twb") if (tmp_path / "t").mkdir() is None else None
    old_t = old_target.apply(style=STYLE, style_on_clash="skip")
    stored_fail = _rewrite(old_t, tmp_path / "fail.twbx", ANSWERS_NAME, lambda a: a["style"].update({"on_clash": "fail"}))
    code = _main(["template", "update", old_target.rev2(), stored_fail, "--old", old_target.v1, "--data", old_target.data])
    assert code == 1
    assert "--style-on-clash fail writes nothing" in capsys.readouterr().err


def test_cli_update_write_reapplies_and_exit_codes(tmp_path, capsys):
    s = Set(tmp_path)
    old = s.apply(style=STYLE)
    v2 = s.rev2()
    out = tmp_path / "w.twbx"
    assert _main(["template", "update", v2, old, "--old", s.v1, "--data", s.data, "--write", str(out)]) == 0
    err = capsys.readouterr().err
    assert 're-applied the style "Acme"' in err and "style root" not in err and "nothing here has been opened in Tableau" in err
    assert set(_counts(str(out))) == {"same"}
    # --write with a fail row writes nothing: exit 5
    t = tmp_path / "t"
    t.mkdir()
    st = Set(t, source="format-target.twb")
    old_t = st.apply(style=STYLE)
    fail = _rewrite(old_t, t / "fail.twbx", ANSWERS_NAME, lambda a: a["style"].update({"on_clash": "fail"}))
    target = t / "nf.twbx"
    assert _main(["template", "update", st.rev2(), fail, "--old", st.v1, "--data", st.data, "--write", str(target)]) == 5
    assert not target.exists()
    # a style with a role the dashboards lack: written, rows without a target: exit 7
    no_title = tmp_path / "nt"
    no_title.mkdir()
    sn = Set(no_title)
    doc = etree.parse(sn.book)
    for z in doc.xpath("//zone[@type-v2='title']"):
        z.getparent().remove(z)
    doc.write(sn.book, xml_declaration=True, encoding="utf-8")
    sn.v1 = make_template(sn.book, output_path=str(no_title / "v1b.twbx"), template_id="t-1")
    sn.t1 = load_template(sn.v1)
    old_n = sn.apply("old_n.twbx", style=STYLE)
    code = _main(["template", "update", sn.rev2("v2n.twbx"), old_n, "--old", sn.v1, "--data", sn.data, "--write", str(no_title / "n.twbx")])
    assert code == 7
    assert (no_title / "n.twbx").exists() and "not written (unsupported or no target)" in capsys.readouterr().err
    # a style file that cannot be read: exit 4
    assert _main(["template", "update", v2, old, "--old", s.v1, "--data", s.data, "--style", str(tmp_path / "missing.style.json"),
                     "--write", str(tmp_path / "m.twbx")]) == 4
