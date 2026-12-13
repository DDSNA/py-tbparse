#!/usr/bin/env python3
"""Write one of every kind of file py-tbparse produces into one folder, to open in Tableau Desktop by hand.

    python scripts/make_tableau_check_pack.py OUT_DIR

Nothing here has been opened in Tableau. The inputs are committed files, no corpus is needed:

    docs/demo/coffee-shop.twb               rename, prune, slice, sanitize, palettes (hand-made: no connection)
    tests/fixtures/public/filtering.twb     sheet copy, dashboard copy, scaffold, sanitize --fake-data, templates
                                            (a workbook Tableau wrote; one CSV-style table)
    tests/fixtures/library/*.twb            library import
    tests/fixtures/style/palettes.twb       the palettes
    tests/fixtures/style/ramps-check*.twb   colour ramps inside two sheets (copies of filtering.twb, hand-edited)
    tests/fixtures/style/format-*.twb       the fonts (copies of filtering.twb, hand-edited) and format.style.json

The files are numbered; the list of what to look at is docs/tableau-check.md. A `results.csv` with one row per
file is written for the person at Tableau to fill in, and `commands.txt` lists the exact command behind each
file. The template files (2x-5x) come from scripts/make_verification_pack.py, run into OUT_DIR/templates;
file 56 also needs a second template revision, made by scripts/make_template_revision.py (listed in commands.txt).
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from py_tbparse import cli  # noqa: E402

DEMO = "docs/demo/coffee-shop.twb"
FILTERING = "tests/fixtures/public/filtering.twb"
LIB_SOURCE = "tests/fixtures/library/source.twb"
LIB_TARGET = "tests/fixtures/library/target.twb"
PALETTES = "tests/fixtures/style/palettes.twb"
FORMAT_STYLE = "tests/fixtures/style/format.style.json"
FORMAT_BARE = "tests/fixtures/style/format-bare.twb"
FORMAT_TARGET = "tests/fixtures/style/format-target.twb"
FORMAT_BOILERPLATE = "tests/fixtures/style/format-boilerplate.twb"
FORMAT_SHEET_HEADER = "tests/fixtures/style/format-sheet-header.twb"
FORMAT_TITLES_SOURCE = "tests/fixtures/style/format-titles-source.twb"
FORMAT_TITLES_TARGET = "tests/fixtures/style/format-titles-target.twb"
RAMPS_CHECK = "tests/fixtures/style/ramps-check.twb"
RAMPS_REVERSE = "tests/fixtures/style/ramps-check-reverse.twb"
RAMPS_STEPS = "tests/fixtures/style/ramps-check-steps.twb"


INPUTS = (DEMO, FILTERING, LIB_SOURCE, LIB_TARGET, PALETTES, FORMAT_STYLE, FORMAT_BARE, FORMAT_TARGET,
          FORMAT_BOILERPLATE, FORMAT_SHEET_HEADER, FORMAT_TITLES_SOURCE, FORMAT_TITLES_TARGET,
          RAMPS_CHECK, RAMPS_REVERSE, RAMPS_STEPS)


def steps(out: Path) -> list[tuple[str, list[str]]]:
    """(output file, py-tbparse arguments) in the order the checklist uses. Paths in the arguments are relative to
    the repository root for the inputs and `out` for the outputs."""
    o = str
    (DEMO, FILTERING, LIB_SOURCE, LIB_TARGET, PALETTES, STYLE, BARE, TARGET,
     BOILER, SHEET_HEADER, TITLES_SOURCE, TITLES_TARGET, RAMPS, RAMPS_REV, RAMPS_STP) = (str(ROOT / p) for p in INPUTS)
    return [
        ("10-rename.twb", ["rename", DEMO, "--all", "--write-workbook", o(out / "10-rename.twb")]),
        ("11-prune.twb", ["prune", DEMO, "--sheets", "--write", "-o", o(out / "11-prune.twb")]),
        ("12-slice.twb", ["slice", DEMO, "-d", "Weekly Overview", "--write", "-o", o(out / "12-slice.twb")]),
        ("13-sanitize.twb", ["sanitize", FILTERING, o(out / "13-sanitize.twb"), "--placeholders"]),
        ("14-sanitize-fake-data.twbx", ["sanitize", FILTERING, o(out / "14-sanitize-fake-data.twbx"), "--fake-data"]),
        ("20-sheet-copy.twb", ["sheet", "copy", FILTERING, "--sheets", "Sheet 1", "--to", FILTERING,
                               "--on-clash", "rename", "--write", "-o", o(out / "20-sheet-copy.twb")]),
        ("21-dashboard-copy.twb", ["dashboard", "copy", FILTERING, "--dashboards", "setTest", "--to", FILTERING,
                                   "--on-clash", "rename", "--write", "-o", o(out / "21-dashboard-copy.twb")]),
        ("22-scaffold.scaffold.json", ["scaffold", "make", FILTERING, "-o", o(out / "22-scaffold.scaffold.json")]),
        ("22-scaffold.twb", ["scaffold", "apply", FILTERING, o(out / "22-scaffold.scaffold.json"),
                             "--name", "Scaffold Check", "--sheets", "Sheet 2,Sheet 1", "--write",
                             "-o", o(out / "22-scaffold.twb")]),
        ("30-library.json", ["library", "export", LIB_SOURCE, "-o", o(out / "30-library.json")]),
        ("30-library.twb", ["library", "import", LIB_TARGET, o(out / "30-library.json"), "--on-clash", "rename",
                            "--write", "-o", o(out / "30-library.twb")]),
        ("40-palettes.twb", ["style", "import", PALETTES, DEMO, "--write", "-o", o(out / "40-palettes.twb")]),
        ("41-Preferences_new.tps", ["style", "export", PALETTES, "-o", o(out / "41-Preferences_new.tps")]),
        ("42-fonts.twb", ["style", "apply", STYLE, BARE, "--scope", "workbook", "--write", "-o", o(out / "42-fonts.twb")]),
        ("43-dashboard-roles.twb", ["style", "apply", STYLE, BARE, "--scope", "dashboards", "--write",
                                    "-o", o(out / "43-dashboard-roles.twb")]),
        ("45-sheet-formats.twb", ["style", "apply", STYLE, BARE, "--scope", "sheets", "--write",
                                  "-o", o(out / "45-sheet-formats.twb")]),
        ("44-fonts-keep.twb", ["style", "apply", STYLE, TARGET, "--scope", "workbook", "--write",
                               "-o", o(out / "44-fonts-keep.twb")]),
        ("44-fonts-force.twb", ["style", "apply", STYLE, TARGET, "--scope", "workbook", "--force", "--write",
                                "-o", o(out / "44-fonts-force.twb")]),
        ("47-boilerplate-keep.twb", ["style", "apply", STYLE, BOILER, "--scope", "dashboards", "--write",
                                     "-o", o(out / "47-boilerplate-keep.twb")]),
        ("47-boilerplate-force.twb", ["style", "apply", STYLE, BOILER, "--scope", "dashboards", "--force", "--write",
                                      "-o", o(out / "47-boilerplate-force.twb")]),
        ("48-sheets-keep.twb", ["style", "apply", STYLE, SHEET_HEADER, "--scope", "sheets", "--write",
                                "-o", o(out / "48-sheets-keep.twb")]),
        ("48-sheets-force.twb", ["style", "apply", STYLE, SHEET_HEADER, "--scope", "sheets", "--force", "--write",
                                 "-o", o(out / "48-sheets-force.twb")]),
        ("49-titles.style.json", ["style", "extract", TITLES_SOURCE, "--scope", "titles", "--no-palettes",
                                  "-o", o(out / "49-titles.style.json")]),
        ("49-title-runs.twb", ["style", "apply", o(out / "49-titles.style.json"), TITLES_TARGET, "--scope", "titles",
                               "--write", "-o", o(out / "49-title-runs.twb")]),
        ("63-ramps-into-itself.twb", ["style", "import", RAMPS, RAMPS, "--include-inline", "--write",
                                      "-o", o(out / "63-ramps-into-itself.twb")]),
        ("64-ramps.tps", ["style", "export", RAMPS, "--include-inline", "-o", o(out / "64-ramps.tps")]),
        ("65-ramps-reverse.twb", ["style", "import", RAMPS_REV, RAMPS_REV, "--include-inline", "--write",
                                  "-o", o(out / "65-ramps-reverse.twb")]),
        ("66-ramps-steps.twb", ["style", "import", RAMPS_STP, RAMPS_STP, "--include-inline", "--write",
                                "-o", o(out / "66-ramps-steps.twb")]),
    ]


def template_steps(out: Path) -> list[tuple[str, list[str]]]:
    """The template files that need the pack's template (templates/_work/template.twbx) and its sample data."""
    t = out / "templates"
    data = t / "data"
    new_template = t / "_work" / "template-rev2.twbx"
    return [
        ("templates/56-template-update.twbx", ["template", "update", o_(new_template), o_(t / "2-template-on-csv.twbx"),
                                               "--old", o_(t / "_work" / "template.twbx"), "--write",
                                               o_(t / "56-template-update.twbx")]),
        ("templates/57-apply-folder/", ["template", "apply-folder", o_(t / "_work" / "template.twbx"), o_(data),
                                        "-o", o_(t / "57-apply-folder")]),
    ]


