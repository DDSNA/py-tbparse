"""The one safe output writer (py_tbparse/_output.py)."""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from py_tbparse import _output
from py_tbparse._output import is_same_file, open_new, write_new
from py_tbparse.errors import ExitCode, OutputRefusedError, exit_code_for

win = sys.platform == "win32"


def _leftovers(d: Path, keep: set) -> list:
    return sorted(p.name for p in d.iterdir() if p.name not in keep)


def test_new_file_written(tmp_path):
    out = tmp_path / "a.bin"
    write_new(out, b"abc")
    assert out.read_bytes() == b"abc"
    assert _leftovers(tmp_path, {"a.bin"}) == []


def test_refuse_existing_keeps_content_and_exit_5(tmp_path):
    out = tmp_path / "a.bin"
    out.write_bytes(b"old")
    with pytest.raises(OutputRefusedError) as e:
        write_new(out, b"new")
    assert str(e.value) == f"refusing to overwrite existing file: {out}"
    assert exit_code_for(e.value) == ExitCode.REFUSED
    assert out.read_bytes() == b"old"
    assert _leftovers(tmp_path, {"a.bin"}) == []


def test_custom_messages(tmp_path):
    out = tmp_path / "a.bin"
    out.write_bytes(b"old")
    with pytest.raises(OutputRefusedError, match="custom exists"):
        write_new(out, b"x", exists_message="custom exists")
    with pytest.raises(OutputRefusedError, match="custom input"):
        write_new(out, b"x", True, inputs=[out], input_message="custom input")


def test_overwrite_replaces_content(tmp_path):
    out = tmp_path / "a.bin"
    out.write_bytes(b"old")
    write_new(out, b"new", overwrite=True)
    assert out.read_bytes() == b"new"
    assert _leftovers(tmp_path, {"a.bin"}) == []


def test_overwrite_of_missing_file_creates_it(tmp_path):
    out = tmp_path / "a.bin"
    write_new(out, b"new", overwrite=True)
    assert out.read_bytes() == b"new"


def test_race_file_created_after_check(tmp_path, monkeypatch):
    out = tmp_path / "a.bin"
    real = Path.exists

    def late(self):
        r = real(self)
        if self == out and not r:
            out.write_bytes(b"racer")        # appears right after the check said "absent"
        return r

    monkeypatch.setattr(Path, "exists", late)
    with pytest.raises(OutputRefusedError):
        write_new(out, b"new")
    assert out.read_bytes() == b"racer"


def test_failure_midway_keeps_old_file_and_no_temp(tmp_path):
    out = tmp_path / "a.bin"
    out.write_bytes(b"old")
    with pytest.raises(RuntimeError):
        with open_new(out, overwrite=True) as fh:
            fh.write(b"half")
            raise RuntimeError("boom")
    assert out.read_bytes() == b"old"
    assert _leftovers(tmp_path, {"a.bin"}) == []


def test_failure_on_new_file_leaves_nothing(tmp_path):
    out = tmp_path / "a.bin"
    with pytest.raises(RuntimeError):
        with open_new(out) as fh:
            fh.write(b"half")
            raise RuntimeError("boom")
    assert _leftovers(tmp_path, set()) == []


def test_replace_failure_cleans_temp(tmp_path, monkeypatch):
    out = tmp_path / "a.bin"
    out.write_bytes(b"old")

    def nope(a, b):
        raise PermissionError("held open")   # what Windows does for an open file

    monkeypatch.setattr(os, "replace", nope)
    with pytest.raises(PermissionError):
        write_new(out, b"new", overwrite=True)
    assert out.read_bytes() == b"old"
    assert _leftovers(tmp_path, {"a.bin"}) == []


def test_permission_error_passes_through_as_oserror(tmp_path):
    with pytest.raises(OSError) as e:
        write_new(tmp_path / "missing-dir" / "a.bin", b"x")
    assert not isinstance(e.value, OutputRefusedError)


