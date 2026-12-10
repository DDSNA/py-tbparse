"""Which sheets, dashboards and calculations use each field.

Not part of the R package's v1 subset (the R package has a field-usage
helper among its analytics functions, not yet ported). Templates need it to
know which fields a workbook really depends on: a field used only inside a
calculation that a sheet shows is just as required as one on a shelf.
"""

from __future__ import annotations

import re
from typing import Optional

import pandas as pd

from ._clean import _TRAILING_HEX32
from .dashboards import dashboard_targets
from .parser import TwbParser

USAGE_COLUMNS = [
    "datasource", "table", "field", "caption", "kind", "datatype", "used",
    "sheets", "dashboards", "calculations",
]

SUMMARY_COLUMNS = [
    "datasource", "table", "affected", "fields", "used_fields", "unused_fields",
    "sheets", "calculations",
]

# `[Field]`, `[Parameters].[Parameter 1]`; `]]` escapes a `]` inside a name.
_BRACKETED = re.compile(r"\[((?:[^\]]|\]\])+)\]")


def _refs(text: Optional[str]) -> list[str]:
    """Bracketed names in a formula or attribute, as `[Name]`."""
    if not text:
        return []
    return ["[" + m.group(1) + "]" for m in _BRACKETED.finditer(text)]


_INSTANCE = re.compile(r"^\[[a-z]+:(.+):(?:nk|ok|qk|fn|tn)\]$")


def _base_field(ref: str) -> str:
    """`[none:Region:nk]` (a field as a worksheet or a set uses it, with its derivation and type suffix)
    -> `[Region]`; any other reference is returned as it is. In the corpus 43 of 139 references inside
    sets and groups are of this form (`none`, and date parts such as `yr`, `tmn`)."""
    m = _INSTANCE.match(ref)
    return f"[{m.group(1)}]" if m else ref


def _field_tables(ds) -> dict[str, str]:
    """Local field name -> the table its `metadata-record` says it comes from (`parent-name`, without the
    brackets), for the fields where that is one clear name. Left out, so the caller shows an empty table:
    a field with no record, a record with no `parent-name`, the `Extract` wrapper (an extract hides the
    source table), and a field the records place in two different tables. Object-model workbooks list each
    table twice, as `[Orders]` and `[Orders_<32 hex>]`; the plain name wins."""
    plain: dict[str, set] = {}
    copies: dict[str, set] = {}
    for rec in ds.xpath("./connection//metadata-record[@class='column']"):
        local = rec.findtext("local-name")
        parent = (rec.findtext("parent-name") or "").strip()
        if not local or not parent:
            continue
        base = parent[1:-1] if parent.startswith("[") and parent.endswith("]") else parent
        unhexed = _TRAILING_HEX32.sub("", base).replace("]]", "]")   # `]]` escapes a `]` in a name
        (plain if unhexed == base else copies).setdefault(local, set()).add(unhexed)
    out: dict[str, str] = {}
    for local in set(plain) | set(copies):
        names = plain.get(local) or copies.get(local) or set()
        if len(names) == 1:
            (name,) = names
            if name and name != "Extract":
                out[local] = name
    return out


def _datasource_fields(ds) -> dict[str, dict]:
    """Every field-like thing a datasource defines, by local name. `deps` is the list of the bracketed names
    a calculation, bin or group refers to, in the order they are written and with repeats: `[Parameters].[N]`
    is the two entries `[Parameters]`, `[N]`, and `field_usage` reads them as a pair, so the order must stay."""
    fields: dict[str, dict] = {}
    for rec in ds.xpath("./connection//metadata-record[@class='column']"):
        local = rec.findtext("local-name")
        if local:
            fields[local] = {"kind": "physical", "caption": None,
                             "datatype": rec.findtext("local-type"), "deps": []}
    for key in ds.xpath("./connection//cols/map/@key"):
        # older workbooks (version 8.x, `csv.NNN` datasources) name their columns only here
        fields.setdefault(key, {"kind": "physical", "caption": None, "datatype": None, "deps": []})
    for col in ds.xpath("./column[@name]"):
        name = col.get("name")
        calc = col.find("calculation")
        entry = fields.setdefault(name, {"kind": "physical", "caption": None,
                                         "datatype": col.get("datatype"), "deps": []})
        entry["caption"] = col.get("caption")
        entry["datatype"] = col.get("datatype") or entry["datatype"]
        if calc is not None:
            entry["kind"] = "parameter" if col.get("param-domain-type") else "calculated"
            entry["deps"] += _refs(calc.get("formula"))
            entry["deps"] += _refs(calc.get("column"))  # bins: <calculation class='bin' column='[Sales]'>
            entry["deps"] += _refs(calc.get("size-parameter"))  # bins: size-parameter='[Parameters].[Bin size]'
    for grp in ds.xpath("./group[@name]"):
        entry = fields.setdefault(grp.get("name"), {"kind": "group", "caption": grp.get("caption"),
                                                    "datatype": None, "deps": []})
        entry["kind"] = "group"
        for gf in grp.iter("groupfilter"):
            for attr in ("level", "member", "expression", "count"):   # `count`: a top-N group's `[Parameters].[N]`
                entry["deps"] += [_base_field(r) for r in _refs(gf.get(attr))]
    for path in ds.xpath("./drill-paths/drill-path"):
        for f in path.iter("field"):
            fields.setdefault(f.text or "", {"kind": "physical", "caption": None, "datatype": None, "deps": []})
    fields.pop("", None)
    tables = _field_tables(ds)
    for name, entry in fields.items():
        entry["table"] = tables.get(name, "") if entry["kind"] == "physical" else ""
    return fields


