"""Guards for the exit-code scheme: no bare digit exits in cli.py, and the pre-commit wrapper picks by precedence."""
from __future__ import annotations

import itertools
import re
from pathlib import Path

import pytest

from py_tbparse import errors, precommit

PKG = Path(__file__).resolve().parent.parent / "py_tbparse"
CLI = PKG / "cli.py"
# a digit as an exit code: `return 3`, `return(3)`, `return x or 3`, `return 1 if a else 0`, `exit(2)`, `sys.exit(2)`, `exit_code = 3`
BARE = re.compile(r"\breturn\s*\(?\s*[0-9]|\breturn\b[^#\n]*\b(?:or|else)\s+[0-9]\b|\b(?:sys\.)?exit\(\s*[0-9]"
                  r"|\braise\s+SystemExit\(\s*[0-9]|\bexit_code\s*=\s*[0-9]")
# webgui.py returns many ordinary numbers, so there only the exit forms count
BARE_NARROW = re.compile(r"\breturn\s*\(?\s*[0-9]\)?\s*(?:#.*)?$|\b(?:sys\.)?exit\(\s*[0-9]|\braise\s+SystemExit\(\s*[0-9]|\bexit_code\s*=\s*[0-9]")


def test_cli_has_no_bare_digit_exit():
    bad = _scan(CLI, BARE)
    assert bad == [], "use ExitCode members, not digits:\n" + "\n".join(bad)


def _scan(path, pattern):
    return [f"{path.name}:{n}: {line.strip()}" for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if pattern.search(line)]


@pytest.mark.parametrize("name", ["precommit.py", "webgui.py"])
def test_other_exit_sites_have_no_bare_digit_exit(name):
    bad = _scan(PKG / name, BARE_NARROW)
    assert bad == [], "use ExitCode members, not digits:\n" + "\n".join(bad)


def test_guard_pattern_catches_the_forms_it_is_for():
    for text in ("    return 3", "return 0 if x else 1", "sys.exit(2)", "raise SystemExit(1)", "return(3)", "return (3)",
                 "exit(2)", "return x or 3", "exit_code = 3"):
        assert BARE.search(text), text
    for text in ("    return 3", "return(3)", "sys.exit(2)", "exit_code = 3"):
        assert BARE_NARROW.search(text), text
    assert not BARE_NARROW.search("return stem[:80]") and not BARE_NARROW.search("return int(self.headers.get('x') or 0)")
    for text in ("return int(ExitCode.OK)", "return _finding_exit(a, b, c)", "return ExitCode.CRASH"):
        assert not BARE.search(text), text


def _expected(a: int, b: int) -> int:
    order = [3, 2, 4, 5, 6, 7, 1, 0]
    return min((a, b), key=order.index)


@pytest.mark.parametrize("a,b", list(itertools.product(range(8), repeat=2)))
def test_precommit_picks_by_precedence_for_every_pair(monkeypatch, a, b):
    codes = iter([a, b])
    monkeypatch.setattr(precommit, "cli_main", lambda argv: next(codes))
    assert precommit.main(["audit", "x.twb", "y.twb"]) == _expected(a, b)


def test_precommit_mixed_bad_input_and_refused_gives_4(monkeypatch):
    codes = iter([5, 4])
    monkeypatch.setattr(precommit, "cli_main", lambda argv: next(codes))
    assert precommit.main(["audit", "a.twb", "b.twb"]) == 4


def test_precommit_crash_beats_everything(monkeypatch):
    codes = iter([7, 6, 3, 1])
    monkeypatch.setattr(precommit, "cli_main", lambda argv: next(codes))
    assert precommit.main(["validate", "a.twb", "b.twb", "c.twb", "d.twb"]) == 3


def test_precommit_precedence_matches_errors_module():
    assert [int(c) for c in errors.PRECEDENCE] == [3, 2, 4, 5, 6, 7, 1, 0]
