"""One safe writer for every output file.

Policy kept in one place: an existing output is refused unless `overwrite`; an
output that is also an input is always refused (even with `overwrite`); an
overwrite is atomic (temp file in the same directory, flushed, fsynced, then
`os.replace`), so a crash leaves the old file intact; nothing is left behind
on an error.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from pathlib import Path
from typing import BinaryIO, Iterable, Iterator, Optional, Union

from .errors import OutputRefusedError

PathLike = Union[str, "os.PathLike[str]"]


def is_same_file(out: PathLike, source: PathLike) -> bool:
    """Whether `out` is the input: the same path (any spelling, symlinks followed), or when `out`
    exists the same file on disk, e.g. a hard link."""
    out, source = Path(out), Path(source)
    if out.exists():
        try:
            return os.path.samefile(out, source)
        except OSError:
            pass
    return out.resolve() == source.resolve()


def _refuse_inputs(path: Path, inputs: Iterable[PathLike], input_message: Optional[str]) -> None:
    for src in inputs:
        if src is not None and is_same_file(path, src):
            raise OutputRefusedError(input_message or f"refusing to overwrite an input: {path}")


def _remove(name: str) -> None:
    with contextlib.suppress(OSError):
        os.unlink(name)


@contextlib.contextmanager
def open_new(path: PathLike, overwrite: bool = False, *, inputs: Iterable[PathLike] = (),
             exists_message: Optional[str] = None,
             input_message: Optional[str] = None) -> Iterator[BinaryIO]:
    """Open `path` for binary writing and yield the file object.

    Without `overwrite` an existing file raises `OutputRefusedError` ("xb" also catches a file created
    since the check). With it, the data goes to a temp file next to `path` that replaces it on success.
    Any path in `inputs` that is the same file as `path` raises `OutputRefusedError`, whatever `overwrite`
    says. On an error nothing is written and no temp or partial file remains."""
    p = Path(path)
    _refuse_inputs(p, inputs, input_message)
    if p.exists() and not overwrite:
        raise OutputRefusedError(exists_message or f"refusing to overwrite existing file: {p}")
    fh: Optional[BinaryIO] = None
    try:
        fh = open(p, "xb")
    except FileExistsError:
        if not overwrite:
            raise OutputRefusedError(exists_message or f"refusing to overwrite existing file: {p}") from None
    if fh is not None:                       # a new file: no old content to protect
        try:
            with fh:
                yield fh
        except BaseException:
            _remove(str(p))
            raise
        return
    target = os.path.realpath(p)             # replace the file a symlink points to, keep the link
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target) or ".", prefix="." + os.path.basename(target) + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as tf:
            yield tf
            tf.flush()
            os.fsync(tf.fileno())
        try:
            shutil.copymode(target, tmp)
        except OSError:
            pass
        os.replace(tmp, target)              # on Windows a file held open elsewhere raises PermissionError
    except BaseException:
        _remove(tmp)
        raise


def write_new(path: PathLike, data: bytes, overwrite: bool = False, **kwargs) -> None:
    """Write `data` to `path` by the rules of `open_new`."""
    with open_new(path, overwrite, **kwargs) as fh:
        fh.write(data)
