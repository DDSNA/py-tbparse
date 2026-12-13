"""Colour palette libraries (WP7, first slice) and, read side only so far, fonts and formatting rules (slice 2a).

Read named custom colour palettes from a workbook (`<preferences><color-palette>`), a `Preferences.tps` or a
`*.style.json` file; write them into a new `Preferences.tps`, a style file, or a copy of a workbook.

Slice 2a adds the version 2 style file (`fonts`, `workbook_rules`, `dashboard`, `sheet_defaults`) and
`extract_style`, which reads name-free fonts, workbook style rules and dashboard zone styles by role out of a
workbook. Nothing writes formatting onto a workbook yet (2b and later; plan: docs/wp7-style-plan-slice2.md).

What this does and does not do (design: docs/wp7-style-plan.md, evidence: docs/style-model.md):

* It makes palettes *selectable in the colour picker*. It recolours nothing: colours already in use are written
  per value into the datasource `mark` encodings, and this module never touches those.
* No input file is ever modified. Output goes to a new file; an existing `Preferences.tps` is never replaced.
* Nothing written here has been opened in Tableau. The `.tps` shape comes from Tableau's help page and from the
  `<preferences>` block of three corpus workbooks.
"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Iterable, Optional, Union

import pandas as pd
from lxml import etree

from .errors import InputError, OutputRefusedError, RefusedError, UsageError
from . import _output
from . import templates as _templates
from ._xml import PathLike, PyTbparseError, parse_bytes, parse_file
from .parser import TwbParser
from .rename import _serialize_workbook

# What the palette functions take as palettes: records, a style dict, a path or workbook, or a list of those.
_Palettes = Union[PathLike, TwbParser, dict, list]


class StyleError(PyTbparseError):
    """A palette, style file or import cannot be read or done as asked."""


class StyleClashError(StyleError, RefusedError):
    """A palette or format is already in the target with another value and `on_clash='fail'` refuses it (exit code 5)."""


class StyleUsageError(StyleError, UsageError):
    """The output name is wrong, known without opening a file (exit code 2)."""


class StyleReadError(StyleError, InputError):
    """A style or `.tps` file that cannot be parsed at all: not JSON, not XML, or not a `Preferences.tps` (exit code 4).
    A file that parses but breaks the style schema raises a plain `StyleError`, which `check_style_file` reports as a problem."""


STYLE_FORMAT = "py-tbparse-style"
STYLE_VERSION = 3               # the newest version this module reads; 1, 2 and 3 are accepted (3 only holds `title_runs`)
FORMATTED_VERSION = 2           # what `make_style` writes while only the four older formatting sections are filled
PALETTE_ONLY_VERSION = 1        # what `make_style` writes while no formatting section is filled
FORMAT_SCOPES = ("workbook", "dashboards", "sheets", "titles")
DEFAULT_FORMAT_SCOPES = ("workbook", "dashboards")     # what every command uses unless told otherwise (titles and sheets are opt-in)
FORMAT_COLUMNS = ["source", "section", "where", "attr", "scope", "value", "note"]
PALETTE_TYPES = ("regular", "ordered-sequential", "ordered-diverging")
CLASH_POLICIES = ("fail", "skip", "rename", "replace")
PALETTE_COLUMNS = ["source", "name", "type", "n_colors", "colors", "status", "reason"]
PALETTE_COLUMNS_INLINE = PALETTE_COLUMNS + ["origin", "sheet", "field"]     # `palettes_table(..., include_inline=True)`
PLAN_COLUMNS = ["name", "type", "n_colors", "action", "target_name", "reason"]

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_COLOR = re.compile(r"#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?")
_ATTR_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")
_TOP_KEYS = {"format", "version", "name", "description", "created", "py_tbparse_version", "sources", "palettes"}
FORMAT_SECTIONS = ("fonts", "workbook_rules", "dashboard", "sheet_defaults", "title_runs")
_PALETTE_KEYS = {"name", "type", "colors", "attrs"}
_SHOWN_BY_TABLEAU = 20          # Edit Colors shows at most 20 (help page)
_SOURCE_SUFFIXES = (".twb", ".twbx", ".tps")


# ------------------------------------------------------------- validation --

def _key(p: dict) -> tuple:
    """Identity of a palette: name, type and colours (case-insensitive, ordered). `attrs` do not count."""
    return (p["name"], p["type"], tuple(c.upper() for c in p["colors"]))


def _problem(p: dict) -> tuple[Optional[str], list[str]]:
    """(why the palette cannot be used or None, warnings)."""
    name, typ, colors = p.get("name"), p.get("type"), p.get("colors")
    if not isinstance(name, str) or not name.strip():
        return "the palette has no name", []
    if typ not in PALETTE_TYPES:
        return f"type {typ!r} is not one of {', '.join(PALETTE_TYPES)}", []
    if not isinstance(colors, list) or not colors:
        return "the palette has no colours", []
    bad = [c for c in colors if not isinstance(c, str) or not _COLOR.fullmatch(c)]
    if bad:
        return f"colour {bad[0]!r} is not #RRGGBB (or #RRGGBBAA)", []
    attrs = p.get("attrs", {})
    if not isinstance(attrs, dict):
        return "attrs must be an object", []
    for k, v in attrs.items():
        if not isinstance(k, str) or not _ATTR_NAME.fullmatch(k) or k in ("name", "type") or not isinstance(v, str):
            return f"attribute {k!r} cannot be written", []
    warnings = []
    if any(len(c) == 9 for c in colors):
        warnings.append("alpha not confirmed for .tps")
    if len(colors) > _SHOWN_BY_TABLEAU:
        warnings.append(f"more than {_SHOWN_BY_TABLEAU} colours: Tableau shows the first {_SHOWN_BY_TABLEAU}")
    return None, warnings


def _clean(p: dict) -> dict:
    return {"name": p["name"], "type": p["type"], "colors": list(p["colors"]), "attrs": dict(p.get("attrs") or {})}


# ---------------------------------------------------------------- reading --

def _label(source) -> str:
    if isinstance(source, TwbParser):
        return Path(source.twbx_path or source.path).name
    return Path(source).name


def _from_element(el) -> dict:
    return {
        "name": el.get("name"),
        "type": el.get("type"),
        "colors": [(c.text or "").strip() for c in el.findall("color")],
        "attrs": {k: v for k, v in el.attrib.items() if k not in ("name", "type")},
    }


def _parse_tps(path):
    try:
        tree = parse_file(path)
    except etree.XMLSyntaxError as e:
        raise StyleReadError(f"{path} is not XML: {e}") from e
    if tree.getroot().tag != "workbook":
        raise StyleReadError(f"{path} is not a Preferences.tps (the root is <{tree.getroot().tag}>, not <workbook>)")
    return tree


def _collect(source, include_inline: bool = False) -> list[dict]:
    """Every palette of one source, valid or not: dicts with name/type/colors/attrs, source, status, reason.
    With `include_inline` (workbooks only) the colour ramps inside sheets follow the named palettes, and every
    record also carries `origin`, `sheet` and `field`."""
    label = _label(source)
    doc = None
    if isinstance(source, TwbParser):
        doc = source.xml_doc
        raw = [_from_element(e) for e in doc.xpath("/workbook/preferences/color-palette")]
    else:
        suffix = Path(source).suffix.lower()
        if str(source).lower().endswith(".style.json"):
            raw = load_style(source)["palettes"]
        elif suffix in (".twb", ".twbx"):
            source = TwbParser(str(source))
            doc = source.xml_doc
            raw = [_from_element(e) for e in doc.xpath("/workbook/preferences/color-palette")]
        elif suffix == ".tps":
            if not Path(source).exists():
                raise FileNotFoundError(f"File not found: {source}")
            raw = [_from_element(e) for e in _parse_tps(source).xpath("/workbook/preferences/color-palette")]
        else:
            raise StyleError(f"{label}: expected a .twb, .twbx, .tps or .style.json file")
    records = _classify(raw, label)
    if not include_inline:
        return records
    origin = "workbook" if doc is not None else "file"
    records = [{**r, "origin": origin, "sheet": "", "field": ""} for r in records]
    if doc is not None:
        stem = Path(source.twbx_path or source.path).stem
        records += _inline_records(doc, label, stem, records)
    return records


# ------------------------------------------------------------ inline ramps --

# Settings of an <encoding> that are not part of a palette (spec section 3.3, Q5): dropped on export and counted.
_RAMP_SETTINGS = ("reverse", "num-steps", "center", "min", "max", "symmetric")
_DERIVED = re.compile(r"[a-z]{2,6}:(.+):[a-z]{1,3}\d*")
_CALC_NAME = re.compile(r"Calculation_\d+")
_BRACKETED = re.compile(r"\[([^\]]*)\]")


def _tidy_name(text: str) -> str:
    """Control characters removed, whitespace collapsed; nothing else changes."""
    return " ".join(_CONTROL.sub("", text).split())


def _ramp_settings(enc) -> list[str]:
    out = []
    for k in _RAMP_SETTINGS:
        v = enc.get(k)
        if v is None or v == "":
            continue
        if k in ("reverse", "symmetric") and v.lower() != "true":
            continue
        out.append(k)
    return out


def _field_parts(field: Optional[str]) -> Optional[tuple[str, str]]:
    """(datasource name, bare field name) of `[datasource].[field]`, a derivation prefix and suffix stripped
    (`none:Calculation_1:nk` gives `Calculation_1`); None when the text does not have that form."""
    parts = _BRACKETED.findall(field or "")
    if len(parts) < 2 or not parts[0] or not parts[-1]:
        return None
    bare = parts[-1]
    m = _DERIVED.fullmatch(bare)
    return parts[0], (m.group(1) if m else bare)


def _caption(doc, ds: str, bare: str) -> Optional[str]:
    for d in doc.xpath("/workbook/datasources/datasource[@name=$n]", n=ds):
        for pattern in ("./column[@name=$c]", ".//column[@name=$c]"):
            for col in d.xpath(pattern, c=f"[{bare}]"):
                if (col.get("caption") or "").strip():
                    return col.get("caption")
    return None


def _inline_records(doc, label: str, stem: str, named: list[dict]) -> list[dict]:
    """The colour ramps inside sheets (`<color-palette>` directly under an `<encoding>`) as palette records, in
    document order, with a generated name (docs/specs/wp7-1b-ramps-to-palettes.md section 3.3). The same ramp
    seen again is a `duplicate` and is not exported twice (`_skip`)."""
    taken = {r["name"]: _key(r)[1:] for r in named if r["status"] in ("ok", "warning")}
    seen: dict = {}
    out = []
    for n, el in enumerate(doc.xpath("/workbook//encoding/color-palette"), start=1):
        p = _from_element(el)
        ws = el.xpath("ancestor::worksheet[1]/@name")
        enc = el.getparent()
        sheet, field = (ws[0] if ws else ""), enc.get("field") or ""
        parts = _field_parts(field)
        if (p["name"] or "").strip():
            base = _tidy_name(p["name"])
        elif parts is None:
            base = _tidy_name(f"{stem} ramp {n}")
        else:
            cap = _caption(doc, *parts)
            what = cap if cap else (sheet if _CALC_NAME.fullmatch(parts[1]) and sheet else parts[1])
            base = _tidy_name(f"{stem} {what} ramp")
        rec = {**p, "name": base, "source": label, "origin": "inline", "sheet": sheet, "field": field,
               "settings": _ramp_settings(enc)}
        reason, warnings = _problem(rec)
        if reason is not None:
            out.append({**rec, "status": "invalid", "reason": reason})
            continue
        ident = _key(rec)[1:]
        if ident in seen:
            out.append({**rec, "name": seen[ident], "status": "duplicate", "_skip": True,
                        "reason": "the same ramp as an earlier one; kept once"})
            continue
        name, k = base, 2
        while name in taken and taken[name] != ident:
            name, k = f"{base} ({k})", k + 1
        rec["name"] = name
        if name in taken:
            out.append({**rec, "status": "duplicate", "_skip": True,
                        "reason": "the same colours as a palette of this workbook with this name"})
            continue
        taken[name] = ident
        seen[ident] = name
        out.append({**rec, "status": "warning" if warnings else "ok", "reason": "; ".join(warnings)})
    return out


def _classify(raw: list[dict], label: str) -> list[dict]:
    """Give each raw palette a status (ok, warning, duplicate, invalid) and a reason."""
    out, seen = [], {}
    for p in raw:
        reason, warnings = _problem(p)
        status = "ok"
        if reason is None and p["name"] in seen:
            if seen[p["name"]] == _key(p):
                out.append({**p, "source": label, "status": "duplicate", "_skip": True,
                            "reason": "listed twice with the same definition; kept once"})
                continue
            reason = "same name as an earlier palette with different colours"
        if reason is not None:
            status = "invalid"
        else:
            seen[p["name"]] = _key(p)
            if warnings:
                status = "warning"
        out.append({**p, "source": label, "status": status, "reason": reason or "; ".join(warnings)})
    return out


def palette_records(source: Union[PathLike, TwbParser], include_inline: bool = False) -> list[dict]:
    """Every palette of a source (path or `TwbParser`), valid or not, as records with `status` (ok, warning,
    duplicate, invalid) and `reason`; `palette_problems` turns them into `check` lines. With `include_inline`
    (workbooks only) the colour ramps inside sheets follow, with a generated name, `origin` (`inline`), `sheet`
    and `field`."""
    return _collect(source, include_inline)


def inline_ramps(source: Union[PathLike, TwbParser]) -> list[dict]:
    """The colour ramps written inside the sheets of a workbook, in document order, as records: `name` (the
    generated palette name), `type`, `colors`, `attrs`, `status` (ok, warning, duplicate, invalid), `reason`,
    `sheet`, `field` and `settings` (the encoding settings that are not part of a palette: reverse, num-steps,
    center, min, max, symmetric). A `.tps` or `.style.json` holds none and gives an empty list."""
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in _collect(source, True) if r["origin"] == "inline"]


def palettes_from_bytes(data: bytes, filename: str) -> list[dict]:
    """Palette records read from the bytes of an uploaded `*.style.json` or `.tps` (decided by `filename`), without
    touching disk. Same records as `import_palettes` reads from a path (`name`, `type`, `colors`, `attrs`, plus
    `source`, `status`, `reason`); pass them as `palettes` to `plan_palette_import` or `build_with_palettes`."""
    label = Path(filename).name
    lower = label.lower()
    if lower.endswith(".style.json"):
        try:
            style = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise StyleError(f"{label} is not JSON: {e}") from e
        raw = _check_style(style)["palettes"]
    elif lower.endswith(".tps"):
        try:
            root = parse_bytes(data)
        except etree.XMLSyntaxError as e:
            raise StyleError(f"{label} is not XML: {e}") from e
        if root.tag != "workbook":
            raise StyleError(f"{label} is not a Preferences.tps (the root is <{root.tag}>, not <workbook>)")
        raw = [_from_element(e) for e in root.xpath("/workbook/preferences/color-palette")]
    else:
        raise StyleError(f"{label}: expected a .style.json or .tps file")
    return [r for r in _classify(raw, label) if not r.get("_skip")]


def style_from_bytes(data: bytes, filename: str) -> dict:
    """The checked style dict (version 1 or 2) read from the bytes of an uploaded `*.style.json`, without touching
    disk; pass it as `style` to `plan_style` or `build_styled`. A `.tps` holds palettes only and is refused."""
    label = Path(filename).name
    lower = label.lower()
    if lower.endswith(".tps"):
        raise StyleError("a .tps holds palettes only; use a .style.json for formatting")
    if not lower.endswith(".style.json"):
        raise StyleError(f"{label}: expected a .style.json file")
    try:
        style = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise StyleError(f"{label} is not JSON: {e}") from e
    return _check_style(style)


def read_palettes(source: Union[str, os.PathLike, TwbParser], report: Optional[dict] = None, include_inline: bool = False) -> list[dict]:
    """The usable palettes of a workbook, `Preferences.tps` or `*.style.json`, in file order, as dicts with
    `name`, `type`, `colors` (exact text) and `attrs` (every other attribute, verbatim). A palette that cannot be
    used (no name, unknown type, no colours, a colour that is not hex) is left out and named in `report`:
    `found`, `invalid` and `warnings` (lists of names). With `include_inline=True` the colour ramps inside a
    workbook's sheets follow the named palettes (generated names; a `.tps` or `.style.json` has none); `report`
    then also has `inline` (see `export_palettes`). The default leaves today's result unchanged."""
    records = _collect(source, include_inline)
    if report is not None:
        report.update(
            found=len(records),
            invalid=[r["name"] or "(no name)" for r in records if r["status"] == "invalid"],
            warnings=[r["name"] for r in records if r["status"] in ("warning", "duplicate")],
        )
        if include_inline:
            report["inline"] = _inline_counts(records)
    return [_clean(r) for r in records if r["status"] in ("ok", "warning")]


