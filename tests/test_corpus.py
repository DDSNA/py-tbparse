"""Every feature over a corpus of 200 real workbooks (tests/corpus).

The files are not in git; fetch them with `python scripts/fetch_corpus.py`. Without
them these tests skip, so the normal suite is unaffected.
"""

import csv
import hashlib
import shutil
import sys
from pathlib import Path

import pytest

from py_tbparse import (
    TwbParser,
    apply_template,
    field_usage,
    load_template,
    make_template,
    suggest_mapping,
    suggest_renames,
)
from py_tbparse._tables import TABLE_SPECS
from py_tbparse.rename import build_renamed_workbook
from py_tbparse.templates import read_data

sys.path.insert(0, str(Path(__file__).parent))

CORPUS = Path(__file__).parent / "corpus"
FILES = sorted((CORPUS / "files").glob("*.twb")) if (CORPUS / "files").is_dir() else []

pytestmark = pytest.mark.skipif(not FILES, reason="corpus not fetched: python scripts/fetch_corpus.py")


def test_corpus_is_the_one_in_the_manifest():
    rows = list(csv.DictReader(open(CORPUS / "manifest.csv", encoding="utf-8")))
    present = {p.name: p for p in FILES}
    assert set(present) <= {r["file"] for r in rows}
    for r in rows:
        if r["file"] in present:
            assert hashlib.sha256(present[r["file"]].read_bytes()).hexdigest() == r["sha256"], r["file"]


def test_every_table_extracts_from_every_workbook(strict_extractors):
    for path in FILES:
        parser = TwbParser(str(path))
        for name, spec in TABLE_SPECS.items():
            spec(parser)  # must not raise: strict_extractors makes an extractor's exception reach the test


def test_rename_everything_keeps_every_report_consistent(tmp_path):
    for path in FILES:
        parser = TwbParser(str(path))
        report = {}
        data = build_renamed_workbook(parser, suggest_renames(parser), report)
        assert report["skipped"] == 0, path.name
        out = tmp_path / "r.twb"
        out.write_bytes(data)
        again = TwbParser(str(out))
        sheets = set(again.xml_doc.xpath("/workbook/worksheets/worksheet/@name"))
        assert len(sheets) == len(set(parser.xml_doc.xpath("/workbook/worksheets/worksheet/@name"))), path.name
        known = sheets | set(again.xml_doc.xpath("/workbook/dashboards/dashboard/@name"))
        assert set(again.get_dashboard_sheets()["sheet"]) <= known, path.name


