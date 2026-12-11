"""Guard: every file the tool writes goes through `py_tbparse._output`.

Scans the package with `ast` (so comments and strings never match) for calls that create or write a file:
`open(..., "w"/"x"/"a")` (builtin, `io.open`, `os.fdopen`, `Path.open`), `Path.write_bytes` / `write_text`, `os.open`,
`shutil.copy*` / `copyfile`, and `zipfile.ZipFile(.., "w")` and `os.open`. A mode that is not a constant (`"w" if overwrite else "x"`) counts as a write.
A hit outside the allow-list fails the test; a stale allow-list entry fails it too.
"""
from __future__ import annotations

import ast
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "py_tbparse"

# (file, ast.unparse of the call) -> why it is not a user-chosen output path written the unsafe way.
# Keyed by the call text, so a NEW write in the same file (webgui.py included) is not covered by an old entry.
ALLOW = {
    ("_output.py", "open(p, 'xb')"): "the writer itself",
    ("_output.py", "os.fdopen(fd, 'wb')"): "the writer itself",
    ("webgui.py", "open(out, 'xb')"): "GUI save ('xb' into a new folder); moves to _output in its own change",
    ("webgui.py", "open(dest, 'xb')"): "GUI save into a new folder; moves to _output in its own change",
    ("webgui.py", "open(final, 'xb')"): "GUI save; moves to _output in its own change",
    ("webgui.py", "shutil.copyfile(tpl['made'], dest)"): "GUI copy into a fresh temp folder",
    ("cli.py", "os.open(os.devnull, os.O_WRONLY)"): "points stdout at the null device",
    ("cli.py", "open(os.devnull, 'w', encoding='utf-8')"): "main: stands in for a closed stdout/stderr; the null device, not a user file",
    ("export.py", "zipfile.ZipFile(fileobj, 'w', zipfile.ZIP_DEFLATED, compresslevel=_COMPRESSLEVEL)"): "fileobj is an open file object given by the caller",
    ("export.py", "self.zf.open(self._info(name), 'w', force_zip64=True)"): "ZipFile member writer, not a path",
    ("cli.py", "tmp.write_text(text, encoding='utf-8')"): "target-make: temp file + os.replace, replaces only a checked file",
    ("sanitize.py", "zipfile.ZipFile(out, 'w')"): "out is an io.BytesIO",
    ("rename.py", "zipfile.ZipFile(out, 'w')"): "out is an io.BytesIO",
    ("templates.py", "zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED)"): "out is an io.BytesIO",
}
_MODE = set("wxa+")


def _call_name(node: ast.Call) -> str:
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def _mode(node: ast.Call, pos: int):
    """The mode argument node (positional index `pos` or `mode=`), or None."""
    for k in node.keywords:
        if k.arg == "mode":
            return k.value
    return node.args[pos] if len(node.args) > pos else None


def _writes(mode) -> bool:
    """A constant mode that can write, or ANY non-constant mode (an `x if c else y`, a variable)."""
    if mode is None:
        return False
    if isinstance(mode, ast.Constant):
        return isinstance(mode.value, str) and bool(set(mode.value) & _MODE)
    return True


def _is_write_call(node: ast.Call) -> bool:
    name = _call_name(node)
    f = node.func
    if name in ("write_bytes", "write_text", "copyfile"):
        return True
    if name in ("copy", "copy2"):    # `copy` also names unrelated methods: count shutil.copy(...) only
        return isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "shutil"
    if name == "open" and isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "os":
        return True                  # os.open: always a descriptor to write or create
    if name == "open":
        # Path.open(mode) has the mode first; builtin open / io.open / zf.open(x, mode) second
        if isinstance(f, ast.Attribute) and len(node.args) <= 1 and not any(k.arg == "mode" for k in node.keywords):
            m = node.args[0] if node.args else None      # `zf.open(info)`, `webbrowser.open(url)`: not modes
            return isinstance(m, ast.Constant) and _writes(m)
        return _writes(_mode(node, 1))
    if name == "fdopen":
        return _writes(_mode(node, 1))
    if name == "ZipFile":
        return _writes(_mode(node, 1))
    return False


def _hits() -> list:
    found = []
    for path in sorted(PKG.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _is_write_call(node):
                found.append((str(path.relative_to(PKG)).replace("\\", "/"), ast.unparse(node), node.lineno))
    return found


def test_all_writes_go_through_output_module():
    bad = [f"{f}:{n}: {call}" for f, call, n in _hits() if (f, call) not in ALLOW]
    assert bad == [], "write files with py_tbparse._output.open_new/write_new, or justify it in ALLOW:\n" + "\n".join(bad)


def test_allow_list_has_no_stale_entries():
    seen = {(f, call) for f, call, _ in _hits()}
    assert set(ALLOW) <= seen, f"remove from ALLOW: {sorted(set(ALLOW) - seen)}"


def test_guard_pattern_catches_the_forms_it_is_for(tmp_path):
    def calls(src):
        return [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call) and _is_write_call(n)]

    for src in ('open(p, "wb")', 'open(p, "xb")', 'open(p, mode="w")', 'os.fdopen(fd, "wb")', 'p.open("ab")',
                'p.write_bytes(b)', 'p.write_text(t)', 'shutil.copyfile(a, b)', 'shutil.copy2(a, b)',
                'zipfile.ZipFile(out_path_fn(), "w")', 'ZipFile(f"{d}/x.zip", "w")', 'open(p, "r+b")',
                'open(p, "w" if ow else "x", encoding="utf-8")', 'open(p, mode)', 'zipfile.ZipFile(buf, "w")',
                'os.open(p, os.O_WRONLY)', 'zf.open(info, "w")'):
        assert calls(src), src
    for src in ('open(p)', 'open(p, "rb")', 'open(p, "r", encoding="utf-8")',
                'zipfile.ZipFile(path)', 'copy.copy(x)', 'd.copy()', 'f.write(data)', '"xb" in text'):
        assert not calls(src), src
