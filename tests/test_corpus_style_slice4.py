"""Slice 4 over the 200-workbook corpus (spec section 10): the titles scope, the Q2 counts, and a template that carries
a style through make, apply and update. The corpus is read locally; nothing here prints or stores a workbook name or
its text: failures name a workbook by its position in the sorted list, text is compared by hash only.

The files are not in git; fetch them with `python scripts/fetch_corpus.py`. Without them these tests skip."""

import csv
import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest
from lxml import etree

from py_tbparse import (
    TwbParser,
    apply_template,
    build_styled,
    extract_style,
    load_template,
    make_template,
    plan_style,
    update_from_answers,
    validate_workbook,
)

sys.path.insert(0, str(Path(__file__).parent))
from schema_check import new_schema_errors  # noqa: E402

CORPUS = Path(__file__).parent / "corpus"
FILES = sorted((CORPUS / "files").glob("*.twb")) if (CORPUS / "files").is_dir() else []
pytestmark = pytest.mark.skipif(not FILES, reason="corpus not fetched: python scripts/fetch_corpus.py")

FIX = Path(__file__).parent / "fixtures" / "style"
TITLES_STYLE = None
KNOWN_TITLE_ISSUES: dict = {}        # position -> reason; empty: none known
QUIET = {"same", "skip", "no-target", "unsupported"}


def _text_hash(path_or_bytes) -> str:
    """sha256 of every text run of the workbook, in document order. Compared, never shown."""
    data = path_or_bytes if isinstance(path_or_bytes, bytes) else Path(path_or_bytes).read_bytes()
    root = etree.fromstring(data) if data.lstrip().startswith(b"<") else None
    runs = ["".join(r.itertext()) for r in root.iter("run")] if root is not None else []
    return hashlib.sha256("\x00".join(runs).encode("utf-8")).hexdigest()


def _findings(path):
    df = validate_workbook(str(path))
    return set(zip(df["check"], df["datasource"], df["detail"]))


def _titles_style():
    """The fixed titles style: what extract gives from the hand-made titles source (a committed fixture)."""
    return extract_style(TwbParser(str(FIX / "format-titles-source.twb")), scopes=("titles",), palettes=False)


def test_titles_scope_on_every_workbook(tmp_path):
    fixed = _titles_style()
    failures, with_titles, applied_n, text_same = [], 0, 0, 0
    for n, path in enumerate(FILES):
        if n in KNOWN_TITLE_ISSUES:
            continue
        book = tmp_path / "b.twb"
        shutil.copy(path, book)
        before = book.read_bytes()
        h0 = _text_hash(before)
        try:
            parser = TwbParser(str(book))
            own = extract_style(parser, scopes=("titles",), palettes=False)
            # a self-style: default and force never change a run's text
            for force in (False, True):
                out = build_styled(parser, own, scopes=("titles",), force=force)
                if _text_hash(out) != h0:
                    failures.append(f"#{n}: titles self-apply (force={force}) changed the text")
            if own.get("title_runs"):
                with_titles += 1
            # the fixed style onto this workbook: default and force
            for force in (False, True):
                plan = plan_style(parser, fixed, scopes=("titles",), force=force)
                out = build_styled(parser, fixed, scopes=("titles",), force=force)
                if _text_hash(out) != h0:
                    failures.append(f"#{n}: fixed titles style (force={force}) changed the text")
                    continue
                text_same += 1
                dst = tmp_path / "o.twb"
                dst.write_bytes(out)
                errors = new_schema_errors(book, dst)
                if errors or _findings(dst) - _findings(book):
                    failures.append(f"#{n}: titles force={force} {errors[:2]} {sorted(_findings(dst) - _findings(book))[:2]}")
                    continue
                # a second pass is quiet: nothing is left to add or replace
                again = plan_style(TwbParser(str(dst)), fixed, scopes=("titles",), force=force)
                left = set(again["action"]) - QUIET
                if left:
                    failures.append(f"#{n}: titles force={force} second pass plans {sorted(left)}")
                applied_n += int((plan["action"].isin(["add", "force"])).sum())
        except Exception as e:   # noqa: BLE001 - the point is that nothing may raise
            failures.append(f"#{n}: raised {type(e).__name__}")
    assert not failures, "\n".join(failures[:40]) + f"\n({len(failures)} failure(s))"
    print(f"workbooks: {len(FILES)}; with title runs: {with_titles}; title text compared equal {text_same} times; "
          f"title attributes added or replaced: {applied_n}")