def test_temp_is_in_same_directory(tmp_path, monkeypatch):
    out = tmp_path / "a.bin"
    out.write_bytes(b"old")
    seen = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (seen.append((a, b)), real(a, b))[1])
    write_new(out, b"new", overwrite=True)
    assert Path(seen[0][0]).parent == tmp_path


@pytest.mark.skipif(win, reason="POSIX modes")
def test_mode_is_kept(tmp_path):
    out = tmp_path / "a.bin"
    out.write_bytes(b"old")
    os.chmod(out, 0o640)
    write_new(out, b"new", overwrite=True)
    assert stat.S_IMODE(out.stat().st_mode) == 0o640


@pytest.mark.skipif(win, reason="POSIX modes")
def test_copymode_failure_is_ignored(tmp_path, monkeypatch):
    out = tmp_path / "a.bin"
    out.write_bytes(b"old")

    def bad(a, b):
        raise OSError("odd filesystem")

    monkeypatch.setattr(_output.shutil, "copymode", bad)
    write_new(out, b"new", overwrite=True)
    assert out.read_bytes() == b"new"


@pytest.mark.skipif(win, reason="symlinks")
def test_overwrite_through_symlink_keeps_link(tmp_path):
    real = tmp_path / "real.bin"
    real.write_bytes(b"old")
    link = tmp_path / "link.bin"
    link.symlink_to(real)
    write_new(link, b"new", overwrite=True)
    assert link.is_symlink() and real.read_bytes() == b"new"


# ---- input guard: runs even with overwrite=True ----

@pytest.mark.parametrize("overwrite", [False, True])
def test_input_same_path(tmp_path, overwrite):
    src = tmp_path / "in.bin"
    src.write_bytes(b"data")
    with pytest.raises(OutputRefusedError, match="an input"):
        write_new(src, b"x", overwrite, inputs=[src])
    assert src.read_bytes() == b"data"
    assert _leftovers(tmp_path, {"in.bin"}) == []


def test_input_dotdot_spelling(tmp_path):
    (tmp_path / "sub").mkdir()
    src = tmp_path / "in.bin"
    src.write_bytes(b"data")
    odd = tmp_path / "sub" / ".." / "in.bin"
    with pytest.raises(OutputRefusedError):
        write_new(odd, b"x", True, inputs=[src])
    assert src.read_bytes() == b"data"


@pytest.mark.skipif(win, reason="symlinks")
def test_input_symlink(tmp_path):
    src = tmp_path / "in.bin"
    src.write_bytes(b"data")
    link = tmp_path / "link.bin"
    link.symlink_to(src)
    with pytest.raises(OutputRefusedError):
        write_new(link, b"x", True, inputs=[src])
    with pytest.raises(OutputRefusedError):
        write_new(src, b"x", True, inputs=[link])
    assert src.read_bytes() == b"data"


def test_input_hardlink(tmp_path):
    src = tmp_path / "in.bin"
    src.write_bytes(b"data")
    hard = tmp_path / "hard.bin"
    try:
        os.link(src, hard)
    except (OSError, NotImplementedError, AttributeError):
        pytest.skip("hard links not supported here")
    assert is_same_file(hard, src)
    with pytest.raises(OutputRefusedError):
        write_new(hard, b"x", True, inputs=[src])
    assert src.read_bytes() == b"data"


def test_different_file_is_not_same(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"1")
    b.write_bytes(b"1")
    assert not is_same_file(a, b)
    assert not is_same_file(tmp_path / "new", a)


# ---- the two adopted wrappers keep their messages ----

def test_wrappers_adopted(tmp_path):
    from py_tbparse import style, templates
    out = tmp_path / "t.bin"
    templates._write_new(out, b"1", False)
    with pytest.raises(OutputRefusedError) as e:
        templates._write_new(out, b"2", False)
    assert str(e.value) == f"refusing to overwrite existing file: {out}"
    templates._write_new(out, b"3", True)
    assert out.read_bytes() == b"3"
    s = tmp_path / "s.bin"
    style._open_new(s, b"1", False)
    with pytest.raises(OutputRefusedError) as e:
        style._open_new(s, b"2", False)
    assert str(e.value) == f"refusing to overwrite existing file: {s}"
    assert style._is_same_file(s, s)
    assert _leftovers(tmp_path, {"t.bin", "s.bin"}) == []