def test_template_round_trip_on_every_workbook(tmp_path):
    for n, path in enumerate(FILES):
        work = tmp_path / f"w{n}"
        work.mkdir()
        book = work / "book.twb"
        shutil.copy(path, book)
        field_usage(TwbParser(str(book)))
        template = load_template(make_template(str(book)))
        for i, entry in enumerate(template.manifest["datasources"]):
            if not entry["fields"]:
                continue
            csv_path = work / f"d{i}.csv"
            with open(csv_path, "w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
            mapping = suggest_mapping(template, read_data(str(csv_path)), datasource=entry["name"])
            # a field always finds its own column again, unless a joined source
            # has the same column name in two tables and one CSV can only feed one
            lost = mapping[mapping["required"] & (mapping["mapped_to"] == "")]
            assert all("already used by" in s for s in lost["status"]), (path.name, list(lost["field"]))
            apply_template(template, str(csv_path), datasource=entry["name"], allow_missing=True,
                           output_path=str(work / f"o{i}.twbx"))


def test_answers_explain_and_checks_on_every_workbook(tmp_path, monkeypatch):
    """Version 2 on real workbooks: ids are unique, nothing raises, and the answers a workbook keeps make
    that same workbook again, byte for byte."""
    import py_tbparse.templates as templates
    from py_tbparse import broken_sheets, check_data, explain

    monkeypatch.setattr(templates, "_now", lambda: "2026-10-02T00:00:00+00:00")
    for n, path in enumerate(FILES):
        work = tmp_path / f"w{n}"
        work.mkdir()
        book = work / "book.twb"
        shutil.copy(path, book)
        template = load_template(make_template(str(book)))
        assert template.id and template.manifest["version"] == 2, path.name
        for entry in template.manifest["datasources"]:
            uids = [f["uid"] for f in entry["fields"]]
            assert len(uids) == len(set(uids)), path.name
        entry = next((e for e in template.manifest["datasources"] if e["fields"]), None)
        if entry is None:
            continue
        csv_path = work / "d.csv"
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
        data = read_data(str(csv_path))
        mapping = suggest_mapping(template, data, datasource=entry["name"])
        for frame in (broken_sheets(template, mapping, datasource=entry["name"]),
                      explain(template, data, mapping, datasource=entry["name"]),
                      check_data(template, data, mapping, datasource=entry["name"])):
            assert frame is not None, path.name
        first = apply_template(template, str(csv_path), datasource=entry["name"], allow_missing=True,
                               output_path=str(work / "first.twbx"))
        again = apply_template(template, answers=first, allow_missing=True, output_path=str(work / "again.twbx"))
        assert Path(first).read_bytes() == Path(again).read_bytes(), path.name


def test_apply_folder_writes_every_file_on_every_workbook(tmp_path):
    """Two data files per template, `min_mapped=0` so a field a CSV cannot feed does not skip the file."""
    from py_tbparse import apply_template_folder

    for n, path in enumerate(FILES):
        work = tmp_path / f"w{n}"
        work.mkdir()
        book = work / "book.twb"
        shutil.copy(path, book)
        template = make_template(str(book), output_path=str(work / "book.template.twbx"))
        entry = next((e for e in load_template(template).manifest["datasources"] if e["fields"]), None)
        if entry is None:
            continue
        folder = work / "data"
        folder.mkdir()
        for name in ("a", "b"):
            with open(folder / f"{name}.csv", "w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
        table = apply_template_folder(template, str(folder), output_dir=str(work / "out"), min_mapped=0.0,
                                      datasource=entry["name"])
        assert list(table["status"]) == ["ok", "ok"], (path.name, table.to_dict("records"))
        assert sorted(p.name for p in (work / "out").iterdir()) == ["book_a.twbx", "book_b.twbx", "summary.csv"]


def test_a_second_revision_identical_to_the_first_reports_no_change_on_every_workbook(tmp_path):
    """Revision 2 made from the same workbook: no change in the diff, none in the report against answers a
    workbook of revision 1 kept, and the update of such a workbook is a clean re-apply."""
    from py_tbparse import diff_template_revisions, template_update_report, update_from_answers

    for n, path in enumerate(FILES):
        work = tmp_path / f"w{n}"
        work.mkdir()
        book = work / "book.twb"
        shutil.copy(path, book)
        v1 = make_template(str(book), output_path=str(work / "v1.twbx"))
        v2 = make_template(str(book), output_path=str(work / "v2.twbx"), revision_of=v1)
        assert load_template(v2).id == load_template(v1).id and load_template(v2).revision == 2, path.name
        diff = diff_template_revisions(v1, v2)
        assert diff.empty, (path.name, diff.to_dict("records"))
        entry = next((e for e in load_template(v1).manifest["datasources"] if e["fields"]), None)
        if entry is None:
            continue
        csv_path = work / "d.csv"
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
        first = apply_template(v1, str(csv_path), datasource=entry["name"], allow_missing=True,
                               output_path=str(work / "first.twbx"))
        report = template_update_report(v2, first)
        assert report.empty, (path.name, report.to_dict("records"))
        out = update_from_answers(v2, first, allow_missing=True, output_path=str(work / "second.twbx"))
        assert out and Path(out).exists(), path.name


def test_template_check_and_markdown_on_every_workbook(tmp_path):
    """Every rule runs without crashing, the frame is deterministic, the Markdown page is well formed
    and never carries a credential, over templates made from all 200 workbooks."""
    import re

    from py_tbparse.docgen import template_markdown
    from py_tbparse.findings import FINDING_COLUMNS
    from py_tbparse.template_check import check_template, template_rule_ids

    seen = set()
    for n, path in enumerate(FILES):
        work = tmp_path / f"w{n}"
        work.mkdir()
        book = work / "book.twb"
        shutil.copy(path, book)
        template = load_template(make_template(str(book)))
        found = check_template(template)
        assert list(found.columns) == FINDING_COLUMNS
        assert not found["detail"].str.startswith("rule failed").any(), (path.name, found[found["detail"].str.startswith("rule failed")].to_dict("records"))
        assert set(found["rule"]) <= set(template_rule_ids())
        assert found.equals(check_template(template)), path.name
        seen |= set(found["rule"])
        page = template_markdown(template)
        assert page == template_markdown(template)
        block = []
        for line in page.splitlines() + [""]:
            if line.startswith("|"):
                block.append(len(re.split(r"(?<!\\)\|", line.strip())) - 2)
            elif block:
                assert len(set(block)) == 1, (path.name, block)
                block = []
        for secret in ("password=", "username="):
            assert secret not in page, path.name
    assert {"T001", "T010"} <= seen        # the rules that must fire on real workbooks did


def test_library_self_import():
    """Export every datasource's calculations and parameters, import them into the same workbook: nothing
    may be added or fail. Export must never raise."""
    from py_tbparse import export_library, plan_import, build_imported_workbook
    checked = 0
    for path in FILES:
        parser = TwbParser(str(path))
        for ds in parser.xml_doc.xpath("/workbook/datasources/datasource[@name!='Parameters']"):
            rep = {}
            try:
                lib = export_library(parser, datasource=ds.get("name"), report=rep)
            except Exception as e:   # noqa: BLE001 - the point is that nothing may raise
                pytest.fail(f"{path.name} / {ds.get('name')}: export raised {e!r}")
            # calculations that refer to another datasource are not exported: counted, and named here
            assert rep["unsupported_names"] == KNOWN_UNSUPPORTED.get((path.name, ds.get("name")), []), \
                f"{path.name} / {ds.get('name')}: {rep['unsupported_names']} not exported (a new known issue?)"
            if not lib["entries"]:
                continue
            checked += 1
            plan = plan_import(parser, lib, datasource=ds.get("name"), on_clash="rename")
            rows = plan[plan["uid"] != ""]
            assert set(rows["action"]) == {"skip-identical"}, f"{path.name} / {ds.get('name')}: {rows[rows['action'] != 'skip-identical'][['name', 'action', 'reason']].to_dict('records')}"
            report = {}
            build_imported_workbook(parser, lib, datasource=ds.get("name"), on_clash="rename", report=report)
            assert report["failed"] == 0 and report["added"] == 0
    assert checked > 100


# Calculations that refer to another datasource (`[other].[Field]`) are not exported: the first slice of
# libraries does not handle them (docs/wp6-library-design.md, section 2). Known issues, by (workbook,
# datasource): the corpus has two such calculations (the design doc counted three, including a worksheet copy).
KNOWN_UNSUPPORTED = {
    ("PacktPublishing__Advanced-Analytics-with-R-and-Tableau__Chapter_4.twb", "csv.41596.059997384262"):
        ["Calculation_3521122022654976", "Calculation_7061121072343255"],
}


# Workbooks whose palette handling is a known issue. Empty: none were found.
KNOWN_STYLE_ISSUES: dict[str, str] = {}


def test_style_palettes_on_every_workbook(tmp_path):
    """read_palettes never raises; a self-import changes nothing; the workbooks with a named palette export to
    a .tps that checks clean and re-reads the same; importing those palettes into every workbook adds no
    schema error that the workbook did not already have."""
    from lxml import etree
    from py_tbparse import build_with_palettes, check_style_file, export_palettes, plan_palette_import, read_palettes
    from schema_check import new_schema_errors

    with_palettes = {}
    for path in FILES:
        if path.name in KNOWN_STYLE_ISSUES:
            continue
        parser = TwbParser(str(path))
        try:
            rep = {}
            palettes = read_palettes(parser, rep)
        except Exception as e:   # noqa: BLE001 - the point is that nothing may raise
            pytest.fail(f"{path.name}: read_palettes raised {e!r}")
        assert rep["invalid"] == [], f"{path.name}: invalid palettes {rep['invalid']}"
        plan = plan_palette_import(parser, parser)
        assert set(plan["action"]) <= {"skip-identical"}, path.name
        assert len(plan) == len(palettes)
        assert etree.tostring(etree.fromstring(build_with_palettes(parser, parser))) == \
            etree.tostring(parser.xml_doc.getroot()), path.name
        if palettes:
            with_palettes[path.name] = palettes
    assert len(with_palettes) == 3, sorted(with_palettes)         # the census: 3 of 200
    merged = []
    for name, palettes in with_palettes.items():
        out = export_palettes([str(CORPUS / "files" / name)], tmp_path / f"{name}.tps")
        assert check_style_file(out) == [], name
        assert read_palettes(out) == palettes, name
        merged += palettes
    for path in FILES:
        if path.name in KNOWN_STYLE_ISSUES:
            continue
        data = build_with_palettes(str(path), merged, on_clash="skip")
        assert new_schema_errors(str(path), data) == [] or path.name in KNOWN_STYLE_ISSUES, path.name


# Workbooks whose formatting handling is a known issue, with the reason. Empty: none were found.
KNOWN_FORMAT_ISSUES: dict[str, str] = {}

FORMAT_SCOPES_TESTED = ("workbook", "dashboards", "sheets")


def test_style_formats_on_every_workbook(tmp_path):
    """extract_style never raises; a self-apply with the default policy changes nothing; with force the workbook
    scope is still a no-op; the extracted style of every workbook with formatting applies onto one fixed target
    without adding a schema error."""
    from lxml import etree
    from py_tbparse import build_styled, extract_style, plan_style
    from schema_check import new_schema_errors

    target = str(Path(__file__).parent / "fixtures" / "style" / "format-bare.twb")
    S = FORMAT_SCOPES_TESTED
    with_formats = 0
    filled_up = 0
    failures = []
    for path in FILES:
        if path.name in KNOWN_FORMAT_ISSUES:
            continue
        parser = TwbParser(str(path))
        try:
            extracted = extract_style(parser, scopes=S, palettes=False)
        except Exception as e:   # noqa: BLE001 - the point is that nothing may raise
            pytest.fail(f"{path.name}: extract_style raised {e!r}")
        before = etree.tostring(parser.xml_doc.getroot())
        plan = plan_style(parser, extracted, scopes=S)
        quiet = {"same", "skip", "no-target"}
        # The extracted style is a modal summary: a zone or sheet that lacks the most frequent value gets it
        # (`add`). So the default self-apply is a no-op only where nothing is missing; the workbook scope never adds.
        odd = set(plan["action"]) - quiet - {"add"}
        adds = set(plan[plan["action"] == "add"]["scope"])
        if odd or adds - {"dashboards", "sheets"}:
            failures.append(f"{path.name}: self-apply plans {sorted(odd)} {sorted(adds)}")
            continue
        got = build_styled(parser, extracted, scopes=S)
        if not adds:
            if etree.tostring(etree.fromstring(got)) != before:
                failures.append(f"{path.name}: self-apply changed the tree")
                continue
        else:
            filled_up += 1
            second = tmp_path / "second.twb"
            second.write_bytes(got)
            again = plan_style(TwbParser(str(second)), extracted, scopes=S)    # the fill-in is complete: a second pass is quiet
            if not set(again["action"]) <= quiet:
                failures.append(f"{path.name}: second self-apply plans {sorted(set(again['action']))}")
                continue
        got = build_styled(parser, extracted, scopes=("workbook",), force=True)
        if etree.tostring(etree.fromstring(got)) != before:
            failures.append(f"{path.name}: forced workbook self-apply changed the tree")
            continue
        has = any(extracted.get(k) for k in ("fonts", "workbook_rules", "dashboard", "sheet_defaults"))
        if not has:
            continue
        with_formats += 1
        try:
            data = build_styled(target, extracted, scopes=S)
            errors = new_schema_errors(target, data)
        except Exception as e:   # noqa: BLE001
            failures.append(f"{path.name}: raised {e!r}")
            continue
        if errors:
            failures.append(f"{path.name}: {errors[:3]}")
    assert not failures, "\n".join(failures)
    assert with_formats > 0
    print(f"workbooks with formatting: {with_formats}; self-apply filled in missing zones or sheets: {filled_up}")


KNOWN_TEMPLATE_STYLE_ISSUES: dict[str, str] = {}


def test_template_with_style_on_every_workbook(tmp_path):
    """`make_template(style=)` and `apply_template(style=)` on every workbook: nothing raises; a self-style leaves the
    template's workbook as a no-style template except `add` rows (a modal summary fills a zone or sheet that lacks the
    most frequent value); with force and the workbook scope the tree is unchanged; the fixed style adds no schema error
    and no dangling reference compared with the same template made or applied without a style. The schema comparison
    covers the workbook, dashboards, sheets and titles scopes. The 2026.2 schema wants a `table/style` in every sheet,
    and a sheet without one reports only that error, hiding the later ones (for example a sheet with no `panes`). So the
    baseline for the sheets scope is the same template with an empty `style` put after the `view` of every sheet that
    lacks one: only errors beyond that are the writer's."""
    from lxml import etree
    from py_tbparse import extract_style, plan_style, validate_workbook
    from schema_check import new_schema_errors

    fixed = str(Path(__file__).parent / "fixtures" / "style" / "format.style.json")
    S = FORMAT_SCOPES_TESTED
    D = ("workbook", "dashboards")
    A = ("workbook", "dashboards", "sheets", "titles")

    def with_empty_sheet_styles(path):
        from schema_check import twb_bytes
        root = etree.fromstring(twb_bytes(path))
        for table in root.iter("table"):
            if table.getparent().tag == "worksheet" and table.find("style") is None:
                view = table.find("view")
                table.insert(0 if view is None else list(table).index(view) + 1, etree.Element("style"))
        return etree.tostring(root)

    def findings(path):
        df = validate_workbook(str(path))
        return set(zip(df["check"], df["datasource"], df["detail"]))

    def tree(path):
        return etree.tostring(TwbParser(str(path)).xml_doc.getroot())

    failures = []
    made = applied = 0
    for n, path in enumerate(FILES):
        if path.name in KNOWN_TEMPLATE_STYLE_ISSUES:
            continue
        work = tmp_path / f"w{n}"
        work.mkdir()
        book = work / "book.twb"
        shutil.copy(path, book)
        try:
            extracted = extract_style(TwbParser(str(book)), scopes=S, palettes=False)
            plain = make_template(str(book), output_path=str(work / "plain.twbx"))
            plain_tree = tree(plain)
            plan = plan_style(TwbParser(plain), extracted, scopes=S)
            adds = set(plan[plan["action"] == "add"]["scope"])
            odd = set(plan["action"]) - {"same", "skip", "no-target", "add"}
            if odd or adds - {"dashboards", "sheets"}:
                failures.append(f"{path.name}: self-style plans {sorted(odd)} {sorted(adds)}")
                continue
            own = make_template(str(book), output_path=str(work / "own.twbx"), style=extracted, style_scopes=S)
            if not adds and tree(own) != plain_tree:
                failures.append(f"{path.name}: a self-style changed the template with nothing to add")
                continue
            forced = make_template(str(book), output_path=str(work / "forced.twbx"), style=extracted,
                                   style_scopes=("workbook",), style_force=True)
            if tree(forced) != plain_tree:
                failures.append(f"{path.name}: a forced workbook-scope self-style changed the template")
                continue
            styled = make_template(str(book), output_path=str(work / "styled.twbx"), style=fixed, style_scopes=D)
            make_template(str(book), output_path=str(work / "styled-sheets.twbx"), style=fixed, style_scopes=S)
            all_scopes = make_template(str(book), output_path=str(work / "styled-all.twbx"), style=fixed, style_scopes=A)
            made += 1
            errors = new_schema_errors(plain, styled) + new_schema_errors(with_empty_sheet_styles(plain), all_scopes)
            if errors or findings(styled) - findings(plain) or findings(work / "styled-sheets.twbx") - findings(plain):
                failures.append(f"{path.name}: styled template {errors[:2]} {sorted(findings(styled) - findings(plain))[:2]}")
                continue
            template = load_template(plain)
            entry = next((e for e in template.manifest["datasources"] if e["fields"]), None)
            if entry is None:
                continue
            csv_path = work / "d.csv"
            with open(csv_path, "w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
            base = apply_template(template, str(csv_path), datasource=entry["name"], allow_missing=True,
                                  output_path=str(work / "base.twbx"))
            out = apply_template(template, str(csv_path), datasource=entry["name"], allow_missing=True,
                                 output_path=str(work / "out.twbx"), style=fixed, style_scopes=A)
            carried = apply_template(load_template(styled), str(csv_path), datasource=entry["name"], allow_missing=True,
                                     output_path=str(work / "carried.twbx"))
            applied += 1
            # a carried style has no sheets scope (the template was styled with D), so its baseline is the plain apply
            for label, got, baseline in (("apply --style", out, with_empty_sheet_styles(base)),
                                         ("apply of a styled template", carried, base)):
                errors = new_schema_errors(baseline, got)
                if errors or findings(got) - findings(base):
                    failures.append(f"{path.name}: {label} {errors[:2]} {sorted(findings(got) - findings(base))[:2]}")
        except Exception as e:   # noqa: BLE001 - the point is that nothing may raise
            failures.append(f"{path.name}: raised {e!r}")
    assert not failures, "\n".join(failures)
    print(f"workbooks: {len(FILES)}; styled templates made: {made}; applied with a style: {applied}")