def _inline_counts(records: list[dict], exported: Optional[list[dict]] = None) -> dict:
    """The `report["inline"]` counts for the ramp records among `records`; `exported` are the ones written."""
    ramps = [r for r in records if r.get("origin") == "inline"]
    done = [r for r in ramps if r["status"] in ("ok", "warning")] if exported is None else exported
    return {"found": len(ramps), "exported": len(done),
            "duplicates": sum(r["status"] == "duplicate" for r in ramps),
            "invalid": sum(r["status"] == "invalid" for r in ramps),
            "warnings": sum(r["status"] == "warning" for r in ramps),
            "settings_dropped": sum(bool(r.get("settings")) for r in done)}


def _row(source: str, p: dict, status: str, reason: str, inline: bool = False) -> dict:
    colors = p.get("colors") if isinstance(p.get("colors"), list) else []
    row = {"source": source, "name": p.get("name") or "", "type": p.get("type") or "", "n_colors": len(colors),
           "colors": " ".join(str(c) for c in colors), "status": status, "reason": reason}
    if inline:
        row.update(origin=p.get("origin", ""), sheet=p.get("sheet", ""), field=p.get("field", ""))
    return row


def palettes_table(source_or_palettes, include_inline: bool = False) -> pd.DataFrame:
    """One row per palette found, `PALETTE_COLUMNS`. Takes a source (path or `TwbParser`), a list of sources,
    or a list of palette dicts (`status` is then `ok`/`warning`/`invalid`). With `include_inline=True` the colour
    ramps inside a workbook's sheets are listed too (`status` may be `duplicate`) and the table has three more
    columns, `PALETTE_COLUMNS_INLINE`: `origin` (`workbook`, `file` or `inline`), `sheet` and `field`."""
    items = source_or_palettes
    if isinstance(items, (str, os.PathLike, TwbParser)):
        items = [items]
    rows = []
    for item in items:
        if isinstance(item, dict):
            reason, warnings = _problem(item)
            rows.append(_row("", item, "invalid" if reason else ("warning" if warnings else "ok"),
                             reason or "; ".join(warnings), include_inline))
        else:
            rows += [_row(r["source"], r, r["status"], r["reason"], include_inline) for r in _collect(item, include_inline)
                     if not r.get("_skip") or r.get("origin") == "inline"]
    return pd.DataFrame(rows, columns=PALETTE_COLUMNS_INLINE if include_inline else PALETTE_COLUMNS)


