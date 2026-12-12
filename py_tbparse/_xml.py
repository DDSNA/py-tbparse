"""Workbook loading and .twbx archive helpers.

Ports of `twbx_list`, `extract_twb_from_twbx`, `twbx_extract_files`, and the
`.twbx_classify` logic from R/utils.R.
"""

from __future__ import annotations

import datetime as _dt
import io
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Iterable, Optional, Union

import pandas as pd
from lxml import etree

from .errors import InputError, PyTbparseError

# XPath step for a <relation> element in either spelling. Tableau writes some relations with a feature-flag tag,
# `_.fcp.ObjectModelEncapsulateLegacy.true...relation` (also `.false...`), which `relation` alone never matches.
# Use as `.//{ANY_RELATION}[@type='table']`, not `.//relation[...]`.
# Any filesystem path a public function accepts: a str or a pathlib.Path (any os.PathLike). Defined once here.
PathLike = Union[str, os.PathLike[str]]

ANY_RELATION = "*[self::relation or substring(name(), string-length(name()) - 10) = '...relation']"

_WORKBOOK_EXT = {"twb"}
_EXTRACT_EXT = {"hyper", "tde"}
_IMAGE_EXT = {"png", "jpg", "jpeg", "gif", "svg"}
_TEXT_EXT = {"csv", "txt", "tsv"}
_EXCEL_EXT = {"xlsx", "xls"}


def xml_parser() -> etree.XMLParser:
    """The one parser every workbook, template and fragment goes through. Entities are not expanded and nothing
    is fetched, whatever the installed lxml's default (lxml below 5 resolves a SYSTEM file entity), so an
    uploaded file cannot pull server files or URLs into the tree. A new parser per call: parsers are not
    meant to be shared across threads."""
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)


def parse_file(path) -> "etree._ElementTree":
    """`etree.parse(path)` with the shared parser."""
    return etree.parse(str(path), xml_parser())


def parse_bytes(data: "bytes | str") -> "etree._Element":
    """`etree.fromstring(data)` with the shared parser."""
    return etree.fromstring(data, xml_parser())


# Limits on what a package may unpack to. The upload cap is on the compressed size, and deflate reaches ~1000:1.
MAX_MEMBER_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_RATIO = 1000
_RATIO_FLOOR = 8 * 1024 * 1024  # small members are never judged by ratio (tiny XML compresses well)


class PackageTooLargeError(PyTbparseError):
    """A zip package would unpack to more than the limits allow."""


_TOO_LARGE = "package is too large when unpacked"


def check_package(zf: zipfile.ZipFile) -> None:
    """Refuse a package whose declared sizes are over the limits (a zip bomb), before anything is read."""
    total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        total += info.file_size
        if info.file_size > MAX_MEMBER_BYTES:
            raise PackageTooLargeError(f"{_TOO_LARGE}: '{info.filename}' is {info.file_size // (1024 * 1024)} MB")
        if info.file_size > _RATIO_FLOOR and info.file_size > MAX_RATIO * max(info.compress_size, 1):
            raise PackageTooLargeError(f"{_TOO_LARGE}: '{info.filename}' is compressed more than {MAX_RATIO}:1")
    if total > MAX_TOTAL_BYTES:
        raise PackageTooLargeError(f"{_TOO_LARGE}: {total // (1024 * 1024)} MB in all")


def read_member(zf: zipfile.ZipFile, name: "str | zipfile.ZipInfo") -> bytes:
    """`zf.read(name)` with a byte counter, so a header that understates the size cannot get past the cap."""
    info = zf.getinfo(name) if isinstance(name, str) else name
    if info.file_size > MAX_MEMBER_BYTES:
        raise PackageTooLargeError(f"{_TOO_LARGE}: '{info.filename}' is {info.file_size // (1024 * 1024)} MB")
    out = bytearray()
    with zf.open(info) as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            out += chunk
            if len(out) > MAX_MEMBER_BYTES:
                raise PackageTooLargeError(f"{_TOO_LARGE}: '{info.filename}' is over {MAX_MEMBER_BYTES // (1024 * 1024)} MB")
    return bytes(out)


def _classify(name: str) -> str:
    """Port of `.twbx_classify`."""
    ext = Path(name).suffix.lower().lstrip(".")
    if ext in _WORKBOOK_EXT:
        return "workbook"
    if ext in _EXTRACT_EXT:
        return "extract"
    if ext in _IMAGE_EXT:
        return "image"
    if ext in _TEXT_EXT:
        return "text"
    if ext in _EXCEL_EXT:
        return "excel"
    return "other"


