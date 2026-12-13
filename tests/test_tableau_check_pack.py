"""scripts/make_tableau_check_pack.py: every kind of output in one folder, for the manual Tableau check
(docs/tableau-check.md). Nothing here opens Tableau; it checks that the pack is made and is not worse than its
inputs by the same schema and reference checks the writers' own tests use."""

import csv
import runpy
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from schema_check import new_schema_errors

from py_tbparse import TwbParser
from py_tbparse.verify import validate_workbook

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "docs" / "demo" / "coffee-shop.twb"
FILTERING = ROOT / "tests" / "fixtures" / "public" / "filtering.twb"
LIB_TARGET = ROOT / "tests" / "fixtures" / "library" / "target.twb"
FORMAT_BARE = ROOT / "tests" / "fixtures" / "style" / "format-bare.twb"
FORMAT_TARGET = ROOT / "tests" / "fixtures" / "style" / "format-target.twb"
FORMAT_BOILERPLATE = ROOT / "tests" / "fixtures" / "style" / "format-boilerplate.twb"
FORMAT_SHEET_HEADER = ROOT / "tests" / "fixtures" / "style" / "format-sheet-header.twb"
FORMAT_TITLES_TARGET = ROOT / "tests" / "fixtures" / "style" / "format-titles-target.twb"
RAMPS = ROOT / "tests" / "fixtures" / "style" / "ramps-check.twb"
RAMPS_REVERSE = ROOT / "tests" / "fixtures" / "style" / "ramps-check-reverse.twb"
RAMPS_STEPS = ROOT / "tests" / "fixtures" / "style" / "ramps-check-steps.twb"

# made file -> the workbook it was made from
SOURCES = {
    "10-rename.twb": DEMO, "11-prune.twb": DEMO, "12-slice.twb": DEMO, "40-palettes.twb": DEMO,
    "13-sanitize.twb": FILTERING, "20-sheet-copy.twb": FILTERING, "21-dashboard-copy.twb": FILTERING,
    "22-scaffold.twb": FILTERING, "30-library.twb": LIB_TARGET,
    "42-fonts.twb": FORMAT_BARE, "43-dashboard-roles.twb": FORMAT_BARE, "45-sheet-formats.twb": FORMAT_BARE, "44-fonts-keep.twb": FORMAT_TARGET, "44-fonts-force.twb": FORMAT_TARGET,
    "47-boilerplate-keep.twb": FORMAT_BOILERPLATE, "47-boilerplate-force.twb": FORMAT_BOILERPLATE,
    "48-sheets-keep.twb": FORMAT_SHEET_HEADER, "48-sheets-force.twb": FORMAT_SHEET_HEADER,
    "49-title-runs.twb": FORMAT_TITLES_TARGET,
    "53-ramps-into-itself.twb": RAMPS, "55-ramps-reverse.twb": RAMPS_REVERSE, "56-ramps-steps.twb": RAMPS_STEPS,
}


def _new_findings(original: Path, produced: Path):
    def keys(path):
        df = validate_workbook(str(path))
        return set(zip(df["check"], df["datasource"], df["detail"]))

    return keys(produced) - keys(original)


def test_pack_is_made_listed_and_not_worse_than_its_inputs(tmp_path, capsys):
    pack = runpy.run_path(str(ROOT / "scripts" / "make_tableau_check_pack.py"))
    out = tmp_path / "pack"
    assert pack["main"]([str(out)]) == 0
    assert "0 failed" in capsys.readouterr().out

    for made, source in SOURCES.items():
        path = out / made
        assert path.is_file(), made
        if made != "13-sanitize.twb":
            # sanitize drops <thumbnails> on purpose; the published schema then wants one of its trailing
            # children ("Missing child element(s)" on /workbook). The pack lists it for Tableau to judge.
            assert new_schema_errors(str(source), str(path)) == [], made
        assert _new_findings(source, path) == set(), made
    assert (out / "14-sanitize-fake-data.twbx").is_file()
    assert (out / "54-ramps.tps").read_text(encoding="utf-8").lstrip().startswith("<")
    assert (out / "41-Preferences_new.tps").read_text(encoding="utf-8").lstrip().startswith("<")
    TwbParser(str(out / "14-sanitize-fake-data.twbx"))

    listed = [row[0] for row in list(csv.reader(open(out / "results.csv", encoding="utf-8")))[1:]]
    assert len(listed) == len(set(listed))
    for name in listed:
        assert (out / name).is_file(), name
    assert {"10-rename.twb", "22-scaffold.twb", "30-library.twb", "41-Preferences_new.tps",
            "templates/2-template-on-csv.twbx", "templates/56-template-update.twbx"} <= set(listed)
    assert not any(name.endswith(".json") for name in listed)
    commands = (out / "commands.txt").read_text(encoding="utf-8")
    assert "OUT/10-rename.twb" in commands

    # file 56 needs template-rev2.twbx: the line that makes it is listed, before the line that uses it, and it runs
    lines = commands.splitlines()
    make = next(i for i, ln in enumerate(lines) if ln.startswith("python scripts/make_template_revision.py"))
    use = next(i for i, ln in enumerate(lines) if "template update" in ln or ln.startswith("py-tbparse template update"))
    assert make < use and "OUT/templates/_work/template-rev2.twbx" in lines[make]
    args = shlex.split(lines[make].split("   #")[0])[2:]
    args = [str(out / a[4:]) if a.startswith("OUT/") else str(ROOT / a) for a in args]
    args[2] = str(tmp_path / "again-rev2.twbx")                  # the pack's own rev2 exists and is never overwritten
    helper = runpy.run_path(str(ROOT / "scripts" / "make_template_revision.py"))
    assert helper["main"](args) == 0 and Path(args[2]).is_file()

    assert pack["main"]([str(out)]) == 2                       # never writes into a folder with files