def _sheet_uses(doc) -> dict[str, dict[str, set]]:
    """worksheet -> datasource -> local names it uses directly."""
    out: dict[str, dict[str, set]] = {}
    for ws in doc.xpath("/workbook/worksheets/worksheet[@name]"):
        per_ds: dict[str, set] = {}
        for dep in ws.xpath(".//datasource-dependencies[@datasource]"):
            names = per_ds.setdefault(dep.get("datasource"), set())
            names.update(c.get("name") for c in dep.xpath("./column[@name]"))
            names.update(ci.get("column") for ci in dep.xpath("./column-instance[@column]"))
        out[ws.get("name")] = per_ds
    return out


def _dashboards_of(doc) -> dict[str, set]:
    """worksheet -> dashboards that show it."""
    out: dict[str, set] = {}
    for db in doc.xpath("/workbook/dashboards/dashboard[@name]"):
        for sheet in dashboard_targets(db):
            out.setdefault(sheet, set()).add(db.get("name"))
    return out


def field_usage(parser_or_doc) -> pd.DataFrame:
    """One row per field of every datasource (parameters included): which
    worksheets, dashboards and calculations use it, directly or through
    other calculations, groups and sets.

    Returns `datasource, table, field, caption, kind, datatype, used, sheets,
    dashboards, calculations`. `kind` is `physical`, `calculated`, `group`
    or `parameter`; the last three columns are sorted lists of names.
    `table` is the source table of a physical field, from the workbook's
    column metadata; it is empty for calculated fields, groups and parameters
    and whenever the workbook does not name one table (see `_field_tables`)."""
    doc = parser_or_doc.xml_doc if isinstance(parser_or_doc, TwbParser) else parser_or_doc
    by_ds = {ds.get("name"): _datasource_fields(ds)
             for ds in doc.xpath("/workbook/datasources/datasource[@name]")}
    sheets = _sheet_uses(doc)
    dashboards = _dashboards_of(doc)

    # sheets[field] / calcs[field] for every (datasource, field)
    used_by_sheet: dict[tuple, set] = {}
    used_by_calc: dict[tuple, set] = {}

    def resolve(ds: str, ref: str, from_ds_fields: dict) -> Optional[tuple]:
        if ref in from_ds_fields:
            return ds, ref
        return None

    def walk(ds: str, name: str, seen: set) -> set:
        """All (ds, field) a field depends on, itself included."""
        key = (ds, name)
        if key in seen:
            return set()
        seen.add(key)
        out = {key}
        fields = by_ds.get(ds, {})
        entry = fields.get(name)
        if not entry:
            return out
        deps = list(entry["deps"])
        i = 0
        while i < len(deps):
            ref = deps[i]
            # `[Parameters].[Parameter 1]`: the formula text has both parts
            if ref == "[Parameters]" and i + 1 < len(deps):
                out |= walk("Parameters", deps[i + 1], seen)
                i += 2
                continue
            if ref in by_ds and i + 1 < len(deps):  # `[other ds].[field]`
                out |= walk(ref, deps[i + 1], seen)
                i += 2
                continue
            hit = resolve(ds, ref, fields)
            if hit:
                out |= walk(hit[0], hit[1], seen)
            i += 1
        return out

    for ws, per_ds in sheets.items():
        for ds, names in per_ds.items():
            for n in names:
                for dep in walk(ds, n, set()):
                    used_by_sheet.setdefault(dep, set()).add(ws)
    for ds, fields in by_ds.items():
        for name, entry in fields.items():
            if entry["kind"] in ("calculated", "group"):
                for dep in walk(ds, name, set()) - {(ds, name)}:
                    used_by_calc.setdefault(dep, set()).add(entry["caption"] or name.strip("[]"))

    rows = []
    for ds, fields in by_ds.items():
        for name, entry in fields.items():
            ws = used_by_sheet.get((ds, name), set())
            dbs = set().union(*(dashboards.get(s, set()) for s in ws)) if ws else set()
            rows.append({
                "datasource": ds, "table": entry.get("table", ""), "field": name, "caption": entry["caption"], "kind": entry["kind"],
                "datatype": entry["datatype"], "used": bool(ws),
                "sheets": sorted(ws), "dashboards": sorted(dbs),
                "calculations": sorted(used_by_calc.get((ds, name), set())),
            })
    return pd.DataFrame(rows, columns=USAGE_COLUMNS)