def _rel(arg: str, out: Path) -> str:
    """An argument as commands.txt shows it: forward slashes, `OUT` for the pack folder, repo-relative inputs."""
    return arg.replace("\\", "/").replace(out.as_posix(), "OUT").replace(ROOT.as_posix() + "/", "")


def o_(path: Path) -> str:
    return str(path)


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return int(code or 0), buf.getvalue().strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Make every kind of output to open in Tableau by hand.")
    ap.add_argument("out_dir", help="a new or empty folder")
    args = ap.parse_args(argv)

    out = Path(args.out_dir).resolve()
    if out.exists() and any(out.iterdir()):
        print(f"{out} is not empty; give a new folder", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)

    shutil.copy(ROOT / DEMO, out / "00-demo-original.twb")
    shutil.copy(ROOT / FILTERING, out / "00-filtering-original.twb")
    rows: list[tuple[str, str]] = [("00-demo-original.twb", "baseline"), ("00-filtering-original.twb", "baseline")]
    commands: list[str] = []
    failed = 0

    def go(name: str, argv: list[str]) -> None:
        nonlocal failed
        code, text = run(argv)
        line = "py-tbparse " + " ".join(f'"{a}"' if " " in a else a for a in argv)
        # forward slashes everywhere, so commands.txt reads the same on Windows
        line = line.replace("\\", "/").replace(out.as_posix(), "OUT").replace(ROOT.as_posix() + "/", "")
        commands.append(line)
        status = "ok" if code == 0 else f"EXIT {code}"
        if code:
            failed += 1
        print(f"{status:8} {name}" + (f"\n         {text.splitlines()[-1]}" if code and text else ""))
        if not name.endswith((".json", "/")):
            rows.append((name, status))

    for name, argv in steps(out):
        go(name, argv)

    import make_verification_pack

    report = io.StringIO()
    with contextlib.redirect_stdout(report):
        code = make_verification_pack.main([str(out / "templates")])
    (out / "templates" / "report.txt").write_text(report.getvalue(), encoding="utf-8")
    if code:
        print(f"template pack failed (exit {code})", file=sys.stderr)
        return 1
    for template_file in sorted((out / "templates").glob("[0-5]-*")):
        rows.append((f"templates/{template_file.name}", "ok"))
    commands.append(f"python scripts/make_verification_pack.py OUT/templates   # templates/0-5")

    import make_template_revision

    work = out / "templates" / "_work"
    revision = [str(ROOT / FILTERING), str(work / "template.twbx"), str(work / "template-rev2.twbx")]
    if make_template_revision.main(revision):
        print("template revision failed", file=sys.stderr)
        return 1
    commands.append("python scripts/make_template_revision.py " + " ".join(
        f'"{a}"' if " " in a else a for a in (_rel(a, out) for a in revision)) + "   # template-rev2 for file 56")
    for name, argv in template_steps(out):
        go(name, argv)

    for made in sorted((out / "templates" / "57-apply-folder").glob("*.twbx")):
        rows.append((f"templates/57-apply-folder/{made.name}", "ok"))

    (out / "commands.txt").write_text("\n".join(commands) + "\n", encoding="utf-8")
    with open(out / "results.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["file", "made", "opens (yes / with a message / no)", "what you saw"])
        for name, status in rows:
            writer.writerow([name, status, "", ""])
    print(f"\nPack in {out} ({len(rows)} files, {failed} failed to be made).")
    print("Open each one in Tableau Desktop and follow docs/tableau-check.md; write what you see in results.csv.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