# ---- follow-ups: fsync, symlink loop, atomic first write ----

def test_fsync_is_called_before_replace(tmp_path, monkeypatch):
    out = tmp_path / "a.bin"
    out.write_bytes(b"old")
    order = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (order.append("fsync"), real_fsync(fd))[1])
    monkeypatch.setattr(os, "replace", lambda a, b: (order.append("replace"), real_replace(a, b))[1])
    write_new(out, b"new", overwrite=True)
    assert order == ["fsync", "replace"]


@pytest.mark.skipif(win, reason="symlinks need privileges on Windows")
def test_symlink_loop_is_a_clean_oserror(tmp_path):
    a, b = tmp_path / "a.twb", tmp_path / "b.twb"
    a.symlink_to(b)
    b.symlink_to(a)
    src = tmp_path / "in.twb"
    src.write_bytes(b"x")
    with pytest.raises(OSError):                # never a RuntimeError from resolve()
        write_new(a, b"data", False, inputs=[src])
    try:
        write_new(a, b"data", True, inputs=[src])   # newer Pythons resolve a loop without error
    except OSError:
        pass
    assert src.read_bytes() == b"x"
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]


def test_resolve_runtimeerror_becomes_oserror(tmp_path, monkeypatch):
    """Python 3.9 raises RuntimeError from Path.resolve() on a symlink loop; any version must give OSError."""
    def loop(self, *a, **k):
        raise RuntimeError("Symlink loop from 'x'")

    monkeypatch.setattr(Path, "resolve", loop)
    with pytest.raises(OSError):
        is_same_file(tmp_path / "nope", tmp_path / "other")


def test_overwrite_of_missing_file_is_atomic(tmp_path, monkeypatch):
    out = tmp_path / "a.bin"
    seen = []
    with pytest.raises(RuntimeError):
        with open_new(out, overwrite=True) as fh:
            fh.write(b"half")
            fh.flush()
            seen.append(sorted(p.name for p in tmp_path.iterdir()))
            raise RuntimeError("boom")
    assert not out.exists()                      # the target never held partial data
    assert seen[0] != [] and "a.bin" not in seen[0]   # it was written to a temp file
    assert _leftovers(tmp_path, set()) == []
    calls = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (calls.append((a, b)), real(a, b))[1])
    write_new(out, b"full", overwrite=True)
    assert out.read_bytes() == b"full" and len(calls) == 1


def test_missing_folder_error_names_the_output(tmp_path):
    out = tmp_path / "nodir" / "a.bin"
    for overwrite in (False, True):
        with pytest.raises(FileNotFoundError) as e:
            write_new(out, b"x", overwrite)
        msg = str(e.value).replace("\\\\", "\\")     # Windows shows the path repr-escaped
        assert out.name in msg and out.parent.name in msg and ".tmp" not in msg


def test_overwrite_onto_a_directory_names_the_output(tmp_path):
    out = tmp_path / "out.twb"
    out.mkdir()
    with pytest.raises(OSError) as e:
        write_new(out, b"x", overwrite=True)
    msg = str(e.value).replace("\\\\", "\\")
    assert out.name in msg and ".tmp" not in msg
    assert out.is_dir() and _leftovers(tmp_path, {"out.twb"}) == []


@pytest.mark.skipif(win, reason="hard links of an open workbook differ on Windows")
def test_rename_api_refuses_hardlinked_output_with_overwrite(tmp_path):
    import shutil
    from py_tbparse import TwbParser
    from py_tbparse.rename import apply_field_renames
    src = tmp_path / "in.twb"
    shutil.copy(Path(__file__).parent / "fixtures" / "test_for_wenjie.twb", src)
    link = tmp_path / "link.twb"
    os.link(src, link)
    before = src.read_bytes()
    with pytest.raises(OutputRefusedError):
        apply_field_renames(TwbParser(str(src)), None, str(link), overwrite=True)
    assert src.read_bytes() == before