def field_usage_summary(parser_or_doc) -> pd.DataFrame:
    """One row per (datasource, source table) of the physical fields: how much of the table the workbook uses.

    Returns `datasource, table, affected, fields, used_fields, unused_fields, sheets, calculations`.
    `sheets` and `calculations` are the numbers of distinct worksheets and calculations that use any field of
    the table (directly or through other calculations, as in `field_usage`), and `affected` is their sum: what
    removing the table would touch. It sees only what `field_usage` sees, so a field used only by a dashboard
    action, a parameter's list, another workbook or a published datasource is not counted. Physical fields with
    no known table share one row with an empty `table`; calculated fields, groups and parameters belong to no
    table and are not counted."""
    usage = field_usage(parser_or_doc)
    phys = usage[usage["kind"] == "physical"]
    rows = []
    for (ds, table), grp in phys.groupby(["datasource", "table"], sort=False):
        sheets = set().union(*map(set, grp["sheets"]))
        calcs = set().union(*map(set, grp["calculations"]))
        used = int(grp["used"].sum())
        rows.append({"datasource": ds, "table": table, "fields": len(grp), "used_fields": used,
                     "unused_fields": len(grp) - used, "sheets": len(sheets), "calculations": len(calcs),
                     "affected": len(sheets) + len(calcs)})
    return pd.DataFrame(rows, columns=SUMMARY_COLUMNS)


MISSING_COLUMNS = ["datasource", "calculation", "caption", "missing"]


def _code_ref_spans(formula: Optional[str]) -> list[tuple[int, int, str]]:
    """`(start, end, "[Name]")` for each reference in a formula, in order, skipping string literals ("..." or
    '...'), so the Python inside a SCRIPT_REAL("...['x']...") call is not mistaken for a field. A quote
    inside a bracketed name belongs to the name, not to a string. `formula[start:end]` is the reference."""
    refs: list[tuple[int, int, str]] = []
    i, text = 0, formula or ""
    while i < len(text):
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < len(text):
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == c:
                    if text[j + 1:j + 2] == c:        # a doubled quote is a quote inside the string
                        j += 2
                        continue
                    break
                j += 1
            i = j + 1
        elif c == "[":
            j = i + 1
            while j < len(text):
                if text[j] == "]":
                    if text[j + 1:j + 2] == "]":      # `]]` escapes a bracket inside a name
                        j += 2
                        continue
                    break
                j += 1
            refs.append((i, j + 1, text[i:j + 1]))
            i = j + 1
        else:
            i += 1
    return refs


def _code_refs(formula: Optional[str]) -> list[str]:
    """`[Name]` references in a formula, in order, skipping string literals (see `_code_ref_spans`)."""
    return [r for _, _, r in _code_ref_spans(formula)]


def missing_references(parser_or_doc) -> pd.DataFrame:
    """Calculations whose formula names a field the workbook does not have.

    One row per (calculation, missing name). A reference is `[Name]` in the calculation's own datasource,
    `[Parameters].[Name]` for a parameter, or `[datasource].[Name]` for another datasource; a name starting
    with a colon (`[:Measure Names]`) is Tableau's own and is never reported. A bracketed word inside a
    string literal is read as a reference, which is why the GUI reports this as a warning, not an error."""
    doc = parser_or_doc.xml_doc if isinstance(parser_or_doc, TwbParser) else parser_or_doc
    by_ds = {ds.get("name"): _datasource_fields(ds)
             for ds in doc.xpath("/workbook/datasources/datasource[@name]")}
    # a blended (secondary) datasource's field that its own definition does not list but the primary
    # datasource's own `<datasource-dependencies datasource=...>` declares
    for dep in doc.xpath("/workbook/datasources/datasource/datasource-dependencies[@datasource]"):
        known = by_ds.get(dep.get("datasource"))
        if known is not None:
            for name in dep.xpath("./column/@name"):
                known.setdefault(name, {"kind": "physical", "caption": None, "datatype": None, "deps": []})
    rows = []
    for ds in doc.xpath("/workbook/datasources/datasource[@name]"):
        ds_name = ds.get("name")
        own = by_ds[ds_name]
        for col in ds.xpath("./column[@name][calculation[@formula]]"):
            if col.get("param-domain-type"):
                continue                               # a parameter's formula is its current value
            refs = _code_refs(col.find("calculation").get("formula"))
            missing: list[str] = []
            i = 0
            while i < len(refs):
                ref = refs[i]
                inner = ref[1:-1]
                if inner.startswith(":"):
                    i += 1
                    continue
                if (inner == "Parameters" or inner in by_ds) and i + 1 < len(refs):
                    target = by_ds.get(inner, {})
                    nxt = refs[i + 1]
                    if nxt not in target and not nxt[1:-1].startswith(":"):
                        missing.append(f"{inner}.{nxt}")
                    i += 2
                    continue
                if ref not in own:
                    missing.append(ref)
                i += 1
            for name in sorted(set(missing)):
                rows.append({"datasource": ds_name, "calculation": col.get("name"),
                             "caption": col.get("caption"), "missing": name})
    return pd.DataFrame(rows, columns=MISSING_COLUMNS)