# ------------------------------------------------------------ style files --

def make_style(palettes: list[dict], name: Optional[str] = None, description: Optional[str] = None,
               sources: Iterable[Union[PathLike, TwbParser]] = (), fonts: Optional[dict] = None,
               workbook_rules: Optional[list] = None, dashboard: Optional[dict] = None,
               sheet_defaults: Optional[list] = None, title_runs: Optional[dict] = None) -> dict:
    """A `py-tbparse-style` dict holding `palettes` and, optionally, the formatting sections (`fonts`,
    `workbook_rules`, `dashboard`, `sheet_defaults`, `title_runs`; shapes in docs/styles.md). It is version 1 while
    every formatting section is empty, so palette-only files stay readable by older py-tbparse, and version 2 as
    soon as one holds something; a version 2 dict always carries the four older sections. `title_runs` (the
    formatting attributes of title runs, never any text) makes it version 3, and only then: a file without it keeps
    version 1 or 2, byte for byte as before, and an older py-tbparse refuses a version 3 file with its usual
    "newer than this py-tbparse reads" message."""
    names = set()
    for p in palettes:
        reason, _ = _problem(p)
        if reason:
            raise StyleError(f"palette {p.get('name')!r}: {reason}")
        if p["name"] in names:
            raise StyleError(f"two palettes are called {p['name']!r}")
        names.add(p["name"])
    sections = {"fonts": fonts or {}, "workbook_rules": workbook_rules or [],
                "dashboard": dashboard or {}, "sheet_defaults": sheet_defaults or []}
    formatted = any(sections.values())
    titled = bool(title_runs)
    if titled:
        sections["title_runs"] = title_runs
    style = {
        "format": STYLE_FORMAT,
        "version": STYLE_VERSION if titled else (FORMATTED_VERSION if formatted else PALETTE_ONLY_VERSION),
        "name": name or "palettes",
        "description": description or "",
        "created": _templates._now(),
        "py_tbparse_version": _templates._version(),
        "sources": [str(s) for s in sources],
        "palettes": [_clean(p) for p in palettes],
    }
    if formatted or titled:
        style.update(copy.deepcopy(sections))
        _check_formats(style)
    return style


