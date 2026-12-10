"""The exit-code tables and sentences in the docs say what py_tbparse.errors says."""
import re
from pathlib import Path

from py_tbparse.errors import INTERRUPTED, PRECEDENCE, ExitCode

DOCS = Path(__file__).resolve().parent.parent / "docs"
CLI = (DOCS / "cli.md").read_text(encoding="utf-8")
CI = (DOCS / "ci.md").read_text(encoding="utf-8")
API = (DOCS / "api.md").read_text(encoding="utf-8")
ALL_DOCS = {p.name: p.read_text(encoding="utf-8") for p in sorted(DOCS.glob("*.md"))}

# The one-word meaning of each member, as the docs and the ExitCode docstring write it.
MEANING = {c: c.name.lower().replace("_", " ") for c in ExitCode}
PAIR = re.compile(r"(\d+) ([a-z]+(?: [a-z]+)?)")


def _pairs(sentence):
    """'0 ok, 1 finding, 4 bad input' -> {0: 'ok', 1: 'finding', 4: 'bad input'}."""
    return {int(n): w for n, w in PAIR.findall(sentence)}


def _header_codes(text):
    """The code columns of every markdown table whose header is 'Command | 0 | 1 | ...'."""
    found = []
    for line in text.splitlines():
        if line.startswith("| Command |"):
            found.append([int(c) for c in re.findall(r"\|\s*(\d+)\s*(?=\|)", line)])
    return found


def test_code_meanings_in_cli_intro():
    m = re.search(r"one scheme \(([^)]*)\)", CLI)
    assert m, "docs/cli.md lost the 'one scheme (0 ok, 1 finding, ...)' sentence"
    assert _pairs(m.group(1)) == {int(c): MEANING[c] for c in ExitCode}


def test_code_meanings_in_errors_docstring():
    assert _pairs(ExitCode.__doc__.split(":", 1)[1]) == {int(c): MEANING[c] for c in ExitCode}


def test_api_md_lists_every_member_with_its_value():
    m = re.search(r"- `ExitCode`: .*?\((.*?)\)\.", API)
    assert m, "docs/api.md lost the `ExitCode` bullet"
    documented = {n: int(v) for n, v in re.findall(r"`(\w+)` (\d+)", m.group(1))}
    assert documented == {c.name: int(c) for c in ExitCode}


def test_cli_table_has_one_column_per_code():
    tables = _header_codes(CLI)
    assert tables, "no exit-code table in docs/cli.md"
    for cols in tables:
        assert cols == [int(c) for c in ExitCode]


def test_ci_table_columns_are_real_codes_in_order():
    tables = _header_codes(CI)
    assert tables, "no exit-code table in docs/ci.md"
    valid = [int(c) for c in ExitCode]
    for cols in tables:
        assert cols == sorted(cols) and set(cols) <= set(valid), cols


def test_every_table_row_has_a_cell_per_column():
    for name, text in (("cli.md", CLI), ("ci.md", CI)):
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if not line.startswith("| Command |"):
                continue
            width = line.count("|")
            j = i + 2
            while j < len(lines) and lines[j].startswith("|"):
                # \| inside a cell is an escaped pipe, not a separator
                assert lines[j].replace("\\|", "").count("|") == width, f"{name}: {lines[j][:50]}"
                j += 1


def test_precedence_sentences_match_the_code():
    expected = [int(c) for c in PRECEDENCE]
    seen = 0
    for name, text in ALL_DOCS.items():
        for m in re.finditer(r"precedence (\d(?:, \d)+)", text):
            seen += 1
            assert [int(x) for x in m.group(1).split(", ")] == expected, f"{name}: {m.group(0)}"
    assert seen >= 2  # cli.md and ci.md both state it
    assert sorted(expected) == [int(c) for c in ExitCode]  # a permutation of every member


def test_ctrl_c_is_130_in_code_and_docs():
    assert INTERRUPTED == 130 and INTERRUPTED not in {int(c) for c in ExitCode}
    assert "Ctrl-C exits 130" in CLI


def test_no_doc_invents_an_exit_code():
    ok = {int(c) for c in ExitCode} | {INTERRUPTED}
    pat = re.compile(r"\bexit(?:s|ed)?(?: with)?(?: status| code)? (\d+)\b|\bexit codes? (\d+)\b", re.I)
    for name, text in ALL_DOCS.items():
        for m in pat.finditer(text):
            n = int(m.group(1) or m.group(2))
            assert n in ok, f"docs/{name}: {m.group(0)!r}"
