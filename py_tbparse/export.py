"""Export a workbook as one zip: tables, data dictionary, audit findings and a manifest. INTERNAL.

Not in `__all__` and not in docs/api.md until the CLI ships. Layout (fixed order)::

    README.md
    dictionary.md
    tables/<name>.csv, tables/<name>.json     one pair per data table
    audit/findings.csv, audit/findings.json   every audit rule, whatever a GUI skipped
    manifest.json                             last, because it holds the hash of everything before it

The zip is deterministic: fixed member order, fixed time stamps (1980-01-01) and compression. The only wall-clock
value is `generated_at` in the manifest. Tables are written one at a time, in row chunks, straight into the
zip, so memory does not grow with the table size.

Everything in the workbook is exported as it is: formulas, SQL, connection details, server names and file
paths are NOT masked. `sanitize=True` writes the export from a sanitized copy; that is a clean-up, not a guarantee.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import BinaryIO, Iterable, Optional, Union

from ._formats import iter_csv_chunks, iter_json_chunks
from ._tables import TABLE_SPECS
from .docgen import workbook_markdown
from .parser import TwbParser
from .sanitize import sanitize as _sanitize
from .workbook_audit import audit as _audit, audit_rule_ids

EXPORT_FORMAT_VERSION = 1
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
_COMPRESSLEVEL = 6

SENSITIVE_NOTICE = (
    "This export contains formulas, SQL, connection details, server names and file paths exactly as they are "
    "in the workbook, unmasked. Treat it like the workbook itself and review it before you share it."
)

SANITIZE_CAVEATS = [
    "Titles, field and table names, formulas and the user names inside them, parameter values and text boxes "
    "are kept as they are.",
    "Custom and initial SQL became SELECT 1, so the audit of this export differs from the audit of the "
    "original workbook (for example, SQL rules no longer fire).",
    "Sanitizing is a clean-up, not a guarantee: review the files before you share them.",
]


@dataclass(frozen=True)
class ExportOptions:
    sanitize: bool = False
    include_parameters: bool = True
    include_inferred: bool = True
    generated_at: Optional[datetime] = None   # tests inject it; default is now (UTC, whole seconds)


def _tool_version() -> str:
    from . import __version__
    return __version__


def _stamp(moment: Optional[datetime]) -> str:
    if moment is None:
        moment = datetime.now(timezone.utc)
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _load(path: str) -> TwbParser:
    return TwbParser(path)


def _source_file(parser: TwbParser) -> str:
    return parser.twbx_path or parser.path


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _readme(manifest_source: dict, sanitized: bool) -> str:
    lines = [
        "# Workbook export",
        "",
        f"This zip is an export of the Tableau workbook `{manifest_source['file_name']}`, made by py-tbparse.",
        "",
        "## Read this before you share it",
        "",
        SENSITIVE_NOTICE,
        "",
    ]
    if sanitized:
        lines += ["This export was made from a sanitized copy of the workbook (\"Sanitize first\"). Caveats:", ""]
        lines += [f"- {c}" for c in SANITIZE_CAVEATS]
        lines.append("")
    lines += [
        "## What is in it",
        "",
        "- `manifest.json`: the tool and format version, the source workbook (file name, size, SHA-256), every "
        "file in this zip with its row count, columns and SHA-256, and the audit rules that ran. It is the last "
        "member of the zip because it holds the hash of all the others.",
        "- `dictionary.md`: the data dictionary, the same page `py-tbparse docs` writes.",
        "- `tables/<name>.csv` and `tables/<name>.json`: every data table of the workbook. CSV is UTF-8 with a "
        "byte order mark, comma separated, with CRLF line ends. JSON is a list of row objects. A table with "
        "no rows is still there (CSV header only, JSON `[]`).",
        "- `audit/findings.csv` and `audit/findings.json`: the findings of all audit rules.",
        "",
        "Only the workbook XML was read. For a `.twbx`, the other files in the package (extracts, images) are "
        "listed in the manifest and not copied.",
        "",
    ]
    return "\n".join(lines)


class _Writer:
    """Adds members to the zip with fixed metadata and records name, size and SHA-256 of each."""

    def __init__(self, zf: zipfile.ZipFile):
        self.zf = zf
        self.entries: list[dict] = []

    def _info(self, name: str) -> zipfile.ZipInfo:
        info = zipfile.ZipInfo(name, date_time=_ZIP_TIME)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        info.create_system = 3
        return info

    def add(self, name: str, chunks: Iterable[bytes], kind: str, *, table: Optional[str] = None,
            rows: Optional[int] = None, columns: Optional[list] = None, record: bool = True) -> None:
        h = hashlib.sha256()
        size = 0
        with self.zf.open(self._info(name), "w", force_zip64=True) as out:
            for block in chunks:
                out.write(block)
                h.update(block)
                size += len(block)
        if record:
            entry = {"path": name, "kind": kind, "rows": rows, "columns": columns,
                     "size_bytes": size, "sha256": h.hexdigest()}
            if table is not None:
                entry["table"] = table
            self.entries.append(entry)


def _write_frame(w: _Writer, base: str, df, kind: str, table: str) -> None:
    columns = [str(c) for c in df.columns]
    rows = int(len(df))
    w.add(f"{base}.csv", iter_csv_chunks(df, bom=True, newline="\r\n"), kind, table=table, rows=rows, columns=columns)
    w.add(f"{base}.json", iter_json_chunks(df), kind, table=table, rows=rows, columns=columns)


def table_names() -> list:
    """The tables an export holds: every data table (no validate, graph or the table list), in registry order."""
    return list(TABLE_SPECS)


def write_export(source: Union[TwbParser, str, os.PathLike], fileobj: BinaryIO,
                 options: ExportOptions = ExportOptions()) -> dict:
    """Write the export zip of a workbook (a path or a `TwbParser`) to `fileobj`; return the manifest dict.

    `fileobj` must be a real, seekable binary file (an open file, `tempfile.TemporaryFile()` or `BytesIO`; not a
    `SpooledTemporaryFile`, which Python 3.9's `zipfile` does not accept reliably). With `options.sanitize` the
    tables, dictionary and audit come from a sanitized copy made in a temporary folder that is removed again,
    also when something fails; the source name, size and hash stay those of the original file."""
    original = source if isinstance(source, TwbParser) else _load(os.fspath(source))
    src_path = _source_file(original)
    src_name = os.path.basename(src_path)
    kind = "twbx" if original.twbx_path else "twb"
    members = []
    if original.twbx_path:
        for _, row in original.twbx_manifest.iterrows():
            if row["name"] != original.twb_name:
                members.append({"name": str(row["name"]), "size_bytes": int(row["size_bytes"])})
    source_info = {"file_name": src_name, "kind": kind, "size_bytes": os.path.getsize(src_path),
                   "sha256": _file_sha256(src_path), "package_members": members}
    generated_at = _stamp(options.generated_at)

    tmp = tempfile.TemporaryDirectory(prefix="tbparse-export-") if options.sanitize else None
    try:
        parser = original
        san_report: dict = {}
        if tmp is not None:
            copy = os.path.join(tmp.name, src_name)
            _sanitize(original, copy, report=san_report)
            parser = _load(copy)
        manifest = _build(parser, fileobj, options, source_info, generated_at, san_report)
    finally:
        if tmp is not None:
            tmp.cleanup()
    return manifest


def _build(parser: TwbParser, fileobj: BinaryIO, options: ExportOptions, source_info: dict, generated_at: str,
           san_report: dict) -> dict:
    sanitized = options.sanitize
    with zipfile.ZipFile(fileobj, "w", zipfile.ZIP_DEFLATED, compresslevel=_COMPRESSLEVEL) as zf:
        w = _Writer(zf)
        w.add("README.md", [_readme(source_info, sanitized).encode("utf-8")], "readme")
        w.add("dictionary.md", [workbook_markdown(parser).encode("utf-8")], "dictionary")
        for name, spec in TABLE_SPECS.items():
            if name == "inferred-relationships" and not options.include_inferred:
                continue
            df = spec(parser, include_parameters=options.include_parameters)
            _write_frame(w, f"tables/{name}", df, "table", name)
            del df
        findings = _audit(parser)            # every rule: no skip list, whatever a GUI hides
        _write_frame(w, "audit/findings", findings, "audit", "findings")
        n_findings = int(len(findings))
        del findings
        manifest = {
            "schema_version": EXPORT_FORMAT_VERSION,
            "tool": {"name": "py-tbparse", "version": _tool_version()},
            "generated_at": generated_at,
            "source": source_info,
            "options": {"sanitize": sanitized, "include_parameters": options.include_parameters,
                        "include_inferred": options.include_inferred},
            "sanitized": sanitized,
            "sensitive_content": SENSITIVE_NOTICE,
            "files": w.entries,
            "audit": {"rules_run": audit_rule_ids(), "findings": n_findings, "sanitized_input": sanitized},
        }
        if sanitized:
            manifest["sanitize"] = {"applied": True, "removed": dict(san_report.get("removed", {})),
                                    "caveats": SANITIZE_CAVEATS}
        text = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        w.add("manifest.json", [text.encode("utf-8")], "manifest", record=False)
    return manifest


# ----- download name -----------------------------------------------------------------------------

_RESERVED = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
             "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}
_BAD_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]+')
_MAX_STEM = 100        # bytes of UTF-8, so the whole name stays well under the 255-byte file name limit


def default_zip_name(workbook_name: str, *, today: Optional[date] = None) -> str:
    """The download name `<workbook-name>-export-<date>.zip`. Always a plain file name: folders, `..`, NUL and
    other control or Windows-forbidden characters are removed, a Windows reserved name (`CON`, `NUL`...) gets a
    leading underscore, a very long name is cut to 100 UTF-8 bytes, an empty one becomes `workbook`."""
    name = str(workbook_name).replace("\x00", "")
    name = re.split(r"[\\/]", name)[-1]                  # the last path part only
    stem = name
    for ext in (".twbx", ".twb"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    stem = _BAD_CHARS.sub("_", stem).strip(" .")
    stem = re.sub(r"\.{2,}", ".", stem)
    stem = stem.encode("utf-8")[:_MAX_STEM].decode("utf-8", "ignore").rstrip(" .")   # bytes, never half a character
    if not stem or set(stem) <= {"_"}:
        stem = "workbook"
    if stem.split(".")[0].upper() in _RESERVED:
        stem = "_" + stem
    day = (today or datetime.now(timezone.utc).date()).isoformat()
    return f"{stem}-export-{day}.zip"