def _check_style(style) -> dict:
    if not isinstance(style, dict):
        raise StyleError("a style file holds one JSON object")
    if style.get("format") != STYLE_FORMAT:
        raise StyleError(f"not a style file (format is {style.get('format')!r}, expected {STYLE_FORMAT!r})")
    version = style.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise StyleError(f"bad style version {version!r}")
    if version > STYLE_VERSION:
        raise StyleError(f"style file version {version} is newer than this py-tbparse reads (version {STYLE_VERSION})")
    older = set(FORMAT_SECTIONS) - {"title_runs"}
    allowed = _TOP_KEYS | (older if version >= 2 else set()) | ({"title_runs"} if version >= 3 else set())
    unknown = sorted(set(style) - allowed)
    if unknown:
        late = [k for k in unknown if k in FORMAT_SECTIONS]
        need = 3 if late == ["title_runs"] else 2
        hint = f" ({', '.join(late)} need style version {need}; this file says version {version})" if late else ""
        raise StyleError(f"unknown key in style file: {', '.join(unknown)}{hint}")
    palettes = style.get("palettes")
    if not isinstance(palettes, list):
        raise StyleError("a style file needs a `palettes` list")
    names = set()
    for p in palettes:
        if not isinstance(p, dict) or set(p) - _PALETTE_KEYS:
            raise StyleError(f"a palette holds only {', '.join(sorted(_PALETTE_KEYS))}: {p!r}")
        reason, _ = _problem(p)
        if reason:
            raise StyleError(f"palette {p.get('name')!r}: {reason}")
        if p["name"] in names:
            raise StyleError(f"two palettes are called {p['name']!r}")
        names.add(p["name"])
    if version >= 2:
        _check_formats(style)
    return style


def _open_new(path: Path, data: bytes, overwrite: bool) -> None:
    if path.exists() and path.name.lower() == "preferences.tps":
        raise OutputRefusedError(f"refusing to write over {path}: write a new file and copy it into place yourself")
    _output.write_new(path, data, overwrite)     # refuses an existing file; overwrite is atomic