def twbx_list(twbx_path: PathLike) -> pd.DataFrame:
    """Port of `twbx_list()`. Lists the contents of a .twbx archive."""
    if not twbx_path or not os.path.exists(twbx_path):
        raise FileNotFoundError(f"File not found: {twbx_path}")
    twbx_path = os.fspath(twbx_path)

    rows = []
    with zipfile.ZipFile(twbx_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            modified = _dt.datetime(*info.date_time)
            rows.append(
                {
                    "name": info.filename,
                    "size_bytes": float(info.file_size),
                    "modified": modified,
                    "type": _classify(info.filename),
                }
            )
    return pd.DataFrame(rows, columns=["name", "size_bytes", "modified", "type"])


def _largest_twb_member(manifest: pd.DataFrame) -> str:
    twb_rows = manifest[manifest["type"] == "workbook"].sort_values(
        "size_bytes", ascending=False
    )
    if twb_rows.empty:
        raise InputError("No .twb file found inside .twbx")
    return twb_rows.iloc[0]["name"]


def read_twb_from_twbx(twbx_path: PathLike) -> dict:
    """Parse the largest `.twb` member of a `.twbx` straight from the zip.

    Unlike `extract_twb_from_twbx()`, nothing is written to disk, so
    repeated loads don't accumulate temp directories. Returns a dict with
    `twb_name` (the member name), `xml_doc`, `twbx_path`, and `manifest`.
    """
    if not twbx_path or not os.path.exists(twbx_path):
        raise FileNotFoundError(f"File not found: {twbx_path}")
    twbx_path = os.fspath(twbx_path)

    manifest = twbx_list(twbx_path)
    twb_rel = _largest_twb_member(manifest)
    with zipfile.ZipFile(twbx_path) as zf:
        check_package(zf)
        data = read_member(zf, twb_rel)

    return {
        "twb_name": twb_rel,
        "xml_doc": etree.parse(io.BytesIO(data), xml_parser()),
        "twbx_path": os.path.abspath(twbx_path),
        "manifest": manifest,
    }


def extract_twb_from_twbx(
    twbx_path: PathLike,
    extract_dir: Optional[PathLike] = None,
    extract_all: bool = False,
) -> dict:
    """Port of `extract_twb_from_twbx()`.

    Extracts the largest `.twb` member (or the whole archive) from a
    `.twbx` file. Returns a dict with `twb_path`, `exdir`, `twbx_path`,
    and `manifest`.
    """
    if not twbx_path or not os.path.exists(twbx_path):
        raise FileNotFoundError(f"File not found: {twbx_path}")
    twbx_path = os.fspath(twbx_path)

    manifest = twbx_list(twbx_path)
    twb_rel = _largest_twb_member(manifest)

    made_dir = extract_dir is None
    if made_dir:
        # mkdtemp: an unpredictable name, created private (0700) in one step, so another user
        # on a shared machine cannot pre-create or swap the directory.
        extract_dir = tempfile.mkdtemp(prefix=f"twbx_{Path(twbx_path).stem}_")
    extract_dir = os.fspath(extract_dir)
    try:
        os.makedirs(extract_dir, exist_ok=True)
        with zipfile.ZipFile(twbx_path) as zf:
            check_package(zf)
            if extract_all:
                zf.extractall(extract_dir)
            # extract() sanitizes '..'/absolute segments out of `name` before
            # writing, and returns the *actual* destination path -- computing
            # it ourselves via os.path.join(extract_dir, twb_rel) would
            # silently diverge from where the file really landed for a member
            # name like "../../evil.twb". Calling it again when extract_all
            # already wrote this same member is redundant I/O but harmless
            # (identical bytes), and keeps this one code path authoritative.
            twb_path = zf.extract(twb_rel, extract_dir)
    except BaseException:
        if made_dir:                       # do not leave a half-filled directory we created behind
            shutil.rmtree(extract_dir, ignore_errors=True)
        raise

    return {
        "twb_path": twb_path,
        "exdir": extract_dir,
        "twbx_path": os.path.abspath(twbx_path),
        "manifest": manifest,
    }


def twbx_extract_files(
    twbx_path: PathLike,
    files: Optional[Iterable[str]] = None,
    pattern: Optional[str] = None,
    types: Optional[Iterable[str]] = None,
    exdir: Optional[PathLike] = None,
) -> pd.DataFrame:
    """Port of `twbx_extract_files()`."""
    import re as _re

    if not twbx_path or not os.path.exists(twbx_path):
        raise FileNotFoundError(f"File not found: {twbx_path}")
    twbx_path = os.fspath(twbx_path)

    man = twbx_list(twbx_path)
    sel = man
    if types is not None:
        sel = sel[sel["type"].isin(list(types))]
    if pattern is not None:
        sel = sel[sel["name"].str.contains(pattern, regex=True, na=False)]
    if files is not None:
        sel = sel[sel["name"].isin(list(files))]

    if sel.empty:
        return pd.DataFrame(columns=["name", "out_path", "type"])

    made_dir = exdir is None
    if made_dir:
        exdir = tempfile.mkdtemp(prefix="twbx_extract_")   # unpredictable and private, see extract_twb_from_twbx()
    exdir = os.fspath(exdir)
    try:
        os.makedirs(exdir, exist_ok=True)
        with zipfile.ZipFile(twbx_path) as zf:
            check_package(zf)
            # extract() returns the sanitized destination path -- see the
            # comment in extract_twb_from_twbx() for why os.path.join(exdir, n)
            # would diverge from it for a member name containing '..'.
            out_paths = [zf.extract(name, exdir) for name in sel["name"]]
    except BaseException:
        if made_dir:
            shutil.rmtree(exdir, ignore_errors=True)
        raise

    return pd.DataFrame(
        {
            "name": sel["name"].tolist(),
            "type": sel["type"].tolist(),
            "out_path": out_paths,
        }
    )


def load_workbook_xml(path: PathLike) -> etree._ElementTree:
    """Load a .twb/.twbx path into a parsed lxml ElementTree."""
    path = os.fspath(path)
    ext = Path(path).suffix.lower().lstrip(".")
    if ext == "twbx":
        return read_twb_from_twbx(path)["xml_doc"]
    elif ext == "twb":
        twb_path = path
    else:
        raise InputError(f"Unsupported file type: {ext}")

    if not os.path.exists(twb_path):
        raise FileNotFoundError(f"File not found: {twb_path}")

    return parse_file(twb_path)