def test_q2_counts_on_every_workbook():
    """The boilerplate and field-bound counts exist for every scope and never raise; field-bound formats are counted,
    not touched."""
    fixed = str(FIX / "format.style.json")
    failures, field_bound = [], 0
    for n, path in enumerate(FILES):
        try:
            parser = TwbParser(str(path))
            plan = plan_style(parser, fixed, scopes=("workbook", "dashboards", "sheets", "titles"))
            fb = plan.attrs.get("field_bound_present")
            if not isinstance(fb, dict):
                failures.append(f"#{n}: no field_bound_present")
                continue
            field_bound += sum(fb.values())
        except Exception as e:   # noqa: BLE001
            failures.append(f"#{n}: raised {type(e).__name__}")
    assert not failures, "\n".join(failures[:40])
    print(f"field-bound formats counted over the corpus: {field_bound}")


def test_template_carries_a_style_through_make_apply_update(tmp_path):
    fixed = str(FIX / "format.style.json")
    D = ("workbook", "dashboards")
    failures, rounds, same_as_direct = [], 0, 0
    for n, path in enumerate(FILES):
        work = tmp_path / f"w{n % 3}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        book = work / "book.twb"
        shutil.copy(path, book)
        try:
            v1 = make_template(str(book), output_path=str(work / "v1.twbx"), template_id="c-1")
            template = load_template(v1)
            entry = next((e for e in template.manifest["datasources"] if e["fields"]), None)
            if entry is None:
                continue
            data = work / "d.csv"
            with open(data, "w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
            base = apply_template(template, str(data), datasource=entry["name"], allow_missing=True,
                                  output_path=str(work / "base.twbx"))
            old = apply_template(template, str(data), datasource=entry["name"], allow_missing=True, style=fixed,
                                 style_scopes=D, output_path=str(work / "old.twbx"))
            v2 = make_template(str(book), output_path=str(work / "v2.twbx"), revision_of=v1)
            report: dict = {}
            new = update_from_answers(v2, old, output_path=str(work / "new.twbx"), data=str(data),
                                      datasource=entry["name"], allow_missing=True, old=v1, report=report)
            rounds += 1
            if report.get("style", {}).get("source") != "stored":
                failures.append(f"#{n}: update did not re-apply the stored style")
                continue
            # the update's output has the same formats as applying the style directly
            direct = apply_template(load_template(v2), str(data), datasource=entry["name"], allow_missing=True, style=fixed,
                                    style_scopes=D, output_path=str(work / "direct.twbx"))
            a = etree.tostring(TwbParser(new).xml_doc.getroot())
            b = etree.tostring(TwbParser(direct).xml_doc.getroot())
            if a == b:
                same_as_direct += 1
            else:
                failures.append(f"#{n}: update differs from applying the style to the new revision")
            errors = new_schema_errors(base, new)
            if errors or _findings(new) - _findings(base):
                failures.append(f"#{n}: update {errors[:2]} {sorted(_findings(new) - _findings(base))[:2]}")
            again = plan_style(TwbParser(new), fixed, scopes=D)
            if set(again["action"]) - QUIET:
                failures.append(f"#{n}: not idempotent {sorted(set(again['action']) - QUIET)}")
        except Exception as e:   # noqa: BLE001
            failures.append(f"#{n}: raised {type(e).__name__}")
    assert not failures, "\n".join(failures[:40]) + f"\n({len(failures)} failure(s))"
    print(f"update rounds: {rounds}; identical to a direct apply: {same_as_direct}")