def save_style(style: dict, path: Union[str, os.PathLike], overwrite: bool = False) -> str:
    """Write a style dict as JSON (UTF-8, indent 2, sorted keys). An existing file is kept unless `overwrite`."""
    _check_style(style)
    text = json.dumps(style, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    _open_new(Path(path), text.encode("utf-8"), overwrite)
    return str(path)


def _is_same_file(out: Path, source: Path) -> bool:
    """Whether `out` is the input: the same path, or (when `out` exists) the same file, e.g. a hard link."""
    return _output.is_same_file(out, source)


def load_style(path: Union[str, os.PathLike]) -> dict:
    """Read and check a `*.style.json` file. Raises `StyleError` for anything but a valid version 1 or 2 file."""
    try:
        with open(path, encoding="utf-8-sig") as fh:
            style = json.load(fh)
    except json.JSONDecodeError as e:
        raise StyleReadError(f"{path} is not JSON: {e}") from e
    return _check_style(style)


# ---------------------------------------------------------------- writing --

def _palette_el(p: dict):
    el = etree.Element("color-palette")
    el.set("name", p["name"])
    el.set("type", p["type"])
    for k in sorted(p.get("attrs") or {}):
        el.set(k, p["attrs"][k])
    for c in p["colors"]:
        etree.SubElement(el, "color").text = c
    return el


def tps_bytes(palettes: list[dict]) -> bytes:
    """A fresh `Preferences.tps` holding `palettes`."""
    for p in palettes:
        reason, _ = _problem(p)
        if reason:
            raise StyleError(f"palette {p.get('name')!r}: {reason}")
    root = etree.Element("workbook")
    prefs = etree.SubElement(root, "preferences")
    for p in palettes:
        prefs.append(_palette_el(p))
    etree.indent(root, space="  ")
    return etree.tostring(root, xml_declaration=True, encoding="utf-8")


def _indent_of(el) -> Optional[str]:
    """The whitespace that starts `el`'s line, or None if the file is not indented."""
    prev = el.getprevious()
    before = prev.tail if prev is not None else el.getparent().text
    if before and "\n" in before:
        return before.rsplit("\n", 1)[1]
    return None


def _indent_new(el, indent: Optional[str]) -> None:
    """Indent the children of a freshly built `el` that starts at `indent` (None: leave unindented)."""
    if indent is None:
        return
    unit = "  "
    kids = list(el)
    if not kids:
        return
    el.text = "\n" + indent + unit
    for i, k in enumerate(kids):
        k.tail = "\n" + indent + (unit if i < len(kids) - 1 else "")
        _indent_new(k, indent + unit)


def _ensure_preferences(root):
    """The first `/workbook/preferences`, created at the XSD position when missing."""
    found = root.find("preferences")
    if found is not None:
        return found
    prefs = etree.Element("preferences")
    anchors = [c for c in root if c.tag in ("document-format-change-manifest", "repository-location")]
    if anchors:
        last = anchors[-1]
        indent = _indent_of(last)
        prefs.tail = last.tail
        last.addnext(prefs)
        if indent is not None:
            last.tail = "\n" + indent
    else:
        indent = None
        if len(root):
            indent = _indent_of(root[0])
        prefs.tail = root.text if indent is not None else None
        root.insert(0, prefs)
    return prefs


def _place(prefs, new, after) -> None:
    """Put `new` after the child `after` of `prefs` (None: first child), matching the file's indentation."""
    indent = _indent_of(prefs)
    inner = None if indent is None else indent + "  "
    if after is not None and _indent_of(after) is not None:
        inner = _indent_of(after)
    _indent_new(new, inner)
    if after is None:
        if len(prefs) and inner is not None:
            new.tail = "\n" + inner
        else:
            new.tail = None if inner is None else "\n" + indent
        if inner is not None and not prefs.text:
            prefs.text = "\n" + inner
        prefs.insert(0, new)
        return
    new.tail = after.tail
    if after.getnext() is None and inner is not None:
        after.tail = "\n" + inner          # `after` was last: its tail closed <preferences>, the new one takes that
    after.addnext(new)


# --------------------------------------------------------------- planning --

def _incoming(palettes, include_inline: bool = False, skipped: Optional[list] = None) -> list[dict]:
    """Normalise what `palettes` can be -- dicts, a style dict, a path, a parser, or a list of those -- to
    records (name/type/colors/attrs plus `status` and `reason`)."""
    if isinstance(palettes, dict) and "palettes" in palettes:
        palettes = _check_style(palettes)["palettes"]
    if isinstance(palettes, (dict, str, os.PathLike, TwbParser)):
        palettes = [palettes]
    out = []
    for item in palettes:
        if isinstance(item, dict) and "status" in item and "reason" in item:      # a record from `palettes_from_bytes`
            out.append(item)
        elif isinstance(item, dict):
            reason, warnings = _problem(item)
            out.append({**item, "attrs": dict(item.get("attrs") or {}) if isinstance(item.get("attrs"), dict) else {},
                        "source": "", "status": "invalid" if reason else ("warning" if warnings else "ok"),
                        "reason": reason or "; ".join(warnings)})
        else:
            for r in _collect(item, include_inline):
                if not r.get("_skip"):
                    out.append(r)
                elif skipped is not None and r.get("origin") == "inline":
                    skipped.append(r)           # a duplicate ramp: not planned, but counted in the report
    return out


def _plan(existing: list[dict], incoming: list[dict], on_clash: str, select) -> tuple[list[dict], list[dict]]:
    """Decide every palette before anything is written. `existing` is the target's palettes, in order, each a
    dict with name, `key` (identity or None when it is itself invalid) and `slot` (its element index).
    Returns (plan rows, final entries). Entries: {name, key, palette, slot, changed}; a new entry has slot None."""
    if on_clash not in CLASH_POLICIES:
        raise StyleError(f"on_clash must be one of {', '.join(CLASH_POLICIES)}, got {on_clash!r}")
    if select is not None:
        select = list(select)
        have = {r["name"] for r in incoming}
        missing = [n for n in select if n not in have]
        if missing:
            raise StyleError(f"no palette called {', '.join(map(repr, missing))} (found: {', '.join(sorted(map(str, have))) or 'none'})")
        incoming = [r for r in incoming if r["name"] in select]
    entries = [dict(e, palette=None, changed=False) for e in existing]
    rows = []

    def find(name):
        return next((e for e in entries if e["name"] == name), None)

    for r in incoming:
        base = {"name": r.get("name") or "", "type": r.get("type") or "",
                "n_colors": len(r["colors"]) if isinstance(r.get("colors"), list) else 0, "target_name": ""}
        if r["status"] == "invalid":
            rows.append({**base, "action": "invalid", "reason": r["reason"]})
            continue
        p, k, note = _clean(r), _key(r), r["reason"]
        hit = find(p["name"])
        if hit is None:
            lower = next((e["name"] for e in entries if e["name"].lower() == p["name"].lower()), None)
            if lower is not None:
                note = "; ".join(x for x in (note, f"differs only in case from {lower!r}") if x)
            entries.append({"name": p["name"], "key": k, "palette": p, "slot": None, "changed": True})
            rows.append({**base, "action": "add", "target_name": p["name"], "reason": note})
        elif hit["key"] == k:
            rows.append({**base, "action": "skip-identical", "target_name": p["name"], "reason": note})
        elif on_clash == "fail":
            rows.append({**base, "action": "fail", "reason": "a palette with this name and other colours exists"})
        elif on_clash == "skip":
            rows.append({**base, "action": "skip", "target_name": p["name"], "reason": "kept the existing palette"})
        elif on_clash == "replace":
            hit.update(key=k, palette=p, changed=True)
            rows.append({**base, "action": "replace", "target_name": p["name"], "reason": "the existing palette is replaced in place"})
        else:
            n = 2
            while find(f"{p['name']} ({n})") is not None:
                n += 1
            new = f"{p['name']} ({n})"
            entries.append({"name": new, "key": (new,) + k[1:], "palette": {**p, "name": new}, "slot": None, "changed": True})
            rows.append({**base, "action": "rename", "target_name": new, "reason": "same name, other colours"})
    return rows, entries


def _clash_error(rows: list[dict]) -> StyleClashError:
    names = ", ".join(repr(r["name"]) for r in rows if r["action"] == "fail")
    return StyleClashError(
        f"palette name already used with other colours: {names}. Use on_clash='replace' (--on-clash replace) for a "
        "new version of the palette, 'rename' to keep both, or 'skip' to keep the existing one")


def _fill_report(report: Optional[dict], rows: list[dict], entries: list[dict]) -> None:
    if report is None:
        return
    pick = lambda a: [r["name"] for r in rows if r["action"] == a]          # noqa: E731
    report.update(
        added=pick("add"), skipped_identical=pick("skip-identical"), skipped=pick("skip"),
        renamed=[f"{r['name']} -> {r['target_name']}" for r in rows if r["action"] == "rename"],
        replaced=pick("replace"), invalid=pick("invalid"),
        warnings=[f"{r['name']}: {r['reason']}" for r in rows if r["reason"] and r["action"] in ("add", "skip-identical")],
    )
    report["counts"] = {k: len(report[k]) for k in ("added", "skipped_identical", "skipped", "renamed", "replaced", "invalid", "warnings")}


def _target(target) -> tuple[str, Optional[TwbParser], Path]:
    """(kind, parser or None, path of the file) for a target: `.tps`, or a workbook."""
    if isinstance(target, TwbParser):
        return "workbook", target, Path(target.twbx_path or target.path)
    path = Path(target)
    suffix = path.suffix.lower()
    if suffix == ".tps":
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        return "tps", None, path
    if suffix in (".twb", ".twbx"):
        return "workbook", TwbParser(str(path)), path
    raise StyleError(f"the target must be a .tps, .twb or .twbx file, got {path.name}")


def _existing(root) -> list[dict]:
    out = []
    for i, el in enumerate(root.xpath("/workbook/preferences[1]/color-palette")):
        p = _from_element(el)
        out.append({"name": p["name"] or "", "key": _key(p) if _problem(p)[0] is None else None, "slot": i})
    return out


def _load_target(target):
    kind, parser, path = _target(target)
    doc = _parse_tps(path) if kind == "tps" else parser.xml_doc
    return kind, parser, path, doc


def plan_palette_import(target: Union[PathLike, TwbParser], palettes: _Palettes, on_clash: str = "fail", select=None) -> pd.DataFrame:
    """What importing `palettes` into `target` would do, one row per palette (`PLAN_COLUMNS`). Actions: `add`,
    `skip-identical`, `skip`, `rename`, `replace`, `invalid`, and `fail` (a clash under `on_clash="fail"`).
    Nothing is written. A name that differs only in case from another is not a clash; it is noted in `reason`."""
    _, _, _, doc = _load_target(target)
    rows, _ = _plan(_existing(doc.getroot()), _incoming(palettes), on_clash, select)
    return pd.DataFrame(rows, columns=PLAN_COLUMNS)


def _add_palettes_to_doc(doc, palettes: _Palettes, on_clash: str, select, report: Optional[dict]) -> None:
    """Add `palettes` to the `<preferences>` of `doc` in place (the caller passes a copy). A clash under
    `on_clash="fail"` raises `StyleError` before anything changes."""
    root = doc.getroot()
    rows, entries = _plan(_existing(root), _incoming(palettes), on_clash, select)
    if any(r["action"] == "fail" for r in rows):
        raise _clash_error(rows)
    _fill_report(report, rows, entries)
    if any(e["changed"] for e in entries):
        prefs = _ensure_preferences(root)
        for e in entries:
            if not e["changed"]:
                continue
            new = _palette_el(e["palette"])
            if e["slot"] is not None:
                old = prefs.findall("color-palette")[e["slot"]]
                _indent_new(new, _indent_of(old))
                new.tail = old.tail
                prefs.replace(old, new)
            else:
                existing = prefs.findall("color-palette") or prefs.findall("preference")
                _place(prefs, new, existing[-1] if existing else (prefs[-1] if len(prefs) else None))


def build_with_palettes(target: Union[PathLike, TwbParser], palettes: _Palettes, on_clash: str = "fail", select=None, report: Optional[dict] = None) -> bytes:
    """Bytes of a copy of `target` (a `.tps`, `.twb` or `.twbx`) with `palettes` added. Existing content,
    including unknown elements and the workbook's marks and formats, is kept as it is. A `.twbx` keeps every
    other member untouched. With `on_clash="fail"` any clash raises `StyleError` before anything is built."""
    kind, parser, path, doc = _load_target(target)
    doc = copy.deepcopy(doc)
    _add_palettes_to_doc(doc, palettes, on_clash, select, report)
    if kind == "tps":
        return etree.tostring(doc, xml_declaration=True, encoding="utf-8")
    return _serialize_workbook(parser, doc)


def import_palettes(target: Union[PathLike, TwbParser], palettes: _Palettes, output_path: Optional[PathLike] = None, on_clash: str = "fail", select=None,
                    overwrite: bool = False, report: Optional[dict] = None) -> str:
    """Write a copy of `target` with `palettes` added and return its path. `palettes` is a list of dicts, a
    style dict, or a path to anything `read_palettes` reads. The output defaults to `<name>_palettes<ext>` beside
    the target, keeps the target's extension, and is never the input. An existing `Preferences.tps` is never
    replaced, with or without `overwrite`: copy the new file into place yourself."""
    _, _, source = _target(target)
    out = Path(output_path) if output_path else source.with_name(f"{source.stem}_palettes{source.suffix}")
    if out.suffix.lower() != source.suffix.lower():
        raise StyleUsageError(f"output must end in {source.suffix}, got {out.suffix or 'no extension'}")
    if out.exists() and _is_same_file(out, source):
        raise OutputRefusedError(f"refusing to overwrite the input: {out}")
    data = build_with_palettes(target, palettes, on_clash=on_clash, select=select, report=report)
    _open_new(out, data, overwrite)
    return str(out)


def build_export(sources: list, fmt: str, select=None, on_clash: str = "fail", name: Optional[str] = None,
                 report: Optional[dict] = None, include_inline: bool = False) -> bytes:
    """The bytes of a `Preferences.tps` (`fmt="tps"`) or a style file (`fmt="json"`) holding the palettes of
    `sources` (paths, parsers, dicts or records; merged in order, `on_clash` also applies between sources).
    With `include_inline=True` the colour ramps inside the sheets of a workbook source follow that source's
    named palettes (`.tps` and `.style.json` sources are read as before); `report["inline"]` then counts them
    (`found`, `exported`, `duplicates`, `invalid`, `warnings`, `settings_dropped`). Nothing is written."""
    if fmt not in ("tps", "json"):
        raise StyleError("fmt must be 'tps' or 'json'")
    if isinstance(sources, (str, os.PathLike, TwbParser)):
        sources = [sources]
    incoming, dups = [], []
    for s in sources:
        incoming += _incoming(s, include_inline, dups)
    rows, entries = _plan([], incoming, on_clash, select)
    if any(r["action"] == "fail" for r in rows):
        raise _clash_error(rows)
    _fill_report(report, rows, entries)
    if report is not None and include_inline:
        chosen = [r for r in incoming if select is None or r["name"] in list(select)]
        written = [r for r, row in zip(chosen, rows) if r.get("origin") == "inline" and row["action"] in ("add", "rename", "replace")]
        report["inline"] = _inline_counts(chosen + [d for d in dups if select is None or d["name"] in list(select)], written)
    final = [e["palette"] for e in entries]
    if not final:
        raise StyleError("no usable palettes found in " + ", ".join(_label(s) for s in sources if not isinstance(s, (dict, list))))
    if fmt == "tps":
        return tps_bytes(final)
    labels = [_label(s) for s in sources if isinstance(s, (str, os.PathLike, TwbParser))]
    style = make_style(final, name=name, sources=labels)
    _check_style(style)
    return (json.dumps(style, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def export_palettes(sources: list, output_path: PathLike, select=None, on_clash: str = "fail", name: Optional[str] = None,
                    overwrite: bool = False, report: Optional[dict] = None, include_inline: bool = False) -> str:
    """Merge the palettes of `sources` (in argument order; `on_clash` also applies between sources) and write a
    `Preferences.tps` (output ending `.tps`) or a style file (`.style.json`). Never replaces an input or an
    existing `Preferences.tps`. `include_inline` adds the colour ramps inside a workbook's sheets as named
    palettes (see `build_export`); the sheets themselves keep their own ramps."""
    if isinstance(sources, (str, os.PathLike, TwbParser)):
        sources = [sources]
    out = Path(output_path)
    kind = "json" if out.name.lower().endswith(".style.json") else "tps" if out.suffix.lower() == ".tps" else None
    if kind is None:
        raise StyleUsageError(f"the output must end in .tps or .style.json, got {out.name}")
    for s in sources:
        if not isinstance(s, (dict, list)) and out.exists() and not isinstance(s, TwbParser) and _is_same_file(out, Path(s)):
            raise OutputRefusedError(f"refusing to overwrite the input: {out}")
    data = build_export(sources, kind, select=select, on_clash=on_clash, name=name, report=report, include_inline=include_inline)
    _open_new(out, data, overwrite)
    return str(out)


# ------------------------------------------------------------------ check --

def _reason(e: BaseException) -> str:
    return getattr(e, "strerror", None) or str(e)


def check_style_file(path: Union[str, os.PathLike], *, raise_unreadable: bool = False) -> list[str]:
    """Problems in a `.tps` or `.style.json` file; an empty list means nothing was found. A line starting
    `warning:` is worth a look but does not make the file unusable.

    With `raise_unreadable=True` (the command line uses it) a file that cannot be read is an error and not a list
    entry: a missing file raises `InputError`, one that is not JSON, not XML or not a `.tps` raises `StyleReadError`
    (also an `InputError`), a wrong extension raises `StyleUsageError`. Problems inside a readable file stay list entries."""
    path = Path(path)
    if not path.exists():
        if raise_unreadable:
            raise InputError(f"file not found: {path}")
        return [f"file not found: {path}"]
    if path.name.lower().endswith(".style.json"):
        try:
            style = load_style(path)
        except StyleReadError as e:
            if raise_unreadable:
                raise
            return [str(e)]
        except StyleError as e:
            return [str(e)]
        except (OSError, UnicodeDecodeError) as e:   # a folder, no permission, not UTF-8
            if raise_unreadable:
                raise StyleReadError(f"{path}: cannot be read: {_reason(e)}") from e
            raise
        return [f"warning: {w}" for w in style_warnings(style)]
    if path.suffix.lower() != ".tps":
        msg = f"expected a .tps or .style.json file, got {path.name}"
        if raise_unreadable:
            raise StyleUsageError(msg)
        return [msg]
    try:
        records = _collect(path)
    except StyleReadError as e:
        if raise_unreadable:
            raise
        return [str(e)]
    except StyleError as e:
        return [str(e)]
    except (OSError, UnicodeDecodeError) as e:
        if raise_unreadable:
            raise StyleReadError(f"{path}: cannot be read: {_reason(e)}") from e
        raise
    return palette_problems(records)


def palette_problems(records: list[dict]) -> list[str]:
    """The `check` lines for palette records (as `_collect` or `palettes_from_bytes` make them), in the words of
    `check_style_file`; no palette at all is a problem."""
    problems = []
    if not records:
        problems.append("no <color-palette> found under <workbook><preferences>")
    for r in records:
        who = r["name"] or "(no name)"
        if r["status"] == "invalid":
            problems.append(f"palette {who}: {r['reason']}")
        elif r["status"] in ("warning", "duplicate") and r["reason"]:
            problems.append(f"warning: palette {who}: {r['reason']}")
    return problems


# ------------------------------------------------------ formatting (v2) --
#
# One whitelist table for the whole slice: extraction reads only these, the style file may hold only these, and
# the later apply packages write only these. `tests/test_style_formats.py::test_whitelist_matches_xsd` compares
# every name with Tableau's XSD (tests/schemas), so the package never reads the schema itself (plan Q5).

FONT_ELEMENTS = ("all", "worksheet", "title", "tooltip")
FONT_ATTRS = ("font-family", "font-size", "font-weight", "font-style", "color")
WORKBOOK_ELEMENTS = FONT_ELEMENTS
DASHBOARD_ROLES = ("root", "container", "sheet", "title")
ROLE_ATTRS = ("background-color", "border-color", "border-style", "border-width", "margin", "padding")
DASHBOARD_RULE_ELEMENTS = ("dash-title", "dash-subtitle", "dash-text")
SHEET_ELEMENTS = ("header", "label", "title", "worksheet", "cell")
SHEET_ATTRS = FONT_ATTRS + ("background-color", "border-color", "border-style", "border-width", "text-align")
TITLE_KINDS = ("sheet", "dashboard")
# The `<run>` attributes a title copies (XSD `FormattedText-G`; `fontalignment` is deliberately not one of them). Only the
# names and values of these attributes are ever read from a title: its text never is (owner decision 2026-12-12, Q4).
TITLE_RUN_ATTRS = ("fontname", "fontsize", "fontcolor", "bold", "italic", "underline")
FORMAT_SCOPE_ATTRS = ("rows", "cols")           # `scope` of a <format>; the XSD also allows "" (written as no scope)
# `StyleAttribute-ST` of tests/schemas/twb_2026.2.0.xsd, copied. `field` is not an attribute name here and
# `encoding` is not a <format>: neither can be written in a style file.
STYLE_ATTRIBUTES = frozenset((
    "alternate-text", "alt-mark-color", "animation-on", "animation-duration", "animation-style", "aspect",
    "auto-subtitle", "background-color", "background-transparency", "band-size", "band-color", "band-level",
    "body-type", "border-color", "border-color-top", "border-color-right", "border-color-bottom",
    "border-color-left", "border-style", "border-style-top", "border-style-right", "border-style-bottom",
    "border-style-left", "border-width", "border-width-top", "border-width-right", "border-width-bottom",
    "border-width-left", "break-on-special", "cell", "cell-w", "cell-h", "cell-q", "cell-qmark", "color",
    "color-mode", "col-levels", "col-vert-levels", "col-horiz-height", "col-vert-height", "col-height", "col-width",
    "content", "corner-radius", "corner-radius-top-left", "corner-radius-top-right", "corner-radius-bottom-right",
    "corner-radius-bottom-left", "density-color", "density-kernel-size", "density-intensity", "density-max-value",
    "display-field-labels", "display", "display-alternate-text", "div-level", "enabled", "fill-above", "fill-below",
    "fill-color", "fog-bg-color", "fog-desaturation-without-selection", "fog-desaturation-with-selection",
    "font-family", "font-size", "font-style", "font-weight", "geo-area-type", "halign", "halo-color",
    "halo-color-selected", "has-label", "has-fill", "has-stroke", "has-halo", "height", "height-header",
    "highlight-legend", "hnaxis", "hnlabel", "in-tooltip", "line-end", "line-end-size", "line-interpolation",
    "line-marker-position", "line-pattern", "line-pattern-only", "line-visibility", "map", "map-style",
    "map-snap-zoom", "margin", "margin-top", "margin-right", "margin-bottom", "margin-left", "mark-color",
    "mark-transparency", "mark-markers-mode", "mark-labels-show", "mark-labels-mode", "mark-labels-cull",
    "mark-labels-line-first", "mark-labels-line-last", "mark-labels-range-min", "mark-labels-range-max",
    "mark-labels-range-scope", "mark-labels-range-field", "mark-line-pattern", "maxheight", "max-font-size",
    "max-stroke-width", "maxwidth", "middle-stroke-width", "minheight", "min-font-size", "min-stroke-width",
    "minwidth", "nonhighlight-color", "min-length", "min-map-size", "min-size", "omit-on-special", "orientation",
    "padding", "padding-top", "padding-right", "padding-bottom", "padding-left", "palette", "render-fold-reversed",
    "reverse-palette", "rounding", "row-horiz-levels", "row-horiz-width", "row-levels", "row-vert-width",
    "separator", "shape", "show-labels", "show-null-value-warning", "size", "size-bar", "smart-auto-align", "space",
    "stroke-color", "stroke-size", "subtitle", "text-align", "text-align-default", "text-decoration", "text-indent",
    "text-orientation", "text-format", "tick-color", "tick-length", "tick-spacing", "total-label", "title",
    "washout", "width", "width-header", "wrap", "valign", "vertical-align", "vertical-align-default", "vnaxis",
    "vnlabel", "zoom", "whisker-stroke-size", "whisker-stroke-color", "whisker-end", "boxplot-style", "opacity",
))
TABLEAU_FONT_PREFIX = "Tableau "                # faces of the "Tableau *" family ship with Tableau (docs/style-model.md s.4)

_FCP = "_.fcp."
_FORMAT_KEYS = {"attr", "value", "scope"}
_RULE_KEYS = {"element", "formats"}
_DASHBOARD_KEYS = {"background", "roles", "rules"}
_FIELD_LOOKING = re.compile(r"<\[|\[[^\]]*\]|\{\{")      # `<[ds].[field]>`, `[ds]` and `{{token}}` never belong in a title format
_TITLE_BOOL = ("true", "false")


def _walk_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk_strings(k)
            yield from _walk_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_strings(v)


def _check_value(where: str, value) -> None:
    if not isinstance(value, str) or not value.strip():
        raise StyleError(f"{where}: the value must be a non-empty string, got {value!r}")
    if _CONTROL.search(value):
        raise StyleError(f"{where}: the value holds a control character")


def _check_rules(section: str, rules, elements, attrs, scopes_ok: bool, taken: Optional[set] = None) -> None:
    """Validate a list of `{element, formats: [{attr, value, scope?}]}` entries. `taken` is the set of
    (element, attr, scope) keys already used elsewhere (the `fonts` view)."""
    if not isinstance(rules, list):
        raise StyleError(f"{section} must be a list")
    seen = set()
    for i, rule in enumerate(rules):
        here = f"{section}[{i}]"
        if not isinstance(rule, dict) or set(rule) - _RULE_KEYS or set(rule) != _RULE_KEYS:
            raise StyleError(f"{here}: an entry holds exactly element and formats: {rule!r}")
        element = rule["element"]
        if element not in elements:
            raise StyleError(f"{here}: element {element!r} is not one of {', '.join(elements)}")
        if not isinstance(rule["formats"], list) or not rule["formats"]:
            raise StyleError(f"{here}: formats must be a non-empty list")
        for j, f in enumerate(rule["formats"]):
            where = f"{here}.formats[{j}] ({element})"
            if not isinstance(f, dict) or "attr" not in f or "value" not in f or set(f) - _FORMAT_KEYS:
                raise StyleError(f"{where}: a format holds attr, value and optionally scope: {f!r}")
            attr = f["attr"]
            if attr not in attrs:
                raise StyleError(f"{where}: attribute {attr!r} is not allowed here")
            _check_value(where, f["value"])
            scope = f.get("scope", "")
            if scope not in ("",) + FORMAT_SCOPE_ATTRS or (scope and not scopes_ok):
                raise StyleError(f"{where}: scope {scope!r} must be rows or cols")
            key = (element, attr, scope)
            if key in seen:
                raise StyleError(f"{where}: {element}/{attr} is listed twice")
            if taken is not None and key in taken:
                raise StyleError(f"{where}: {element}/{attr} is also in `fonts`; give it in one place only")
            seen.add(key)


def _sheet_attrs() -> frozenset:
    """The attributes a sheet format may hold: `SHEET_ATTRS` and the other `border-*` ones of the XSD."""
    return frozenset(SHEET_ATTRS) | {a for a in STYLE_ATTRIBUTES if a.startswith("border-")}


def _check_formats(style: dict) -> None:
    """Validate the four formatting sections of a version 2 style (missing sections are empty)."""
    for text in _walk_strings({k: style[k] for k in FORMAT_SECTIONS if k in style}):
        if _FCP in text:
            raise StyleError("a style file cannot carry feature-flag (_.fcp.*) content")
    fonts = style.get("fonts", {})
    if not isinstance(fonts, dict):
        raise StyleError("fonts must be an object keyed by element")
    taken = set()
    for element, attrs in fonts.items():
        if element not in FONT_ELEMENTS:
            raise StyleError(f"fonts: element {element!r} is not one of {', '.join(FONT_ELEMENTS)}")
        if not isinstance(attrs, dict) or not attrs:
            raise StyleError(f"fonts.{element}: expected an object of attributes")
        for attr, value in attrs.items():
            if attr not in FONT_ATTRS:
                raise StyleError(f"fonts.{element}: attribute {attr!r} is not one of {', '.join(FONT_ATTRS)}")
            _check_value(f"fonts.{element}.{attr}", value)
            taken.add((element, attr, ""))
    _check_rules("workbook_rules", style.get("workbook_rules", []), WORKBOOK_ELEMENTS, STYLE_ATTRIBUTES, True, taken)
    dash = style.get("dashboard", {})
    if not isinstance(dash, dict) or set(dash) - _DASHBOARD_KEYS:
        raise StyleError(f"dashboard holds only {', '.join(sorted(_DASHBOARD_KEYS))}")
    if "background" in dash:
        _check_value("dashboard.background", dash["background"])
    roles = dash.get("roles", {})
    if not isinstance(roles, dict):
        raise StyleError("dashboard.roles must be an object keyed by role")
    for role, attrs in roles.items():
        if role not in DASHBOARD_ROLES:
            raise StyleError(f"dashboard.roles: role {role!r} is not one of {', '.join(DASHBOARD_ROLES)}")
        if not isinstance(attrs, dict) or not attrs:
            raise StyleError(f"dashboard.roles.{role}: expected an object of attributes")
        for attr, value in attrs.items():
            if attr not in ROLE_ATTRS:
                raise StyleError(f"dashboard.roles.{role}: attribute {attr!r} is not one of {', '.join(ROLE_ATTRS)}")
            _check_value(f"dashboard.roles.{role}.{attr}", value)
    if "background" in dash and "background-color" in roles.get("root", {}):
        raise StyleError("dashboard.background is the root's background-color: set it there or in "
                         "roles.root, not both")
    _check_rules("dashboard.rules", dash.get("rules", []), DASHBOARD_RULE_ELEMENTS, STYLE_ATTRIBUTES, True)
    _check_rules("sheet_defaults", style.get("sheet_defaults", []), SHEET_ELEMENTS, _sheet_attrs(), True)
    if "title_runs" in style:
        _check_title_runs(style["title_runs"])


def title_value_problem(attr: str, value) -> Optional[str]:
    """Why `value` cannot be the `attr` of a title run (None when it can): the value is formatting only, so a string
    that looks like a field or a token, a control character, a colour that is not `#RRGGBB`, a size that is not a whole
    number or a flag other than true or false is refused."""
    if not isinstance(value, str) or not value.strip():
        return "the value must be a non-empty string"
    if _CONTROL.search(value):
        return "the value holds a control character"
    if _FCP in value:
        return "a style file cannot carry feature-flag (_.fcp.*) content"
    if _FIELD_LOOKING.search(value):
        return "the value looks like a field reference or a token; a title format holds no text"
    if attr == "fontcolor" and not _COLOR.fullmatch(value):
        return "fontcolor must be #RRGGBB or #RRGGBBAA"
    if attr == "fontsize" and not value.isdigit():
        return "fontsize must be a whole number"
    if attr in ("bold", "italic", "underline") and value not in _TITLE_BOOL:
        return f"{attr} must be true or false"
    return None


def _check_title_runs(title_runs) -> None:
    """Validate the `title_runs` section: `{kind: {attr: value}}` with kinds from `TITLE_KINDS` and attributes from
    `TITLE_RUN_ATTRS`; nothing else, so a style file cannot carry the text of a title."""
    if not isinstance(title_runs, dict):
        raise StyleError("title_runs must be an object keyed by sheet or dashboard")
    for kind, attrs in title_runs.items():
        if kind not in TITLE_KINDS:
            raise StyleError(f"title_runs: {kind!r} is not one of {', '.join(TITLE_KINDS)}")
        if not isinstance(attrs, dict) or not attrs:
            raise StyleError(f"title_runs.{kind}: expected an object of attributes")
        for attr, value in attrs.items():
            if attr not in TITLE_RUN_ATTRS:
                raise StyleError(f"title_runs.{kind}: attribute {attr!r} is not one of {', '.join(TITLE_RUN_ATTRS)}")
            problem = title_value_problem(attr, value)
            if problem:
                raise StyleError(f"title_runs.{kind}.{attr}: {problem}")


def _style_font_families(style: dict):
    for element, attrs in (style.get("fonts") or {}).items():
        if "font-family" in attrs:
            yield f"fonts/{element}", attrs["font-family"]
    for kind, attrs in (style.get("title_runs") or {}).items():
        if "fontname" in attrs:
            yield f"title_runs/{kind}", attrs["fontname"]
    groups = [("workbook_rules", style.get("workbook_rules") or []),
              ("dashboard.rules", (style.get("dashboard") or {}).get("rules") or []),
              ("sheet_defaults", style.get("sheet_defaults") or [])]
    for section, rules in groups:
        for rule in rules:
            for f in rule["formats"]:
                if f["attr"] == "font-family":
                    yield f"{section}/{rule['element']}", f["value"]


def style_warnings(style: dict) -> list[str]:
    """Things worth a look in a style that is still usable: a font family that is not one of the "Tableau *"
    faces may not exist on the machine that opens the result (what Tableau does then is unverified)."""
    return [f"{where}: font family {family!r} may not exist on the target machine"
            for where, family in _style_font_families(style) if not family.startswith(TABLEAU_FONT_PREFIX)]


# ------------------------------------------------------------ re-export --
# The extraction and apply code lives in `styleformat.py`; every name stays importable from here.
# Last on purpose: `styleformat` imports names defined above.
from .styleformat import (  # noqa: E402,F401
    _modal,
    _zone_role,
    _style_rules,
    _rules_from,
    extract_style,
    _format_rows,
    format_table,
    FORMAT_ACTIONS,
    STYLE_PLAN_COLUMNS,
    FORMAT_CLASH_POLICIES,
    STYLED_SUFFIX,
    _BEFORE_STYLE,
    _BOILERPLATE,
    _same_value,
    _resolve_style,
    _where,
    _workbook_wants,
    _sheet_wants,
    _dashboard_wants,
    _main_zones,
    _clash_row,
    _flagged_in,
    _flagged_row,
    _dashboard_rows,
    _sheet_rows,
    _boilerplate_kept,
    _field_bound_present,
    _plan_frame,
    _find_formats,
    _local,
    _find_flagged_formats,
    _names,
    _check_names,
    _plan_formats,
    _add_child,
    _ensure_workbook_style,
    _write_workbook_rows,
    _ensure_dashboard_style,
    _ensure_zone_style,
    _write_dashboard_rows,
    _ensure_sheet_style,
    _write_sheet_rows,
    _fill_format_report,
    _format_target,
    plan_style,
    build_styled,
    apply_style,
)

