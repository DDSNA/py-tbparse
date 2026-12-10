"""Guard: every file the tool writes goes through `py_tbparse._output`.

Scans the package with `ast` (so comments and strings never match) for calls that create or write a file:
`open(..., "w"/"x"/"a")` (builtin, `io.open`, `os.fdopen`, `Path.open`), `Path.write_bytes` / `write_text`, `os.open`,
`shutil.copy*` / `copyfile`, and `zipfile.ZipFile(<path expression>, "w"/"x"/"a")` (a name, e.g. a BytesIO, is fine).
A hit outside the allow-list fails the test; a stale allow-list entry fails it too.
"""
from __future__ import annotations

import ast
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "py_tbparse"

# (file, call name) -> why it is not a user-chosen output path written the unsafe way
ALLOW = {
    ("_output.py", "open"): "the writer itself",
    ("_output.py", "fdopen"): "the writer itself",
    ("webgui.py", "open"): "GUI saves ('xb' into a new folder); moves to _output in its own change",
    ("webgui.py", "copyfile"): "GUI save of a copy; moves to _output in its own change",
    ("export.py", "open"): "ZipFile.open(info, 'w') member writer on an in-memory/temp zip, not a user path",
    ("cli.py", "write_text"): "baseline file: temp file + os.replace by hand, always replaces a checked file",
}
_MODE = set("wxa")


def _call_name(node: ast.Call) -> str:
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def _str_args(node: ast.Call) -> list:
    vals = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
    vals += [k.value.value for k in node.keywords if k.arg == "mode" and isinstance(k.value, ast.Constant)]
    return vals


def _is_write_call(node: ast.Call) -> bool:
    name = _call_name(node)
    if name in ("write_bytes", "write_text", "copyfile", "copy", "copy2"):
        # `copy` also names unrelated methods (copy.copy, dict.copy): count it only for shutil.copy(...)
        if name in ("copy", "copy2"):
            f = node.func
            return isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "shutil"
        return True
    if name in ("open", "fdopen"):
        return any(isinstance(m, str) and len(m) <= 4 and set(m) & _MODE and not m.startswith("r") or
                   (isinstance(m, str) and m.startswith("r") and "+" in m) for m in _str_args(node))
    if name == "ZipFile" and node.args and any(m in ("w", "x", "a") for m in _str_args(node)):
        return isinstance(node.args[0], (ast.Call, ast.JoinedStr, ast.Constant))
    return False


def _hits() -> list:
    found = []
    for path in sorted(PKG.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _is_write_call(node):
                found.append((str(path.relative_to(PKG)).replace("\\", "/"), _call_name(node), node.lineno))
    return found


def test_all_writes_go_through_output_module():
    bad = [f"{f}:{n}: {name}(...)" for f, name, n in _hits() if (f, name) not in ALLOW]
    assert bad == [], "write files with py_tbparse._output.open_new/write_new, or justify it in ALLOW:\n" + "\n".join(bad)


def test_allow_list_has_no_stale_entries():
    seen = {(f, name) for f, name, _ in _hits()}
    assert set(ALLOW) <= seen, f"remove from ALLOW: {sorted(set(ALLOW) - seen)}"


def test_guard_pattern_catches_the_forms_it_is_for(tmp_path):
    def calls(src):
        return [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call) and _is_write_call(n)]

    for src in ('open(p, "wb")', 'open(p, "xb")', 'open(p, mode="w")', 'os.fdopen(fd, "wb")', 'p.open("ab")',
                'p.write_bytes(b)', 'p.write_text(t)', 'shutil.copyfile(a, b)', 'shutil.copy2(a, b)',
                'zipfile.ZipFile(out_path_fn(), "w")', 'ZipFile(f"{d}/x.zip", "w")', 'open(p, "r+b")'):
        assert calls(src), src
    for src in ('open(p)', 'open(p, "rb")', 'open(p, "r", encoding="utf-8")', 'zipfile.ZipFile(buf, "w")',
                'zipfile.ZipFile(path)', 'copy.copy(x)', 'd.copy()', 'f.write(data)', '"xb" in text'):
        assert not calls(src), src
