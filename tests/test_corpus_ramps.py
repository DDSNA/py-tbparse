"""Slice 1b over the 200-workbook corpus (docs/specs/wp7-1b-ramps-to-palettes.md section 9.2): the colour ramps inside
sheets, exported and imported as named palettes. The corpus is read locally; nothing here prints, copies or stores a
workbook name or its text: failures name a workbook by its position in the sorted list, generated palette names are
compared by hash only, and the log has totals.

The files are not in git; fetch them with `python scripts/fetch_corpus.py`. Without them these tests skip."""

import hashlib
import shutil
import sys
from pathlib import Path

import pytest
from lxml import etree

from py_tbparse import (
    TwbParser,
    build_export,
    build_with_palettes,
    check_style_file,
    export_palettes,
    import_palettes,
    inline_ramps,
    palette_records,
    plan_palette_import,
    read_palettes,
    validate_workbook,
)

sys.path.insert(0, str(Path(__file__).parent))
from schema_check import new_schema_errors  # noqa: E402

CORPUS = Path(__file__).parent / "corpus"
FILES = sorted((CORPUS / "files").glob("*.twb")) if (CORPUS / "files").is_dir() else []
pytestmark = pytest.mark.skipif(not FILES, reason="corpus not fetched: python scripts/fetch_corpus.py")

KNOWN_ISSUES: dict = {}          # position -> reason; empty: none known

# the census of the corpus (spec 2.2); if the corpus changes, update the numbers with the reason in the same commit
CENSUS = {"ramps": 19, "workbooks": 10, "regular": 0, "not_custom": 0, "invalid": 0, "over_20": 1, "without_preferences": 0}


def _doc(path):
    return TwbParser(str(path)).xml_doc


def _findings(path):
    df = validate_workbook(str(path))
    return set(zip(df["check"], df["datasource"], df["detail"]))


def _fcp(path) -> int:
    return sum(1 for el in etree.parse(str(path)).iter() if isinstance(el.tag, str) and "_.fcp." in el.tag)


def _worksheets(path) -> bytes:
    return b"".join(etree.tostring(w) for w in _doc(path).xpath("/workbook/worksheets/worksheet"))


def _with_ramps():
    return [(n, p) for n, p in enumerate(FILES) if inline_ramps(str(p))]


def test_every_color_palette_is_in_a_known_place():
    odd = []
    for n, path in enumerate(FILES):
        doc = _doc(path)
        total = len(doc.xpath("//color-palette"))
        known = len(doc.xpath("/workbook/preferences/color-palette")) + len(doc.xpath("//encoding/color-palette"))
        if total != known:
            odd.append(n)
    assert not odd, f"{len(odd)} workbook(s) hold a colour palette in an unseen place: positions {odd[:20]}"


def test_census_of_inline_ramps():
    got = dict.fromkeys(CENSUS, 0)
    for path in FILES:
        ramps = inline_ramps(str(path))
        if not ramps:
            continue
        got["workbooks"] += 1
        got["ramps"] += len(ramps)
        got["regular"] += sum(r["type"] == "regular" for r in ramps)
        got["not_custom"] += sum(r["attrs"].get("custom") != "true" for r in ramps)
        got["invalid"] += sum(r["status"] == "invalid" for r in ramps)
        got["over_20"] += sum(len(r["colors"]) > 20 for r in ramps)
        got["without_preferences"] += not _doc(path).xpath("/workbook/preferences")
    print(f"census: {got}")
    assert got == CENSUS


def test_reading_never_raises_and_the_flag_off_is_today():
    for n, path in enumerate(FILES):
        named = read_palettes(str(path))
        both = read_palettes(str(path), include_inline=True)
        assert both[:len(named)] == named, f"#{n}: the named palettes changed with the flag on"
        assert [r for r in palette_records(str(path))] == [r for r in palette_records(str(path), include_inline=False)]
    print(f"read {len(FILES)} workbooks with and without the flag")


