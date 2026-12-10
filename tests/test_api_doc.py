"""docs/api.md lists exactly the names in py_tbparse.__all__, and its examples run."""
import contextlib
import inspect
import io
import os
import re
from pathlib import Path

import pytest

import py_tbparse

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "api.md"
TEXT = DOC.read_text(encoding="utf-8")
# A documented name starts a bullet: "- `name`: summary".
DOCUMENTED = set(re.findall(r"^- `([A-Za-z_]\w*)`", TEXT, flags=re.M))
EXAMPLES = re.findall(r"^```python\n(.*?)^```", TEXT, flags=re.M | re.S)


def test_every_public_name_is_documented():
    missing = sorted(set(py_tbparse.__all__) - DOCUMENTED)
    assert not missing, f"in __all__ but not in docs/api.md: {missing}"


def test_every_documented_name_is_public():
    extra = sorted(DOCUMENTED - set(py_tbparse.__all__))
    assert not extra, f"in docs/api.md but not in __all__: {extra}"


def test_no_name_documented_twice():
    names = re.findall(r"^- `([A-Za-z_]\w*)`", TEXT, flags=re.M)
    assert len(names) == len(set(names))


# inspect.getdoc also takes a docstring from a base class (SliceError and PruneError
# inherit ValueError's); their own docstrings belong to the exception-class work (#186).
def test_every_public_name_has_a_docstring():
    bare = [n for n in py_tbparse.__all__ if not (inspect.getdoc(getattr(py_tbparse, n)) or "").strip()]
    assert not bare, f"public names without a docstring: {bare}"


def test_examples_found():
    assert len(EXAMPLES) >= 3


@pytest.mark.parametrize("code", EXAMPLES, ids=[f"example{i}" for i in range(len(EXAMPLES))])
def test_example_runs(code, monkeypatch):
    monkeypatch.chdir(ROOT)
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(code, "docs/api.md", "exec"), {"__name__": "__api_doc__"})


# --- Stability section: every public name sits in exactly one tier ---------------------------

def _tier(title):
    section = re.search(rf"^### {title}\n(.*?)(?=^##)", TEXT, flags=re.M | re.S)
    assert section, f"no '### {title}' tier in docs/api.md"
    # The name list is the lines made only of backticked names and commas.
    lines = [l for l in section.group(1).splitlines() if re.fullmatch(r"(`\w+`,? ?)+", l)]
    return re.findall(r"`(\w+)`", "\n".join(lines))


def test_every_name_is_in_exactly_one_tier():
    stable, provisional = _tier("Stable core"), _tier("Provisional")
    public = set(py_tbparse.__all__)
    in_stable = set(stable) & public
    in_provisional = set(provisional) & public
    assert not in_stable & in_provisional, sorted(in_stable & in_provisional)
    assert in_stable | in_provisional == public, sorted(public - in_stable - in_provisional)
    assert len(stable) == len(set(stable)) and len(provisional) == len(set(provisional))
    assert "TwbParser" in in_stable


def test_private_tier_is_not_listed_as_public():
    assert not [n for n in py_tbparse.__all__ if n.startswith("_")]
    assert "export" not in py_tbparse.__all__


def test_error_classes_subclass_pytbparse_error():
    errors = [n for n in py_tbparse.__all__ if n.endswith("Error")]
    assert {"UsageError", "InputError", "RefusedError", "IntegrityError", "OutputRefusedError"} <= set(errors)
    for name in errors:
        assert issubclass(getattr(py_tbparse, name), py_tbparse.PyTbparseError), name
    assert issubclass(py_tbparse.OutputRefusedError, FileExistsError)
