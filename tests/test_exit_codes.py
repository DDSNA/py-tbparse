"""Guard for the exit-code table in docs/cli.md (issue #127).

Every row of the table has at least one case here that runs a cheap failure or success path and checks that the
code it really returns is listed in that row (not "not used"). A code that changes without the table, or a row
without a case, fails. The table is the contract; 0.6.0 moves the commands to one scheme and this file follows each move."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from py_tbparse import cli
from test_dashboardcopy import source_text as dash_source, target_text as dash_target, write as dash_write

HERE = Path(__file__).parent
WENJIE = str(HERE / "fixtures" / "test_for_wenjie.twb")
TEMPLATE = str(HERE / "fixtures" / "templates" / "filtering.v1.template.twbx")
LIB = HERE / "fixtures" / "library"
STYLE = HERE / "fixtures" / "style"


def table_rows():
    text = (HERE.parent / "docs" / "cli.md").read_text(encoding="utf-8")
    section = text.split("\n## Exit codes\n", 1)[1].split("\n## ", 1)[0]
    rows = {}
    for line in section.splitlines():
        if line.startswith("|") and not line.startswith("| ---") and not line.startswith("| Command"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
            assert len(cells) == 9, line
            rows[cells[0]] = cells[1:]
    return rows


ROWS = table_rows()


def code_of(argv):
    try:
        return cli.main([str(a) for a in argv])
    except SystemExit as e:          # argparse: usage errors and --help
        return e.code


def row(prefix):
    found = [k for k in ROWS if k.startswith(f"`{prefix}")]
    assert len(found) == 1, (prefix, found)
    return found[0]


def crash_after(monkeypatch, name):
    real = getattr(cli, name)

    def crashing(*a, **k):
        df = real(*a, **k)
        df.attrs["crashed"] = ["X001"]
        df.attrs["tracebacks"] = {"X001": "Traceback (made up)"}
        return df

    monkeypatch.setattr(cli, name, crashing)


def cases(tmp_path, monkeypatch):
    """(row prefix, argv, expected code); built lazily because some need files."""
    missing = str(tmp_path / "missing.twb")
    exists = tmp_path / "exists.twb"
    exists.write_text("x")
    lib_json = tmp_path / "k.library.json"
    cli.main(["library", "export", str(LIB / "source.twb"), "-o", str(lib_json)])
    # library import with entries that fail: remove a column the entries need
    from lxml import etree
    doc = etree.parse(str(LIB / "target.twb"))
    for rec in doc.xpath("//metadata-record[local-name='[Profit]']"):
        rec.getparent().remove(rec)
    lib_target = tmp_path / "lt.twb"
    doc.write(str(lib_target), encoding="utf-8", xml_declaration=True)
    two = dash_source().replace("</dashboards>", "<dashboard name='Lone'><zones><zone id='1' name='Nope'/></zones>"
                                "</dashboard></dashboards>")
    dsrc = dash_write(tmp_path, two, "two.twb")
    ddst = dash_write(tmp_path, dash_target(), "dst.twb")
    sanitized = tmp_path / "san.twb"
    (tmp_path / "notjson.style.json").write_text("{not json")
    return [
        ("WORKBOOK [TABLE]", [WENJIE, "overview"], 0),
        ("WORKBOOK [TABLE]", [missing], 4),
        ("WORKBOOK [TABLE]", [WENJIE, "nope"], 2),
        ("WORKBOOK validate", [WENJIE, "validate"], 0),
        ("WORKBOOK validate", [missing, "validate"], 4),
        ("diff A B", ["diff", WENJIE, WENJIE], 0),
        ("diff A B", ["diff", WENJIE, missing], 4),
        ("diff A B", ["diff", WENJIE], 2),
        ("diff-xml A B", ["diff-xml", WENJIE, WENJIE], 0),
        ("diff-xml A B", ["diff-xml", WENJIE, TEMPLATE], 1),
        ("diff-xml A B", ["diff-xml", WENJIE, missing], 4),
        ("diff-xml A B", ["diff-xml", WENJIE, WENJIE, "-o", WENJIE], 5),
        ("diff-xml A B", ["diff-xml", WENJIE], 2),
        ("batch DIR", ["batch", str(HERE / "fixtures"), "overview"], 0),
        ("batch DIR", ["batch", missing], 4),
        ("batch DIR", ["batch"], 2),
        ("rename WORKBOOK", ["rename", WENJIE], 0),
        ("rename WORKBOOK", ["rename", missing], 4),
        ("rename WORKBOOK", ["rename", WENJIE, "--cutoff", "2"], 2),
        ("rename WORKBOOK", ["rename", WENJIE, "--write-workbook", str(exists)], 5),
        ("rename WORKBOOK", ["rename", WENJIE, "--missing"], 2),
        ("audit WORKBOOK", ["audit", WENJIE, "--fail-on", "never"], 0),
        ("audit WORKBOOK", ["audit", WENJIE, "--fail-on", "info"], 1),
        ("audit WORKBOOK", ["audit", missing], 4),
        ("audit WORKBOOK", ["audit", WENJIE, "--only", "Z999"], 2),
        ("audit WORKBOOK", ["audit", WENJIE, "--only", " "], 2),
        ("template check TEMPLATE", ["template", "check", TEMPLATE], 0),
        ("template check TEMPLATE", ["template", "check", TEMPLATE, "--fail-on", "info"], 1),
        ("template check TEMPLATE", ["template", "check", WENJIE], 4),
        ("template check TEMPLATE", ["template", "check", TEMPLATE, "--only", " "], 2),
        ("template drift TEMPLATE FILES", ["template", "drift", TEMPLATE, missing], 4),
        ("template drift TEMPLATE FILES", ["template", "drift", TEMPLATE, missing, "--only", " "], 2),
        ("template make", ["template", "show", TEMPLATE], 0),
        ("template make", ["template", "show", missing], 4),
        ("template make", ["template", "target-make", "--class", "postgres", "--server", "s", "--dbname", "d",
                           "--column", "a:int", "-o", str(tmp_path / "t.target.json")], 2),
        ("template apply-folder TEMPLATE DIR", ["template", "apply-folder", TEMPLATE, str(tmp_path),
                                               "-o", str(tmp_path / "o")], 0),
        ("template apply-folder TEMPLATE DIR", ["template", "apply-folder", TEMPLATE, missing], 4),
        ("library export", ["library", "show", str(lib_json)], 0),
        ("library export", ["library", "show", str(tmp_path / "none.json")], 4),
        ("library import", ["library", "import", str(LIB / "target.twb"), str(lib_json), "--write",
                            "-o", str(tmp_path / "lc.twb")], 5),
        ("library import", ["library", "import", str(LIB / "target.twb"), str(lib_json)], 1),   # dry run, same clash
        ("library import", ["library", "import", str(lib_target), str(lib_json), "--on-clash", "rename",
                            "--write", "-o", str(tmp_path / "lo.twb")], 7),
        ("style show", ["style", "show", str(STYLE / "Preferences.tps")], 0),
        ("style check FILE", ["style", "check", str(STYLE / "Preferences.tps")], 0),
        ("style check FILE", ["style", "check", str(STYLE / "bad.tps")], 1),                  # readable XML, a bad palette in it
        ("style check FILE", ["style", "check", str(STYLE / "bad-format.style.json")], 1),    # parses, breaks the schema
        ("style check FILE", ["style", "check", str(tmp_path / "none.style.json")], 4),
        ("style check FILE", ["style", "check", str(tmp_path / "notjson.style.json")], 4),
        ("style check FILE", ["style", "check", WENJIE], 2),
        ("style export", ["style", "export", str(STYLE / "bad.tps"), "-o", str(tmp_path / "b.tps")], 7),
        ("style export", ["style", "show", missing], 4),
        ("style apply", ["style", "apply", str(STYLE / "format.style.json"), str(STYLE / "format-bare.twb"), "--scope", "workbook"], 0),
        ("style apply", ["style", "apply", str(STYLE / "format.style.json"), missing], 4),
        ("scaffold make", ["scaffold", "make", WENJIE, "-d", "nope", "-o", str(tmp_path / "s.json")], 4),
        ("scaffold make", ["scaffold", "make", WENJIE, "-d", "nope", "--bogus"], 2),
        ("scaffold make", ["scaffold", "make", dsrc, "-d", "Dash", "-o", str(exists)], 5),
        ("sanitize IN OUT", ["sanitize", WENJIE, str(sanitized)], 0),
        ("sanitize IN OUT", ["sanitize", WENJIE, str(sanitized)], 5),       # now it exists
        ("sanitize IN OUT", ["sanitize", WENJIE, WENJIE, "--overwrite"], 5),   # the input
        ("sanitize IN OUT", ["sanitize", missing, str(tmp_path / "s2.twb")], 4),
        ("sanitize IN OUT", ["sanitize", WENJIE, str(tmp_path / "s3.twb"), "--keep", "nope"], 2),
        ("sanitize IN OUT", ["sanitize", WENJIE, str(tmp_path / "x.csv")], 2),
        ("prune WORKBOOK", ["prune", WENJIE], 0),
        ("prune WORKBOOK", ["prune", missing], 4),
        ("prune WORKBOOK", ["prune", WENJIE, "--write", "-o", str(exists)], 5),
        ("prune WORKBOOK", ["prune", WENJIE, "--write", "-o", str(tmp_path / "p.csv")], 2),
        ("slice WORKBOOK", ["slice", WENJIE, "-d", "nope"], 4),
        ("slice WORKBOOK", ["slice", WENJIE, "-d", "nope", "--write"], 2),
        ("sheet copy SRC", ["sheet", "copy", WENJIE, "--sheets", "nope", "--to", WENJIE], 4),
        ("dashboard copy SRC", ["dashboard", "copy", dsrc, "--dashboards", "Nope", "--to", ddst], 4),
        ("dashboard copy SRC", ["dashboard", "copy", dsrc, "--dashboards", "Dash,Lone", "--to", ddst,
                                "--write", "-o", str(tmp_path / "dc.twb")], 7),
        ("docs WORKBOOK", ["docs", WENJIE], 0),
        ("docs WORKBOOK", ["docs", missing], 4),
        ("docs WORKBOOK", ["docs", WENJIE, "-o", WENJIE], 5),
        ("docs WORKBOOK", ["docs", WENJIE, "--nope"], 2),
        ("lineage WORKBOOK", ["lineage", WENJIE], 0),
        ("lineage WORKBOOK", ["lineage", missing], 4),
        ("lineage WORKBOOK", ["lineage", WENJIE, "-o", WENJIE], 5),
        ("lineage WORKBOOK", ["lineage", WENJIE, "--live"], 2),
    ]


def test_every_documented_case_returns_a_code_the_table_lists(tmp_path, monkeypatch, capsys):
    for prefix, argv, expected in cases(tmp_path, monkeypatch):
        got = code_of(argv)
        capsys.readouterr()
        assert got == expected, f"{argv[:3]}: returned {got}, expected {expected}"
        cell = ROWS[row(prefix)][expected]
        assert not cell.lower().startswith("not used"), f"{argv[:3]}: code {expected} is 'not used' in the table"


def test_rule_crash_is_3_where_the_table_says_so(monkeypatch, capsys):
    crash_after(monkeypatch, "audit")
    assert code_of(["audit", WENJIE, "--fail-on", "never"]) == 3
    assert not ROWS[row("audit WORKBOOK")][3].lower().startswith("not used")
    monkeypatch.undo()
    crash_after(monkeypatch, "check_template")
    assert code_of(["template", "check", TEMPLATE]) == 3
    assert not ROWS[row("template check TEMPLATE")][3].lower().startswith("not used")


def test_validate_broken_relationship_is_6(monkeypatch, capsys):
    from py_tbparse import TwbParser
    monkeypatch.setattr(TwbParser, "validate", lambda self: {"ok": False, "issues": {}})
    assert code_of([WENJIE, "validate"]) == 6
    assert code_of([WENJIE, "validate", "--format", "junit"]) == 6
    assert not ROWS[row("WORKBOOK validate")][6].lower().startswith("not used")


def test_diff_xml_output_that_is_an_input_leaves_it_unchanged(tmp_path):
    before = Path(WENJIE).read_bytes()
    assert code_of(["diff-xml", WENJIE, WENJIE, "-o", WENJIE]) == 5
    assert Path(WENJIE).read_bytes() == before


def test_fail_on_never_keeps_finding_0_and_crash_3(monkeypatch, capsys):
    assert code_of(["audit", WENJIE, "--fail-on", "never"]) == 0
    crash_after(monkeypatch, "audit")
    assert code_of(["audit", WENJIE, "--fail-on", "never"]) == 3


def test_sheet_copy_partial_refusal_is_7(tmp_path, capsys):
    from test_sheetcopy import SHEET, DS, workbook, target_text, write
    two = workbook().replace("</worksheets>", SHEET.replace("Sheet 1", "Sheet 2").replace(
        "<rows>", f"<rows>[{DS}].[sum:Ghost:qk]") + "</worksheets>")
    s = write(tmp_path, two, "two.twb")
    d = write(tmp_path, target_text(), "d.twb")
    assert code_of(["sheet", "copy", s, "--sheets", "Sheet 1,Sheet 2", "--to", d, "--write",
                    "-o", str(tmp_path / "p.twb")]) == 7
    assert not ROWS[row("sheet copy SRC")][7].lower().startswith("not used")


def test_style_apply_partial_is_7(tmp_path):
    from lxml import etree
    tree = etree.parse(str(STYLE / "format-bare.twb"))
    for z in tree.xpath("//dashboard//zone[@type-v2='title']"):      # a dashboard without a title zone: no target
        z.getparent().remove(z)
    wb = tmp_path / "no-title.twb"
    wb.write_bytes(etree.tostring(tree, xml_declaration=True, encoding="utf-8"))
    out = tmp_path / "o.twb"
    assert code_of(["style", "apply", str(STYLE / "format.style.json"), str(wb), "--scope", "workbook,dashboards,sheets", "--write",
                    "-o", str(out)]) == 7
    assert out.exists() and not ROWS[row("style apply")][7].lower().startswith("not used")


def test_template_style_codes_are_listed_in_the_table(tmp_path, capsys):
    """`template make --with-style` and `template apply --style` (0, 1, 2, 4, 5, 7) and `apply-folder --style` (7)."""
    from lxml import etree
    from py_tbparse import load_template
    import csv as _csv

    style = str(STYLE / "format.style.json")
    tpl = tmp_path / "t.twbx"
    assert code_of(["template", "make", str(STYLE / "format-target.twb"), "--with-style", style, "-o", str(tpl)]) == 0
    entry = next(e for e in load_template(str(tpl)).manifest["datasources"] if e["fields"])
    data = tmp_path / "d.csv"
    with open(data, "w", newline="", encoding="utf-8") as fh:
        _csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
    base = ["template", "apply", str(tpl), "--data", str(data), "--allow-missing"]
    tree = etree.parse(str(STYLE / "format-bare.twb"))
    for z in tree.xpath("//dashboard//zone[@type-v2='title']"):
        z.getparent().remove(z)
    notitle = tmp_path / "nt.twb"
    notitle.write_bytes(etree.tostring(tree, xml_declaration=True, encoding="utf-8"))
    nt = tmp_path / "nt.twbx"
    cli.main(["template", "make", str(notitle), "-o", str(nt)])
    nt_entry = next(e for e in load_template(str(nt)).manifest["datasources"] if e["fields"])
    nt_data = tmp_path / "nd.csv"
    with open(nt_data, "w", newline="", encoding="utf-8") as fh:
        _csv.writer(fh).writerow([f["remote"] for f in nt_entry["fields"]])
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "a.csv").write_bytes(data.read_bytes())
    cases_ = [
        ("template make", base + ["--style", style], 0),
        ("template make", base + ["--style", style, "--style-on-clash", "fail"], 1),
        ("template make", base + ["--style", style, "--style-force", "--style-on-clash", "fail"], 2),
        ("template make", base + ["--style", str(tmp_path / "none.style.json")], 4),
        ("template make", base + ["--style", style, "--style-on-clash", "fail", "--write", str(tmp_path / "f.twbx")], 5),
        ("template make", ["template", "apply", str(nt), "--data", str(nt_data), "--allow-missing", "--style", style,
                           "--style-scope", "workbook,dashboards,sheets", "--write", str(tmp_path / "p.twbx")], 7),
        ("template apply-folder TEMPLATE DIR", ["template", "apply-folder", str(tpl), str(folder), "-o", str(tmp_path / "of"),
                                                "--min-mapped", "0", "--style", style, "--style-on-clash", "fail"], 7),
        ("template apply-folder TEMPLATE DIR", ["template", "apply-folder", str(tpl), str(folder), "--style-force"], 2),
    ]
    for prefix, argv, expected in cases_:
        got = code_of(argv)
        capsys.readouterr()
        assert got == expected, f"{argv[:3]}: returned {got}, expected {expected}"
        assert not ROWS[row(prefix)][expected].lower().startswith("not used"), (argv[:3], expected)


def test_every_row_has_a_case(tmp_path, monkeypatch):
    covered = {p for p, _, _ in cases(tmp_path, monkeypatch)}
    covered |= {"WORKBOOK validate", "sheet copy SRC", "audit WORKBOOK", "template check TEMPLATE"}
    uncovered = [k for k in ROWS if not any(k.startswith(f"`{p}") for p in covered)]
    # precommit is a wrapper with its own tests (test_pre_push_hook / precommit)
    assert [k for k in uncovered if "precommit" not in k] == [], uncovered


def test_table_cells_are_plain_text_of_nine_columns():
    assert len(ROWS) >= 20
    for key, cells in ROWS.items():
        assert len(cells) == 8, key


# ---- central handling in cli.main (WP4): one place maps an escaped exception to its code ----

@pytest.mark.parametrize("target", ["overview", "diff", "batch"])
def test_unexpected_exception_is_crash(target, monkeypatch, capsys, tmp_path):
    def boom(*a, **k):
        raise RuntimeError("boom")

    if target == "overview":
        monkeypatch.setitem(cli.TABLE_SPECS, "overview", boom)
        argv = [WENJIE, "overview"]
    elif target == "diff":
        monkeypatch.setattr(cli, "diff_workbooks", boom)
        argv = ["diff", WENJIE, WENJIE]
    else:
        monkeypatch.setattr(cli, "scan_folder", boom)
        argv = ["batch", str(tmp_path)]
    assert code_of(argv) == 3
    err = capsys.readouterr().err
    assert "internal error: RuntimeError: boom" in err and "Traceback" in err


def test_closed_pipe_is_exit_0_and_prints_nothing(monkeypatch, capsys):
    def closed(*a, **k):
        raise BrokenPipeError(32, "Broken pipe")

    monkeypatch.setitem(cli.TABLE_SPECS, "overview", closed)
    assert code_of([WENJIE, "overview"]) == 0
    assert capsys.readouterr().err == ""


class _ClosedPipe:
    """A stdout whose reader went away: every write and flush fails with EPIPE."""
    def write(self, text):
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self):
        raise BrokenPipeError(32, "Broken pipe")

    def fileno(self):
        raise OSError("no descriptor")


COFFEE = str(HERE / "fixtures" / "usage" / "coffee-shop-tables.twb")


@pytest.mark.parametrize("argv,expected", [
    (["audit", COFFEE], 1),                      # findings: still 1 under `| head -1`
    ([WENJIE, "overview"], 0),                   # nothing to report: 0
    ([WENJIE, "overview", "-o", WENJIE], 5),     # refusal: still 5 (nothing is printed, but the result stands)
    (["audit", str(HERE / "no-such.twb")], 4),   # unusable input: still 4
])
def test_closed_pipe_keeps_the_commands_real_exit_code(monkeypatch, capsys, argv, expected):
    err = capsys.readouterr()
    monkeypatch.setattr(sys, "stdout", _ClosedPipe())
    assert code_of(argv) == expected
    assert capsys.readouterr().err.count("Traceback") == 0


def test_ctrl_c_is_130_without_traceback(monkeypatch, capsys):
    def interrupted(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setitem(cli.TABLE_SPECS, "overview", interrupted)
    assert code_of([WENJIE, "overview"]) == 130
    assert "Traceback" not in capsys.readouterr().err


def test_usage_and_help_pass_through_the_handler(capsys):
    assert code_of([WENJIE, "overview", "--nope"]) == 2
    assert code_of(["--help"]) == 0


def test_output_refusal_is_5_and_unwritable_output_is_4(tmp_path, capsys):
    out = tmp_path / "there.csv"
    out.write_text("keep")
    assert code_of([WENJIE, "overview", "-o", out]) == 5
    assert code_of([WENJIE, "overview", "-o", tmp_path / "no" / "such" / "x.csv"]) == 4
    err = capsys.readouterr().err
    assert "Traceback" not in err and out.read_text() == "keep"


def test_malformed_workbook_is_bad_input(tmp_path, capsys):
    bad = tmp_path / "bad.twb"
    bad.write_text("<workbook")
    assert code_of([bad, "overview"]) == 4
    err = capsys.readouterr().err
    assert err.startswith("error:") and "Traceback" not in err
    assert code_of(["docs", bad]) == 4 and code_of(["diff", bad, WENJIE]) == 4
    txt = tmp_path / "x.txt"
    txt.write_text("hello")
    assert code_of([txt, "overview"]) == 4


# ---- real processes: what the shell sees (flush at shutdown is where mock-based tests cannot look) ----

def _run_cli(argv, **kw):
    import os
    import subprocess
    import sys as _sys
    env = dict(os.environ, PYTHONPATH=str(HERE.parent) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    return subprocess.Popen([_sys.executable, "-m", "py_tbparse.cli", *map(str, argv)], env=env,
                            stderr=subprocess.PIPE, **kw)


@pytest.mark.parametrize("argv", [
    [WENJIE, "fields"],
    [WENJIE, "fields", "-f", "json"],
    ["batch", str(HERE / "fixtures")],
], ids=["table", "json", "batch"])
def test_real_closed_pipe_exits_0_and_prints_nothing(argv):
    import subprocess
    p = _run_cli(argv, stdout=subprocess.PIPE)
    p.stdout.read(10)
    p.stdout.close()
    err = p.stderr.read()
    p.stderr.close()
    assert p.wait(timeout=60) == 0
    assert err == b""


@pytest.fixture(scope="module")
def many_findings(tmp_path_factory):
    """A generated workbook whose audit prints far more than a pipe buffer holds (and exits 1)."""
    src = Path(COFFEE).read_text(encoding="utf-8")
    cols = "".join(f"<column name='[Unused {i}]' caption='Unused {i}' datatype='real' role='measure'>"
                   f"<calculation class='tableau' formula='[Missing {i}] + 1' /></column>\n" for i in range(1500))
    i = src.index("<datasource name='coffee'")
    j = src.index(">", i) + 1
    out = tmp_path_factory.mktemp("pipes") / "many.twb"
    out.write_text(src[:j] + "\n" + cols + src[j:], encoding="utf-8")
    return str(out)


def _pipe_cases(many):
    return [(["audit", many], 1), ([WENJIE, "overview", "-o", WENJIE], 5), (["audit", str(HERE / "no-such.twb")], 4)]


def _closed_reader_run(argv, shared, instant):
    """Run the CLI with a real pipe whose reader goes away; ``shared`` puts stderr on the same pipe (2>&1)."""
    import os
    import subprocess
    r, w = os.pipe()
    env = dict(os.environ, PYTHONPATH=str(HERE.parent) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    p = subprocess.Popen([sys.executable, "-m", "py_tbparse.cli", *map(str, argv)], env=env, stdout=w,
                         stderr=w if shared else subprocess.PIPE)
    os.close(w)
    if not instant:
        os.read(r, 10)
    os.close(r)
    err = b"" if shared else p.stderr.read()
    if not shared:
        p.stderr.close()
    return p.wait(timeout=120), err


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX pipes")
@pytest.mark.parametrize("shared", [False, True], ids=["stdout-only", "shared-2>&1"])
@pytest.mark.parametrize("instant", [False, True], ids=["reads-10-bytes", "closes-at-once"])
def test_real_closed_pipe_keeps_real_exit_code(many_findings, shared, instant):
    for argv, expected in _pipe_cases(many_findings):
        code, err = _closed_reader_run(argv, shared, instant)
        assert code == expected, argv
        assert b"Traceback" not in err and b"Exception ignored" not in err


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX descriptors")
@pytest.mark.parametrize("closed", [1, 2], ids=["stdout-closed", "stderr-closed"])
def test_real_closed_descriptor_keeps_real_exit_code(closed, tmp_path):
    """The process starts with fd 1 or fd 2 closed (`>&-`, `2>&-`): sys.stdout/sys.stderr is None."""
    import os
    import subprocess
    env = dict(os.environ, PYTHONPATH=str(HERE.parent) + os.pathsep + os.environ.get("PYTHONPATH", ""))

    def close_it():
        os.close(closed)

    cases = [([WENJIE, "overview", "--nope"], 2), ([WENJIE, "overview", "-o", WENJIE], 5)]
    for argv, expected in cases:
        p = subprocess.run([sys.executable, "-m", "py_tbparse.cli", *map(str, argv)], env=env, preexec_fn=close_it,
                           stdout=subprocess.PIPE if closed != 1 else None, stderr=subprocess.PIPE if closed != 2 else None,
                           timeout=120)
        assert p.returncode == expected, argv
        assert b"Traceback" not in (p.stderr or b"")
    # a crash (3): the table function blows up
    code = ("import sys; from py_tbparse import cli\n"
            "def boom(*a, **k): raise RuntimeError('boom')\n"
            "cli.TABLE_SPECS['overview'] = boom\n"
            f"sys.exit(cli.main([{WENJIE!r}, 'overview']))")
    p = subprocess.run([sys.executable, "-c", code], env=env, preexec_fn=close_it,
                       stdout=subprocess.PIPE if closed != 1 else None, stderr=subprocess.PIPE if closed != 2 else None,
                       timeout=120)
    assert p.returncode == 3
    assert (p.stderr or b"").count(b"Traceback") <= 1


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX pipes")
def test_real_open_shared_pipe_still_shows_stderr_messages(many_findings):
    import subprocess
    p = _run_cli(["audit", many_findings], stdout=subprocess.PIPE)
    out, _ = p.communicate(timeout=120)
    assert p.returncode == 1 and out
    q = _run_cli([WENJIE, "overview", "-o", WENJIE], stdout=subprocess.PIPE)
    out, err = q.communicate(timeout=60)
    assert q.returncode == 5 and err.startswith(b"error:")


@pytest.mark.skipif(sys.platform == "win32" or not Path("/dev/full").exists(), reason="needs /dev/full")
def test_real_full_disk_is_3_with_one_error_line():
    with open("/dev/full", "wb") as full:
        p = _run_cli([WENJIE, "overview"], stdout=full)
        err = p.stderr.read().decode()
        p.stderr.close()
        assert p.wait(timeout=60) == 3
    assert err.startswith("error: ") and "Traceback" not in err and "bug" not in err and "Exception ignored" not in err


def test_failed_write_leaves_no_file_behind(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(cli.TABLE_SPECS, "overview", lambda *a, **k: __import__("pandas").DataFrame({"a": ["\ud800"]}))
    out = tmp_path / "o.csv"
    assert code_of([WENJIE, "overview", "-f", "csv", "-o", out]) == 3
    assert not out.exists()


@pytest.mark.parametrize("argv", [["audit", WENJIE, "--fail-on", "never"], ["diff-xml", WENJIE, WENJIE],
                                  ["rename", WENJIE]], ids=["audit", "diff-xml", "rename"])
def test_o_existing_is_5_and_missing_folder_is_4_for_other_writers(argv, tmp_path, capsys):
    out = tmp_path / "x.out"
    out.write_text("keep")
    assert code_of([*argv, "-o", out]) == 5
    assert out.read_text() == "keep"
    assert code_of([*argv, "-o", tmp_path / "no" / "x.out"]) == 4
    assert "Traceback" not in capsys.readouterr().err


# ---- A7: partial results (7) and refusals (5) of the copy, library, style and template writers ----

def _two_sheet_copy(tmp_path):
    from test_sheetcopy import SHEET, DS, workbook, target_text, write
    two = workbook().replace("</worksheets>", SHEET.replace("Sheet 1", "Sheet 2").replace(
        "<rows>", f"<rows>[{DS}].[sum:Ghost:qk]") + "</worksheets>")
    return write(tmp_path, two, "two.twb"), write(tmp_path, target_text(), "d.twb")


def test_partial_writes_the_rest(tmp_path, capsys):
    s, d = _two_sheet_copy(tmp_path)
    out = tmp_path / "p.twb"
    assert code_of(["sheet", "copy", s, "--sheets", "Sheet 1,Sheet 2", "--to", d, "--write", "-o", out]) == 7
    text = out.read_text(encoding="utf-8")
    assert "name='Sheet 1'" in text or 'name="Sheet 1"' in text
    assert "Sheet 2" not in text


@pytest.mark.parametrize("which", ["sheet copy", "library import", "style import"])
def test_clash_under_fail_writes_nothing(which, tmp_path, capsys):
    out = tmp_path / "never.twb"
    if which == "sheet copy":
        from test_sheetcopy import datasource, workbook, target_text, write
        s = write(tmp_path, workbook(), "s.twb")
        d = write(tmp_path, target_text(ds=datasource(calc_formula="[Sales] * 3")), "d.twb")   # same calc name, other formula
        argv = ["sheet", "copy", s, "--sheets", "Sheet 1", "--to", d, "--write", "-o", out]
    elif which == "library import":
        lib_json = tmp_path / "k.library.json"
        assert cli.main(["library", "export", str(LIB / "source.twb"), "-o", str(lib_json)]) == 0
        argv = ["library", "import", str(LIB / "target.twb"), str(lib_json), "--write", "-o", out]
    else:
        from test_style import TPS, WB
        argv = ["style", "import", TPS, WB, "--write", "-o", out]
    capsys.readouterr()
    assert code_of(argv) == 5
    assert not out.exists()
    assert capsys.readouterr().err.startswith("error:")


def test_apply_folder_one_bad_file_is_partial(tmp_path, capsys):
    import shutil
    from py_tbparse import make_template
    book = tmp_path / "Cache.twbx"
    shutil.copy(HERE / "fixtures" / "public" / "Cache.twbx", book)
    template = make_template(str(book), output_path=str(tmp_path / "sales.template.twbx"), template_id="tpl-1")
    folder = tmp_path / "customers"
    folder.mkdir()
    header = "Category,Number of Records,Order Date,Sales Target,Segment\n"
    (folder / "acme.csv").write_text(header + "Furniture,1,2026-01-31,10,Consumer\n", encoding="utf-8")
    (folder / "initech.csv").write_text("Order Date,Segment\n2026-01-31,x\n", encoding="utf-8")
    out = tmp_path / "out"
    assert code_of(["template", "apply-folder", template, folder, "-o", out]) == 7
    summary = (out / "summary.csv").read_text(encoding="utf-8")
    assert "initech.csv" in summary and "error" in summary
    capsys.readouterr()
    assert code_of(["template", "apply-folder", template, folder, "-o", out]) == 5   # summary exists now


def test_dry_runs(tmp_path, capsys):
    """Dry-run rule (owner, 2026-11-20): 0 if the dry run ran clean, 1 if it found what --write would refuse or fail."""
    from test_style import TPS, WB
    assert code_of(["style", "import", TPS, WB]) == 1
    assert code_of(["style", "import", TPS, WB, "--on-clash", "rename"]) == 0
    lib_json = tmp_path / "k.library.json"
    cli.main(["library", "export", str(LIB / "source.twb"), "-o", str(lib_json)])
    assert code_of(["library", "import", str(LIB / "target.twb"), str(lib_json), "--on-clash", "rename"]) == 0
    from lxml import etree
    doc = etree.parse(str(LIB / "target.twb"))
    for rec in doc.xpath("//metadata-record[local-name='[Profit]']"):
        rec.getparent().remove(rec)
    bad_target = tmp_path / "lt.twb"
    doc.write(str(bad_target), encoding="utf-8", xml_declaration=True)
    assert code_of(["library", "import", str(bad_target), str(lib_json), "--on-clash", "rename"]) == 1
    s, d = _two_sheet_copy(tmp_path)
    assert code_of(["sheet", "copy", s, "--sheets", "Sheet 1,Sheet 2", "--to", d]) == 1
    assert code_of(["sheet", "copy", s, "--sheets", "Sheet 1", "--to", d]) == 0


def test_style_check_unreadable_folder_and_non_utf8_are_4(tmp_path, capsys):
    (tmp_path / "dir.style.json").mkdir()
    (tmp_path / "dir2.tps").mkdir()
    bad = tmp_path / "latin.style.json"
    bad.write_bytes(b"\xff\xfe\x00{")
    for f in ("dir.style.json", "dir2.tps", "latin.style.json"):
        assert code_of(["style", "check", str(tmp_path / f)]) == 4, f
        capsys.readouterr()
        run = subprocess.run([sys.executable, "-m", "py_tbparse.cli", "style", "check", str(tmp_path / f)],
                             capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(HERE.parent)})
        assert run.returncode == 4, (f, run.stderr)


# ---- review follow-ups for A7: dry-run clashes, hardlinked -o, apply-folder --on-error stop, dashboard dry run ----

def test_dry_run_that_would_refuse_is_1_and_the_real_run_is_5(tmp_path, capsys):
    from test_sheetcopy import datasource, workbook, target_text, write
    s = write(tmp_path, workbook(), "s.twb")
    d = write(tmp_path, target_text(ds=datasource(calc_formula="[Sales] * 3")), "d.twb")
    assert code_of(["sheet", "copy", s, "--sheets", "Sheet 1", "--to", d]) == 1
    assert code_of(["sheet", "copy", s, "--sheets", "Sheet 1", "--to", d, "--write", "-o", tmp_path / "o.twb"]) == 5
    assert not (tmp_path / "o.twb").exists()
    lib_json = tmp_path / "k.library.json"
    cli.main(["library", "export", str(LIB / "source.twb"), "-o", str(lib_json)])
    assert code_of(["library", "import", str(LIB / "target.twb"), str(lib_json)]) == 1
    assert code_of(["library", "import", str(LIB / "target.twb"), str(lib_json), "--write", "-o", tmp_path / "l.twb"]) == 5
    fmt = ["style", "apply", str(STYLE / "format.style.json"), str(STYLE / "format-target.twb"), "--scope", "workbook",
           "--on-clash", "fail"]
    dry, real = code_of(fmt), code_of(fmt + ["--write", "-o", tmp_path / "a.twb"])
    assert (dry, real) in ((1, 5), (0, 0)), (dry, real)     # (0, 0) if this fixture has nothing to keep
    capsys.readouterr()


def test_dashboard_copy_dry_run_with_a_refused_dashboard_is_1(tmp_path, capsys):
    two = dash_source().replace("</dashboards>", "<dashboard name='Lone'><zones><zone id='1' name='Nope'/></zones>"
                                "</dashboard></dashboards>")
    src = dash_write(tmp_path, two, "two.twb")
    dst = dash_write(tmp_path, dash_target(), "dst.twb")
    assert code_of(["dashboard", "copy", src, "--dashboards", "Dash,Lone", "--to", dst]) == 1
    assert code_of(["dashboard", "copy", src, "--dashboards", "Dash,Lone", "--to", dst, "--write",
                    "-o", tmp_path / "p.twb"]) == 7


@pytest.mark.skipif(sys.platform == "win32", reason="hard links need privileges on Windows")
@pytest.mark.parametrize("which", ["sheet copy", "dashboard copy", "library import"])
def test_hardlinked_output_is_the_input_and_is_refused(which, tmp_path, capsys):
    import hashlib
    import os
    if which == "sheet copy":
        from test_sheetcopy import workbook, target_text, write
        src = write(tmp_path, workbook(), "s.twb")
        target = write(tmp_path, target_text(), "d.twb")
        argv = lambda out: ["sheet", "copy", src, "--sheets", "Sheet 1", "--to", target, "--write", "-o", out, "--overwrite"]
    elif which == "dashboard copy":
        src = dash_write(tmp_path, dash_source(), "s.twb")
        target = dash_write(tmp_path, dash_target(), "d.twb")
        argv = lambda out: ["dashboard", "copy", src, "--dashboards", "Dash", "--to", target, "--write", "-o", out,
                            "--overwrite"]
    else:
        lib_json = tmp_path / "k.library.json"
        cli.main(["library", "export", str(LIB / "source.twb"), "-o", str(lib_json)])
        target = str(tmp_path / "t.twb")
        Path(target).write_bytes((LIB / "target.twb").read_bytes())
        argv = lambda out: ["library", "import", target, str(lib_json), "--on-clash", "rename", "--write", "-o", out,
                            "--overwrite"]
    link = tmp_path / "link.twb"
    os.link(target, link)
    before = hashlib.sha256(Path(target).read_bytes()).hexdigest()
    capsys.readouterr()
    assert code_of(argv(link)) == 5
    assert hashlib.sha256(Path(target).read_bytes()).hexdigest() == before


def test_apply_folder_stop_after_a_write_is_partial(tmp_path, capsys):
    import shutil
    from py_tbparse import make_template
    book = tmp_path / "Cache.twbx"
    shutil.copy(HERE / "fixtures" / "public" / "Cache.twbx", book)
    template = make_template(str(book), output_path=str(tmp_path / "sales.template.twbx"), template_id="tpl-1")
    folder = tmp_path / "customers"
    folder.mkdir()
    header = "Category,Number of Records,Order Date,Sales Target,Segment\n"
    (folder / "a.csv").write_text(header + "Furniture,1,2026-01-31,10,Consumer\n", encoding="utf-8")
    (folder / "c.csv").write_text("Order Date,Segment\n2026-01-31,x\n", encoding="utf-8")
    out = tmp_path / "out"
    assert code_of(["template", "apply-folder", template, folder, "-o", out, "--on-error", "stop"]) == 7
    assert (out / "summary.csv").exists() and any(out.glob("*_a.twbx"))
    # the first file fails: nothing was written, so it is bad input
    (folder / "a.csv").unlink()
    (folder / "b.csv").write_text("Order Date,Segment\n2026-01-31,x\n", encoding="utf-8")
    assert code_of(["template", "apply-folder", template, folder, "-o", tmp_path / "out2", "--on-error", "stop"]) == 4