def test_export_import_and_self_import_of_the_workbooks_with_ramps(tmp_path):
    failures, added_first, skipped_second, ramps_n = [], 0, 0, 0
    for n, path in _with_ramps():
        a, b = tmp_path / "a", tmp_path / "b"
        for d in (a, b):
            d.mkdir(exist_ok=True)
        book, out = a / "wb.twb", b / "wb.twb"
        shutil.copy(path, book)
        out.unlink(missing_ok=True)
        try:
            names = [r["name"] for r in inline_ramps(str(book)) if r["status"] != "duplicate"]
            if len(names) != len(set(names)):
                failures.append(f"#{n}: generated names are not unique")
            for suffix in (".tps", ".style.json"):
                exp = tmp_path / f"e{suffix}"
                exp.unlink(missing_ok=True)
                export_palettes(str(book), exp, include_inline=True)
                bad = [x for x in check_style_file(str(exp)) if not x.startswith("warning:")]
                if bad or read_palettes(str(exp)) != read_palettes(str(book), include_inline=True):
                    failures.append(f"#{n}: export to {suffix} does not read back the same ({len(bad)} problem(s))")
            lib = [r for r in palette_records(str(book), include_inline=True) if not r.get("_skip")]
            plan = plan_palette_import(str(book), lib, on_clash="fail")
            first = set(plan["action"]) - {"skip-identical", "invalid"}
            if first - {"add"}:
                failures.append(f"#{n}: first self-import plans {sorted(first)}")
            added_first += int((plan["action"] == "add").sum())
            ramps_n += int((plan["action"] == "add").sum())
            import_palettes(str(book), lib, out, on_clash="fail")
            if _worksheets(out) != _worksheets(book):
                failures.append(f"#{n}: a worksheet changed")
            if (_doc(out).xpath("count(//encoding/color-palette)") != _doc(book).xpath("count(//encoding/color-palette)")):
                failures.append(f"#{n}: a sheet ramp was lost or added")
            errors = new_schema_errors(book, out)
            if errors and n not in KNOWN_ISSUES:
                failures.append(f"#{n}: {len(errors)} new schema error(s): {errors[:1]}")
            if _findings(out) - _findings(book):
                failures.append(f"#{n}: validate_workbook finds something new")
            if _fcp(out) != _fcp(book):
                failures.append(f"#{n}: an _.fcp.* element appeared or went")
            # second run on the output (same file name, so the same generated names): all skip-identical
            lib2 = [r for r in palette_records(str(out), include_inline=True) if not r.get("_skip")]
            again = plan_palette_import(str(out), lib2, on_clash="fail")
            left = set(again["action"]) - {"skip-identical", "invalid"}
            if left:
                failures.append(f"#{n}: second self-import plans {sorted(left)}")
            skipped_second += int((again["action"] == "skip-identical").sum())
        except Exception as e:   # noqa: BLE001 - nothing may raise
            failures.append(f"#{n}: raised {type(e).__name__}")
    assert not failures, "\n".join(failures[:40]) + f"\n({len(failures)} failure(s))"
    print(f"workbooks with ramps: {len(_with_ramps())}; palettes added by the first self-import: {added_first}; "
          f"skip-identical in the second: {skipped_second}")


def test_all_generated_palettes_into_every_workbook(tmp_path):
    sources = [str(p) for _, p in _with_ramps()]
    data = build_export(sources, "tps", on_clash="skip", include_inline=True)
    lib = tmp_path / "lib.tps"
    lib.write_bytes(data)
    palettes = read_palettes(str(lib))
    failures = []
    for n, path in enumerate(FILES):
        book, out = tmp_path / "b.twb", tmp_path / "o.twb"
        shutil.copy(path, book)
        try:
            out.write_bytes(build_with_palettes(str(book), palettes, on_clash="skip"))
            errors = new_schema_errors(book, out)
            if errors and n not in KNOWN_ISSUES:
                failures.append(f"#{n}: {len(errors)} new schema error(s): {errors[:1]}")
        except Exception as e:   # noqa: BLE001
            failures.append(f"#{n}: raised {type(e).__name__}")
    assert not failures, "\n".join(failures[:40]) + f"\n({len(failures)} failure(s))"
    print(f"{len(palettes)} generated palettes imported into {len(FILES)} workbooks")


def test_generated_names_are_deterministic():
    def digest():
        h = hashlib.sha256()
        for path in FILES:
            for r in inline_ramps(str(path)):
                h.update(f"{r['name']}\x00{r['status']}\x00{r['sheet']}\x01".encode("utf-8"))
        return h.hexdigest()
    assert digest() == digest()
    try:
        import resource                      # not on Windows
        print(f"peak memory so far: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB")
    except ImportError:
        pass
