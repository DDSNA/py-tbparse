"""Formatting half of the style module (WP7 slice 2): read fonts, workbook rules and dashboard/sheet styles out of
a workbook (`extract_style`, `format_table`) and write them onto another one (`plan_style`, `build_styled`,
`apply_style`).

Moved out of `style.py` unchanged (no behaviour change; docs/wp7-style-plan-slice2.md). The whitelist table, the
style-file checks and the palette half stay in `style.py`, which re-exports every name here, so
`py_tbparse.style.extract_style` and `py_tbparse.extract_style` work as before. Import order is one way:
this module imports `style`; `style` imports this module only at its very end.
"""

from __future__ import annotations

import copy
import os
from collections import Counter
from pathlib import Path
from typing import Optional, Union

import pandas as pd
from lxml import etree

from .dashboards import zone_kind
from .errors import OutputRefusedError
from ._xml import PathLike
from .parser import TwbParser
from .rename import _serialize_workbook
from .style import (
    DASHBOARD_ROLES,
    DASHBOARD_RULE_ELEMENTS,
    FONT_ATTRS,
    FORMAT_COLUMNS,
    FORMAT_SCOPES,
    FORMAT_SCOPE_ATTRS,
    ROLE_ATTRS,
    SHEET_ELEMENTS,
    STYLE_ATTRIBUTES,
    TITLE_KINDS,
    TITLE_RUN_ATTRS,
    StyleClashError,
    StyleError,
    StyleUsageError,
    WORKBOOK_ELEMENTS,
    _COLOR,
    _FCP,
    _add_palettes_to_doc,
    _check_style,
    _indent_new,
    _indent_of,
    _is_same_file,
    _label,
    _open_new,
    _sheet_attrs,
    _target,
    load_style,
    make_style,
    read_palettes,
    style_warnings,
    title_value_problem,
)

# ------------------------------------------------------------- extraction --

def _modal(values: list) -> str:
    """The most frequent value; a tie goes to the one seen first."""
    counts = Counter(values)
    best = None
    for v in dict.fromkeys(values):
        if best is None or counts[v] > counts[best]:
            best = v
    return best


def _zone_role(z, parent_is_zones: bool) -> Optional[str]:
    """The role of a zone for restyling, or None when it is not of a named role. Uses `dashboards.zone_kind`."""
    kind = zone_kind(z)
    if kind in ("layout-basic", "layout-flow"):
        return "root" if parent_is_zones else "container"
    if kind == "sheet":
        return "sheet"
    if kind == "title":
        return "title"
    return None


def _style_rules(style_el, elements, attrs, where: str, rep: dict, store: dict) -> None:
    """Collect the name-free formats of one `<style>` into `store[(element, attr, scope)] -> [values]`, counting
    what is left out in `rep`."""
    if style_el is None:
        return
    for child in style_el:
        if not isinstance(child.tag, str):
            continue
        if child.tag != "style-rule":
            if child.tag.startswith(_FCP):
                rep["fcp_skipped"] += 1
            continue
        element = child.get("element")
        if element not in elements:
            note = f"{where}: {element}"
            if note not in rep["unsupported"]:
                rep["unsupported"].append(note)
            continue
        rep["fcp_skipped"] += sum(1 for c in child if isinstance(c.tag, str) and c.tag.startswith(_FCP))
        rep["encoding_skipped"] += sum(1 for c in child if c.tag == "encoding")
        for f in child.findall("format"):
            attr, value, scope = f.get("attr"), f.get("value"), f.get("scope") or ""
            if f.get("field") is not None:
                rep["field_skipped"].append(f"{where}: {element}/{attr}")
            elif attr not in attrs or scope not in ("",) + FORMAT_SCOPE_ATTRS or value is None or not value.strip():
                rep["unsupported"].append(f"{where}: {element}/{attr}")
            else:
                store.setdefault((element, attr, scope), []).append(value)


def _rules_from(store: dict, rep: dict, label: str) -> list[dict]:
    rules: dict[str, list] = {}
    for (element, attr, scope), values in store.items():
        if len(set(values)) > 1:
            rep["mixed"].append(f"{label}{element}/{attr}" + (f" ({scope})" if scope else "") + ": " + ", ".join(dict.fromkeys(values)))
        fmt = {"attr": attr, "value": _modal(values)}
        if scope:
            fmt["scope"] = scope
        rules.setdefault(element, []).append(fmt)
    return [{"element": e, "formats": f} for e, f in rules.items()]


def _title_run_elements(db) -> list:
    """`(zone, runs)` of the title zones in a dashboard's main layout (never device layouts), runs in document order."""
    return [(z, z.xpath("formatted-text/run")) for z, role in _main_zones(db) if role == "title"]


def _title_runs_from(doc, dashboard: Optional[str], rep: dict) -> dict:
    """`{kind: {attr: modal value}}` of the title runs of the sheets and dashboards. Reads attribute names and values
    only; a run's text is never touched. A value that is not plain formatting (a field-looking string, a colour that
    is not a colour, ...) is left out and listed in `rep["unsupported"]`."""
    dbs = doc.xpath("/workbook/dashboards/dashboard")
    if dashboard is not None:
        dbs = [d for d in dbs if d.get("name") == dashboard]
        if not dbs:
            have = ", ".join(sorted(d.get("name") or "" for d in doc.xpath("/workbook/dashboards/dashboard"))) or "none"
            raise StyleError(f"no dashboard called {dashboard!r} (found: {have})")
    seen: dict = {}

    def take(kind: str, run) -> None:
        for attr in TITLE_RUN_ATTRS:
            value = run.get(attr)
            if value is None:
                continue
            if title_value_problem(attr, value):
                note = f"{kind} title run/{attr}"
                if note not in rep["unsupported"]:
                    rep["unsupported"].append(note)
                continue
            seen.setdefault(kind, {}).setdefault(attr, []).append(value)

    for ws in doc.xpath("/workbook/worksheets/worksheet"):
        for run in ws.xpath("layout-options/title/formatted-text/run"):
            take("sheet", run)
    for db in dbs:
        for _, runs in _title_run_elements(db):
            for run in runs:
                take("dashboard", run)
    out: dict = {}
    for kind in TITLE_KINDS:
        for attr in TITLE_RUN_ATTRS:
            values = seen.get(kind, {}).get(attr)
            if values:
                if len(set(values)) > 1:
                    rep["mixed"].append(f"titles {kind}/{attr}: " + ", ".join(dict.fromkeys(values)))
                out.setdefault(kind, {})[attr] = _modal(values)
    return out


def extract_style(source: Union[str, os.PathLike, TwbParser], dashboard: Optional[str] = None,
                  scopes=("workbook", "dashboards"), palettes: bool = True, name: Optional[str] = None,
                  report: Optional[dict] = None) -> dict:
    """The name-free style of one workbook as a style dict (version 2 when any formatting was found, else 1).

    * `workbook` scope: the workbook `<style><style-rule>` for `all`, `worksheet`, `title` and `tooltip`. Font
      attributes go to `fonts`, every other format to `workbook_rules`.
    * `dashboards` scope: `zone-style` formats of zones by role (`root`, `container`, `sheet`, `title`), the most
      frequent value per role and attribute (a tie goes to the first in document order), and the dashboards'
      own `dash-title`, `dash-subtitle` and `dash-text` rules. `dashboard` narrows it to one dashboard by name,
      otherwise every dashboard counts. The root's `background-color` is stored as `dashboard.background`.
    * `sheets` scope: the name-free formats of every worksheet's `table/style` (`header`, `label`, `title`,
      `worksheet`, `cell`; `rows` and `cols` kept apart) into `sheet_defaults`, the most frequent value over all
      sheets. `dashboard` does not narrow it (it filters dashboards only). Pane styles (`table/panes/pane/style`)
      and title runs (`layout-options/title`) are never read.

    Formats with a `field=` attribute, `encoding` children and every `_.fcp.*` element are not read; they are
    counted in `report` (`field_skipped`, `encoding_skipped`, `fcp_skipped`, with `unsupported`, `mixed` and
    `counts`). Nothing is invented: a source without such formatting gives empty sections."""
    scopes = tuple(scopes)
    bad = [x for x in scopes if x not in FORMAT_SCOPES]
    if bad:
        raise StyleError(f"unknown scope {bad[0]!r}; choose from {', '.join(FORMAT_SCOPES)}")
    parser = source if isinstance(source, TwbParser) else None
    if parser is None:
        if Path(source).suffix.lower() not in (".twb", ".twbx"):
            raise StyleError(f"extract_style reads a .twb or .twbx, got {Path(source).name}")
        parser = TwbParser(str(source))
    doc = parser.xml_doc
    rep = {"fcp_skipped": 0, "encoding_skipped": 0, "field_skipped": [], "unsupported": [], "mixed": [],
           "warnings": [], "dashboards": []}
    fonts: dict = {}
    wb_rules: list = []
    dash: dict = {}
    sheet_rules: list = []
    title_runs: dict = {}

    if "workbook" in scopes:
        store: dict = {}
        _style_rules(doc.getroot().find("style"), WORKBOOK_ELEMENTS, STYLE_ATTRIBUTES, "workbook", rep, store)
        plain: dict = {}
        for (element, attr, scope), values in store.items():
            if attr in FONT_ATTRS and not scope:
                if len(set(values)) > 1:
                    rep["mixed"].append(f"workbook {element}/{attr}: " + ", ".join(dict.fromkeys(values)))
                fonts.setdefault(element, {})[attr] = _modal(values)
            else:
                plain[(element, attr, scope)] = values
        wb_rules = _rules_from(plain, rep, "workbook ")

    if "dashboards" in scopes:
        dbs = doc.xpath("/workbook/dashboards/dashboard")
        if dashboard is not None:
            dbs = [d for d in dbs if d.get("name") == dashboard]
            if not dbs:
                have = ", ".join(sorted(d.get("name") or "" for d in doc.xpath("/workbook/dashboards/dashboard"))) or "none"
                raise StyleError(f"no dashboard called {dashboard!r} (found: {have})")
        by_role: dict = {}
        rule_store: dict = {}
        for db in dbs:
            rep["dashboards"].append(db.get("name") or "")
            _style_rules(db.find("style"), DASHBOARD_RULE_ELEMENTS, STYLE_ATTRIBUTES, f"dashboard {db.get('name')}", rep, rule_store)
            zones = db.find("zones")
            if zones is None:
                rep["warnings"].append(f"dashboard {db.get('name')}: no <zones>")
                continue
            stack = [(z, True) for z in reversed(zones.findall("zone"))]
            while stack:
                z, top = stack.pop()
                role = _zone_role(z, top)
                if role is not None:
                    for f in z.findall("zone-style/format"):
                        attr, value = f.get("attr"), f.get("value")
                        if f.get("field") is not None:
                            rep["field_skipped"].append(f"dashboard/{role}/{attr}")
                        elif attr not in ROLE_ATTRS or value is None or not value.strip():
                            note = f"dashboard/{role}/{attr}"
                            if note not in rep["unsupported"]:
                                rep["unsupported"].append(note)
                        else:
                            by_role.setdefault(role, {}).setdefault(attr, []).append(value)
                stack.extend((c, False) for c in reversed(z.findall("zone")))
        roles: dict = {}
        for role in DASHBOARD_ROLES:
            for attr in ROLE_ATTRS:
                values = by_role.get(role, {}).get(attr)
                if values:
                    if len(set(values)) > 1:
                        rep["mixed"].append(f"dashboard {role}/{attr}: " + ", ".join(dict.fromkeys(values)))
                    roles.setdefault(role, {})[attr] = _modal(values)
        if "background-color" in roles.get("root", {}):
            dash["background"] = roles["root"].pop("background-color")
            if not roles["root"]:
                del roles["root"]
        if roles:
            dash["roles"] = roles
        dash_rules = _rules_from(rule_store, rep, "dashboard ")
        if dash_rules:
            dash["rules"] = dash_rules

    if "sheets" in scopes:
        sheet_store: dict = {}
        for ws in doc.xpath("/workbook/worksheets/worksheet"):
            _style_rules(ws.find("table/style"), SHEET_ELEMENTS, _sheet_attrs(), f"sheet {ws.get('name')}", rep, sheet_store)
        sheet_rules = _rules_from(sheet_store, rep, "sheet ")

    if "titles" in scopes:
        title_runs = _title_runs_from(doc, dashboard, rep)

    found = read_palettes(parser) if palettes else []
    label = _label(parser)
    style = make_style(found, name=name or Path(label).stem, sources=[label], fonts=fonts, workbook_rules=wb_rules,
                       dashboard=dash, sheet_defaults=sheet_rules, title_runs=title_runs)
    if report is not None:
        report.update(rep)
        report["counts"] = {
            "fonts": sum(len(v) for v in fonts.values()),
            "workbook_rules": sum(len(r["formats"]) for r in wb_rules),
            "dashboard_roles": sum(len(v) for v in dash.get("roles", {}).values()) + ("background" in dash),
            "dashboard_rules": sum(len(r["formats"]) for r in dash.get("rules", [])),
            "sheet_defaults": sum(len(r["formats"]) for r in sheet_rules),
            "title_runs": sum(len(v) for v in title_runs.values()),
            "palettes": len(found),
            "field_skipped": len(rep["field_skipped"]), "encoding_skipped": rep["encoding_skipped"],
            "fcp_skipped": rep["fcp_skipped"], "unsupported": len(rep["unsupported"]), "mixed": len(rep["mixed"]),
        }
    return style


def _format_rows(source: str, style: dict, mixed: list[str]) -> list[dict]:
    notes = {m.split(": ", 1)[0]: "mixed: " + m.split(": ", 1)[1] for m in mixed}
    rows = []

    def add(section, where, attr, value, scope="", key=None):
        rows.append({"source": source, "section": section, "where": where, "attr": attr, "scope": scope,
                     "value": value, "note": notes.get(key, "")})

    for element, attrs in (style.get("fonts") or {}).items():
        for attr, value in attrs.items():
            add("fonts", element, attr, value, key=f"workbook {element}/{attr}")
    for rule in style.get("workbook_rules") or []:
        for f in rule["formats"]:
            s = f.get("scope", "")
            add("workbook_rules", rule["element"], f["attr"], f["value"], s,
                f"workbook {rule['element']}/{f['attr']}" + (f" ({s})" if s else ""))
    dash = style.get("dashboard") or {}
    if "background" in dash:
        add("dashboard", "root", "background-color", dash["background"], key="dashboard root/background-color")
    for role, attrs in (dash.get("roles") or {}).items():
        for attr, value in attrs.items():
            add("dashboard", role, attr, value, key=f"dashboard {role}/{attr}")
    for rule in dash.get("rules") or []:
        for f in rule["formats"]:
            s = f.get("scope", "")
            add("dashboard_rules", rule["element"], f["attr"], f["value"], s,
                f"dashboard {rule['element']}/{f['attr']}" + (f" ({s})" if s else ""))
    for rule in style.get("sheet_defaults") or []:
        for f in rule["formats"]:
            s = f.get("scope", "")
            add("sheet_defaults", rule["element"], f["attr"], f["value"], s,
                f"sheet {rule['element']}/{f['attr']}" + (f" ({s})" if s else ""))
    for kind, attrs in (style.get("title_runs") or {}).items():
        for attr, value in attrs.items():
            add("title_runs", kind, attr, value, key=f"titles {kind}/{attr}")
    return rows


def format_table(source_or_style, scopes=("workbook", "dashboards")) -> pd.DataFrame:
    """One row per format found (`FORMAT_COLUMNS`): `section` is `fonts`, `workbook_rules`, `dashboard` (by role;
    the root background is attr `background-color` on `root`), `dashboard_rules`, `sheet_defaults` or `title_runs` (by kind, `sheet` or `dashboard`). Takes a
    workbook (path or `TwbParser`; extracted on the fly with `scopes`, `note` says `mixed: ...` where a role had
    several values), a style dict, a `*.style.json` path, or a list of those."""
    items = source_or_style
    if isinstance(items, (str, os.PathLike, TwbParser, dict)):
        items = [items]
    rows = []
    for item in items:
        if isinstance(item, dict):
            rows += _format_rows("", _check_style(item), [])
        elif not isinstance(item, TwbParser) and str(item).lower().endswith(".style.json"):
            rows += _format_rows(Path(item).name, load_style(item), [])
        else:
            rep: dict = {}
            style = extract_style(item, scopes=scopes, palettes=False, report=rep)
            rows += _format_rows(_label(item), style, rep["mixed"])
    return pd.DataFrame(rows, columns=FORMAT_COLUMNS)


# ------------------------------------------------- applying formatting (2b) --
#
# `plan_style` decides every format first, `build_styled` writes a copy, `apply_style` saves it as a new file.
# Work package 2b writes the workbook's `<style><style-rule>` (fonts included); 2c writes the `dashboards` scope
# (zone-style by role, the dashboard's own `<style>`); 2d writes the `sheets` scope (`table/style` of the worksheets).
# Rules (docs/wp7-style-plan-slice2.md section 4): a format the target
# already has is explicit whatever its value and is kept unless `force`; nothing with a `field=`, no `encoding`, no
# `_.fcp.*` element and no other rule is touched; the input is never modified.

FORMAT_ACTIONS = ("add", "same", "skip", "force", "unsupported", "no-target", "fail")
STYLE_PLAN_COLUMNS = ["scope", "target", "where", "attr", "current", "new", "action", "reason"]
FORMAT_CLASH_POLICIES = ("skip", "fail")
STYLED_SUFFIX = "_styled"

# Children of `<workbook>` that the XSD puts before the workbook `<style>` (WorkbookFile-CT).
_BEFORE_STYLE = ("document-format-change-manifest", "repository-location", "preferences", "style-theme")
# Values Tableau writes on its own. Owner decision 2026-12-12 (Q2 = yes, keep as shipped): any format a target already
# holds is explicit, whatever its value, so these are kept like every other; this set only feeds the "kept" count.
_BOILERPLATE = frozenset(("margin 4", "border-style none", "border-width 0", "padding 0"))


def _same_value(a: str, b: str) -> bool:
    """Strings are equal; colours (#RRGGBB or #RRGGBBAA) are compared without regard to case."""
    return a == b or bool(_COLOR.fullmatch(a) and _COLOR.fullmatch(b) and a.upper() == b.upper())


def _resolve_style(style, palettes: bool) -> dict:
    """A checked style dict from a dict, a `*.style.json`, or a workbook (extracted on the fly)."""
    if isinstance(style, dict):
        return _check_style(copy.deepcopy(style))
    if isinstance(style, TwbParser) or Path(style).suffix.lower() in (".twb", ".twbx"):
        return extract_style(style, palettes=palettes)
    if str(style).lower().endswith(".style.json"):
        return load_style(style)
    raise StyleError(f"the style must be a style dict, a .style.json, or a .twb/.twbx workbook, got {Path(style).name}")


def _where(element: str, scope: str) -> str:
    return f"{element} ({scope})" if scope else element


def _workbook_wants(style: dict) -> list[tuple]:
    """(element, attr, scope, value) for every workbook-level format of the style: `fonts` first, then the rules."""
    wants = []
    for element, attrs in (style.get("fonts") or {}).items():
        for attr, value in attrs.items():
            wants.append((element, attr, "", value))
    for rule in style.get("workbook_rules") or []:
        for f in rule["formats"]:
            wants.append((rule["element"], f["attr"], f.get("scope", ""), f["value"]))
    return wants


def _sheet_wants(style: dict) -> list[tuple]:
    """(element, attr, scope, value) for every format of `sheet_defaults`."""
    return [(rule["element"], f["attr"], f.get("scope", ""), f["value"])
            for rule in style.get("sheet_defaults") or [] for f in rule["formats"]]


def _dashboard_wants(style: dict) -> tuple:
    """`(role, attr, value)` from `dashboard.background` (root) and `dashboard.roles`, and
    `(element, attr, scope, value)` from `dashboard.rules`."""
    dash = style.get("dashboard") or {}
    roles = []
    if "background" in dash:
        roles.append(("root", "background-color", dash["background"]))
    for role, attrs in (dash.get("roles") or {}).items():
        roles += [(role, a, v) for a, v in attrs.items()]
    rules = []
    for rule in dash.get("rules") or []:
        rules += [(rule["element"], f["attr"], f.get("scope", ""), f["value"]) for f in rule["formats"]]
    return roles, rules


def _main_zones(db) -> list:
    """`(zone, role)` of the main layout of a dashboard in document order (never `devicelayouts`). The index of a
    zone in this list names it again in a copy of the document."""
    zones = db.find("zones")
    out = []
    if zones is None:
        return out
    stack = [(z, True) for z in reversed(zones.findall("zone"))]
    while stack:
        z, top = stack.pop()
        out.append((z, _zone_role(z, top)))
        stack.extend((c, False) for c in reversed(z.findall("zone")))
    return out


def _clash_row(row: dict, current: str, force: bool, on_clash: str, same_reason: str, kept_reason: str) -> None:
    row["current"] = current
    if _same_value(current, row["new"]):
        row.update(action="same", reason=same_reason)
    elif force:
        row.update(action="force", reason="replaced in place (--force)")
    else:
        row.update(action="fail" if on_clash == "fail" else "skip", reason=kept_reason)


def _flagged_in(parent, block: str, rule: Optional[str], attr: str, element: Optional[str] = None, scope: str = "") -> list:
    """Name-free formats for one key inside the feature-flagged `<_.fcp.X...{block}>` children of `parent`
    (`block` is `style` or `zone-style`; `rule` is `style-rule` for a style block, None for a zone-style)."""
    found = []
    for blk in parent:
        if not (isinstance(blk.tag, str) and blk.tag.startswith(_FCP) and _local(blk.tag) == block):
            continue
        holders = [blk] if rule is None else [r for r in blk if _local(r.tag) == rule and r.get("element") == element]
        for h in holders:
            for f in h:
                if (_local(f.tag) == "format" and f.get("attr") == attr and f.get("field") is None
                        and (f.get("scope") or "") == scope):
                    found.append(f)
    return found


def _flagged_row(row: dict, found: list, force: bool, on_clash: str, what: str) -> bool:
    """Decide a row from formats that live in a feature-flagged block (explicit, never edited). True when decided;
    False when `--force` should add a plain format beside the flagged one."""
    current = found[0].get("value") or ""
    row["current"] = current
    if _same_value(current, row["new"]):
        row.update(action="same", reason=f"the {what}'s feature-flagged block already has this value")
        return True
    if force:
        return False
    row.update(action="fail" if on_clash == "fail" else "skip",
               reason=f"the {what}'s feature-flagged block already sets this format; kept "
                      "(--force adds a plain format beside it)")
    return True


def _dashboard_rows(doc, style: dict, dashboards, force: bool, on_clash: str) -> list:
    """One plan row per (dashboard, zone, attr) for roles and per (dashboard, element, attr, scope) for rules."""
    role_wants, rule_wants = _dashboard_wants(style)
    named = list(dict.fromkeys(r for r, _, _ in role_wants))
    rows: list = []
    for d_index, db in enumerate(doc.xpath("/workbook/dashboards/dashboard")):
        name = db.get("name") or ""
        if dashboards and name not in dashboards:
            continue
        base = {"scope": "dashboards", "target": name, "_dash": d_index}
        zones = _main_zones(db)
        if db.get("type") == "storyboard":
            why = "this is a storyboard, not a dashboard layout"
        elif db.find("zones") is None:
            why = "the dashboard has no zones"
        else:
            why = ""
        have = {role for _, role in zones if role}
        for role in named:
            if why or role not in have:
                rows.append(dict(base, where=role, attr="", current="", new="", action="no-target",
                                 reason=why or f"no {role} zone in this dashboard"))
        if not why:
            for z_index, (z, role) in enumerate(zones):
                if role is None:
                    continue
                zid = z.get("id") or "?"
                for r, attr, value in role_wants:
                    if r != role:
                        continue
                    row = dict(base, where=f"{role} zone {zid}", attr=attr, current="", new=value, _zone=z_index)
                    row["_fb"] = any(f.get("attr") == attr and f.get("field") is not None
                                     for f in z.findall("zone-style/format"))
                    found = [f for f in z.findall("zone-style/format")
                             if f.get("attr") == attr and f.get("field") is None]
                    flagged = [] if found else _flagged_in(z, "zone-style", None, attr)
                    if flagged and _flagged_row(row, flagged, force, on_clash, "zone"):
                        pass
                    elif not found:
                        row.update(action="add", reason="not in the zone" if z.find("zone-style") is not None
                                   else "not in the zone; the zone has no zone-style, one is created")
                    else:
                        _clash_row(row, found[0].get("value") or "", force, on_clash,
                                   "the zone already has this value",
                                   "the zone already sets this format; kept (--force replaces it)")
                    rows.append(row)
        if db.get("type") == "storyboard":
            continue
        has_style = db.find("style") is not None
        made = set()
        for element, attr, fscope, value in rule_wants:
            row = dict(base, where=_where(element, fscope), attr=attr, current="", new=value,
                       _element=element, _fscope=fscope)
            row["_fb"] = bool(db.xpath("style/style-rule[@element=$e]/format[@attr=$a][@field]", e=element, a=attr))
            found = [f for f in db.xpath("style/style-rule[@element=$e]/format[@attr=$a]", e=element, a=attr)
                     if f.get("field") is None and (f.get("scope") or "") == fscope]
            flagged = [] if found else _flagged_in(db, "style", "style-rule", attr, element, fscope)
            if flagged and _flagged_row(row, flagged, force, on_clash, "dashboard"):
                pass
            elif not found:
                if not has_style:
                    reason = "not in the dashboard; it has no <style>, one is created"
                elif db.xpath("style/style-rule[@element=$e]", e=element) or element in made:
                    reason = "not in the dashboard; added to its existing rule"
                else:
                    reason = f"not in the dashboard; a rule for {element} is created"
                made.add(element)
                row.update(action="add", reason=reason)
            else:
                _clash_row(row, found[0].get("value") or "", force, on_clash,
                           "the dashboard already has this value",
                           "the dashboard already sets this format; kept (--force replaces it)")
            rows.append(row)
    return rows


def _sheet_rows(doc, style: dict, sheets, force: bool, on_clash: str) -> list:
    """One plan row per (sheet, element, attr, scope attribute) of `sheet_defaults`, in the sheet's `table/style`.
    A format with a `field=` is another key; a format in a feature-flagged style block counts as explicit."""
    wants = _sheet_wants(style)
    rows: list = []
    for w_index, ws in enumerate(doc.xpath("/workbook/worksheets/worksheet")):
        name = ws.get("name") or ""
        if sheets and name not in sheets:
            continue
        base = {"scope": "sheets", "target": name, "_sheet": w_index}
        table = ws.find("table")
        if table is None:
            if wants:
                rows.append(dict(base, where=name, attr="", current="", new="", action="no-target",
                                 reason="the sheet has no table, so no style block"))
            continue
        has_style = table.find("style") is not None
        made = set()
        for element, attr, fscope, value in wants:
            row = dict(base, where=_where(element, fscope), attr=attr, current="", new=value,
                       _element=element, _fscope=fscope)
            row["_fb"] = bool(table.xpath("style/style-rule[@element=$e]/format[@attr=$a][@field]", e=element, a=attr))
            found = [f for f in table.xpath("style/style-rule[@element=$e]/format[@attr=$a]", e=element, a=attr)
                     if f.get("field") is None and (f.get("scope") or "") == fscope]
            flagged = [] if found else _flagged_in(table, "style", "style-rule", attr, element, fscope)
            if flagged and _flagged_row(row, flagged, force, on_clash, "sheet"):
                pass
            elif not found:
                if not has_style:
                    reason = "not in the sheet; it has no <style>, one is created"
                elif table.xpath("style/style-rule[@element=$e]", e=element) or element in made:
                    reason = "not in the sheet; added to its existing rule"
                else:
                    reason = f"not in the sheet; a rule for {element} is created"
                made.add(element)
                row.update(action="add", reason=reason)
            else:
                _clash_row(row, found[0].get("value") or "", force, on_clash,
                           "the sheet already has this value",
                           "the sheet already sets this format; kept (--force replaces it)")
            rows.append(row)
    return rows


def _title_wants(style: dict) -> list[tuple]:
    """`(kind, attr, value)` for every attribute of `title_runs`, in the whitelist's order."""
    runs = style.get("title_runs") or {}
    return [(kind, attr, runs[kind][attr]) for kind in TITLE_KINDS if kind in runs
            for attr in TITLE_RUN_ATTRS if attr in runs[kind]]


def _title_row(row: dict, run, attr: str, force: bool, on_clash: str, what: str) -> None:
    """Decide one (run, attribute) row: an attribute the run already has is explicit, whatever its value."""
    current = run.get(attr)
    if current is None:
        row.update(action="add", reason=f"not in the {what}; the attribute is set, the text is not touched")
    else:
        _clash_row(row, current, force, on_clash, f"the {what} already has this value",
                   f"the {what} already sets this attribute; kept (--force replaces it)")


def _flagged_title(parent) -> bool:
    """True when `parent` holds a feature-flagged `<_.fcp.X...formatted-text>` block (explicit, never edited)."""
    return any(isinstance(c.tag, str) and c.tag.startswith(_FCP) and _local(c.tag) == "formatted-text" for c in parent)


def _title_rows(doc, style: dict, dashboards, sheets, force: bool, on_clash: str) -> list:
    """One plan row per (title, run, attribute) of `title_runs`: sheet titles (`layout-options/title`) and the title zone
    of each dashboard's main layout. A title is never created (it would need text): a sheet with no title run and a
    dashboard with no title zone or no run in it are `no-target`. Only attributes change; text and run order stay."""
    wants = _title_wants(style)
    rows: list = []
    if not wants:
        return rows
    sheet_wants = [(a, v) for k, a, v in wants if k == "sheet"]
    dash_wants = [(a, v) for k, a, v in wants if k == "dashboard"]
    if sheet_wants:
        for w_index, ws in enumerate(doc.xpath("/workbook/worksheets/worksheet")):
            name = ws.get("name") or ""
            if sheets and name not in sheets:
                continue
            base = {"scope": "titles", "target": name, "_tkind": "sheet", "_sheet": w_index}
            title = ws.find("layout-options/title")
            runs = title.xpath("formatted-text/run") if title is not None else []
            if not runs:
                flagged = title is not None and _flagged_title(title)
                for attr, value in sheet_wants:
                    row = dict(base, where="sheet title", attr=attr, current="", new=value)
                    if flagged:
                        row.update(action="fail" if on_clash == "fail" else "skip",
                                   reason="the title's feature-flagged block is explicit and never edited; kept")
                    else:
                        row.update(action="no-target", reason="the sheet has no title run; a title is never created")
                    rows.append(row)
                continue
            for i, run in enumerate(runs):
                for attr, value in sheet_wants:
                    row = dict(base, where=f"sheet title run {i + 1}", attr=attr, current="", new=value, _run=i)
                    _title_row(row, run, attr, force, on_clash, "title run")
                    rows.append(row)
    if dash_wants:
        for d_index, db in enumerate(doc.xpath("/workbook/dashboards/dashboard")):
            name = db.get("name") or ""
            if dashboards and name not in dashboards:
                continue
            base = {"scope": "titles", "target": name, "_tkind": "dashboard", "_dash": d_index}
            if db.get("type") == "storyboard" or db.find("zones") is None:
                why = "this is a storyboard, not a dashboard layout" if db.get("type") == "storyboard" else "the dashboard has no zones"
                titles = []
            else:
                why = "no title zone in this dashboard"
                titles = [(i, z, runs) for i, (z, runs) in enumerate(_title_run_elements(db))]
            if not titles:
                for attr, value in dash_wants:
                    rows.append(dict(base, where="dashboard title", attr=attr, current="", new=value,
                                     action="no-target", reason=why))
                continue
            main = [z for z, _ in _main_zones(db)]
            for _, z, runs in titles:
                zid = z.get("id") or "?"
                z_index = main.index(z)
                if not runs:
                    flagged = _flagged_title(z)
                    for attr, value in dash_wants:
                        row = dict(base, where=f"dashboard title zone {zid}", attr=attr, current="", new=value)
                        if flagged:
                            row.update(action="fail" if on_clash == "fail" else "skip",
                                       reason="the title's feature-flagged block is explicit and never edited; kept")
                        else:
                            row.update(action="no-target", reason="the title zone has no run; a title is never created")
                        rows.append(row)
                    continue
                for i, run in enumerate(runs):
                    for attr, value in dash_wants:
                        row = dict(base, where=f"dashboard title zone {zid} run {i + 1}", attr=attr, current="",
                                   new=value, _zone=z_index, _run=i)
                        _title_row(row, run, attr, force, on_clash, "title run")
                        rows.append(row)
    return rows


def _boilerplate_kept(rows) -> int:
    """How many kept formats (any scope) hold a value Tableau writes by default (information only: owner decision
    2026-12-12, any format a target already has is explicit, so a default restyle keeps these too)."""
    return sum(1 for r in rows if r["action"] in ("skip", "fail") and f"{r['attr']} {r['current']}" in _BOILERPLATE)


def _field_bound_present(rows) -> dict:
    """Per scope, how many planned keys also have a format bound to a field (or, for roles, any `field=` format of the
    same attribute) in the target. Information only: such a format is another key and is never touched."""
    out: dict = {}
    for r in rows:
        if r.get("_fb"):
            out[r["scope"]] = out.get(r["scope"], 0) + 1
    return out


def _plan_frame(rows) -> pd.DataFrame:
    """The plan table of `rows`; `.attrs["field_bound_present"]` holds the per-scope count of `_field_bound_present`."""
    frame = pd.DataFrame(rows, columns=STYLE_PLAN_COLUMNS)
    frame.attrs["field_bound_present"] = _field_bound_present(rows)
    return frame


def _find_formats(doc, element: str, attr: str, scope: str) -> list:
    """The name-free `<format>`s of the workbook `<style>` for one key (element, attr, scope attribute)."""
    found = doc.xpath("/workbook/style/style-rule[@element=$e]/format[@attr=$a]", e=element, a=attr)
    return [f for f in found if f.get("field") is None and (f.get("scope") or "") == scope]


def _local(tag) -> str:
    """The name of an element without its `_.fcp.X.false...` feature-flag prefix."""
    return tag.rsplit("...", 1)[-1] if isinstance(tag, str) else ""


def _find_flagged_formats(doc, element: str, attr: str, scope: str) -> list:
    """The name-free formats of the workbook's feature-flagged style blocks (`<_.fcp.X.false...style>`) for one key."""
    found = []
    for block in doc.getroot():
        if not (isinstance(block.tag, str) and block.tag.startswith(_FCP) and _local(block.tag) == "style"):
            continue
        for rule in block:
            if _local(rule.tag) != "style-rule" or rule.get("element") != element:
                continue
            for f in rule:
                if (_local(f.tag) == "format" and f.get("attr") == attr and f.get("field") is None
                        and (f.get("scope") or "") == scope):
                    found.append(f)
    return found


def _names(doc, xpath: str) -> list[str]:
    return [n for n in doc.xpath(xpath) if n]


def _check_names(doc, given, xpath: str, what: str) -> None:
    if not given:
        return
    have = _names(doc, xpath)
    missing = [n for n in given if n not in have]
    if missing:
        raise StyleError(f"no {what} called {', '.join(map(repr, missing))} in the target "
                         f"(found: {', '.join(sorted(have)) or 'none'}; names are exact and case-sensitive)")


def _plan_formats(doc, style: dict, scopes, dashboards, sheets, force: bool, on_clash: str) -> list[dict]:
    scopes = tuple(scopes)
    bad = [x for x in scopes if x not in FORMAT_SCOPES]
    if bad:
        raise StyleError(f"unknown scope {bad[0]!r}; choose from {', '.join(FORMAT_SCOPES)}")
    if on_clash not in FORMAT_CLASH_POLICIES:
        raise StyleError(f"on_clash must be one of {', '.join(FORMAT_CLASH_POLICIES)}, got {on_clash!r}")
    if force and on_clash == "fail":
        raise StyleError("force and on_clash='fail' contradict each other: --force replaces what --on-clash fail refuses")
    _check_names(doc, dashboards, "/workbook/dashboards/dashboard/@name", "dashboard")
    _check_names(doc, sheets, "/workbook/worksheets/worksheet/@name", "sheet")
    rows: list[dict] = []
    if "workbook" in scopes:
        has_style = doc.getroot().find("style") is not None
        # 90 of the 200 corpus workbooks hold the style block only as a feature-flagged element
        # (`<_.fcp.X.false...style>`), which is never edited here; a plain <style> is then added beside it.
        flagged = not has_style and any(isinstance(c.tag, str) and c.tag.startswith(_FCP) and c.tag.endswith("...style")
                                        for c in doc.getroot())
        made = set()
        for element, attr, fscope, value in _workbook_wants(style):
            row = {"scope": "workbook", "target": "workbook", "where": _where(element, fscope), "attr": attr,
                   "current": "", "new": value, "_element": element, "_fscope": fscope,
                   "_fb": bool(doc.xpath("/workbook/style/style-rule[@element=$e]/format[@attr=$a][@field]",
                                         e=element, a=attr))}
            found = _find_formats(doc, element, attr, fscope)
            if not found and flagged:
                # the flagged block already sets it: that is an explicit format, so it is not shadowed without --force
                found = _find_flagged_formats(doc, element, attr, fscope)
                if found and not force and not _same_value(found[0].get("value") or "", value):
                    row["current"] = found[0].get("value") or ""
                    row.update(action="fail" if on_clash == "fail" else "skip",
                               reason="the target's feature-flagged style block already sets this format; kept "
                                      "(--force adds a plain <style> beside it)")
                    rows.append(row)
                    continue
                if found and _same_value(found[0].get("value") or "", value):
                    row.update(current=found[0].get("value") or "", action="same",
                               reason="the target's feature-flagged style block already has this value")
                    rows.append(row)
                    continue
                found = []
            if not found:
                row["action"] = "add"
                if flagged:
                    row["reason"] = ("not in the target; a plain <style> is created beside the workbook's feature-flagged "
                                     "style block (_.fcp.*, left untouched); how Tableau combines them is unverified")
                elif not has_style:
                    row["reason"] = "not in the target; the workbook has no <style>, one is created"
                elif doc.xpath("/workbook/style/style-rule[@element=$e]", e=element) or element in made:
                    row["reason"] = "not in the target; added to its existing rule"
                else:
                    row["reason"] = f"not in the target; a rule for {element} is created"
                made.add(element)
            else:
                current = found[0].get("value") or ""
                row["current"] = current
                if _same_value(current, value):
                    row.update(action="same", reason="the target already has this value")
                elif force:
                    row.update(action="force", reason="replaced in place (--force)")
                else:
                    row.update(action="fail" if on_clash == "fail" else "skip",
                               reason="the target already sets this format; kept (--force replaces it)")
            rows.append(row)
    if "dashboards" in scopes:
        rows += _dashboard_rows(doc, style, dashboards, force, on_clash)
    if "sheets" in scopes:
        rows += _sheet_rows(doc, style, sheets, force, on_clash)
    if "titles" in scopes:
        rows += _title_rows(doc, style, dashboards, sheets, force, on_clash)
    return rows


def _add_child(parent, child, index: Optional[int] = None) -> None:
    """Insert `child` into `parent` (at the end, or before the child at `index`), matching the file's indentation."""
    kids = list(parent)
    if index is None or index >= len(kids):
        index = len(kids)
    parent_indent = _indent_of(parent) if parent.getparent() is not None else ""
    if kids and _indent_of(kids[0]) is not None:
        inner = _indent_of(kids[0])
    else:
        inner = None if parent_indent is None else parent_indent + "  "
    _indent_new(child, inner)
    if inner is None:
        child.tail = None
    elif index == len(kids):
        if kids:
            child.tail = kids[-1].tail
            kids[-1].tail = "\n" + inner
        else:
            child.tail = "\n" + parent_indent
            parent.text = "\n" + inner
    else:
        child.tail = "\n" + inner
        if index == 0 and not (parent.text and "\n" in parent.text):
            parent.text = "\n" + inner
    parent.insert(index, child)


def _ensure_workbook_style(root):
    """The first `/workbook/style`, created at the XSD position (after the preferences and the style theme)."""
    found = root.find("style")
    if found is not None:
        return found
    new = etree.Element("style")
    # a feature-flagged `<_.fcp.*...style>` block stays where it is and the plain style goes after it: the other way round
    # the 2026.2 schema rejects the flagged element (found by the template corpus test on 110 of 200 workbooks)
    anchors = [c for c in root if c.tag in _BEFORE_STYLE
               or (isinstance(c.tag, str) and c.tag.startswith(_FCP) and c.tag.endswith("...style"))]
    if anchors:
        last = anchors[-1]
        indent = _indent_of(last)
        new.tail = last.tail
        last.addnext(new)
        if indent is not None:
            last.tail = "\n" + indent
    else:
        indent = _indent_of(root[0]) if len(root) else None
        new.tail = root.text if indent is not None else None
        root.insert(0, new)
    return new


def _write_workbook_rows(doc, rows: list[dict]) -> None:
    root = doc.getroot()
    for row in rows:
        if row["scope"] != "workbook" or row["action"] not in ("add", "force"):
            continue
        element, attr, fscope, value = row["_element"], row["attr"], row["_fscope"], row["new"]
        if row["action"] == "force":
            for f in _find_formats(doc, element, attr, fscope):
                f.set("value", value)              # in place: position and other attributes stay
            continue
        style_el = _ensure_workbook_style(root)
        rules = [r for r in style_el.findall("style-rule") if r.get("element") == element]
        if rules:
            rule = rules[0]
        else:
            rule = etree.Element("style-rule")
            rule.set("element", element)
            real = [i for i, c in enumerate(style_el) if c.tag == "style-rule"]
            _add_child(style_el, rule, real[-1] + 1 if real else 0)
        fmt = etree.Element("format")
        fmt.set("attr", attr)
        fmt.set("value", value)
        if fscope:
            fmt.set("scope", fscope)
        _add_child(rule, fmt)


def _ensure_dashboard_style(db):
    """The dashboard's own `<style>` (even an empty one), created at the XSD position: after `layout-options` or
    `repository-location` and before `size` (`DashboardDoc-G`)."""
    found = db.find("style")
    if found is not None:
        return found
    new = etree.Element("style")
    lead = [c for c in db if c.tag in ("layout-options", "repository-location")]
    kids = [c for c in db if isinstance(c.tag, str)]
    index = list(db).index(lead[-1]) + 1 if lead else 0
    if kids and index < len(db):
        _add_child(db, new, index)
    else:
        _add_child(db, new)
    return new


def _ensure_zone_style(zone):
    """The zone's `<zone-style>`, created as the last child of the zone (`Zone-G`)."""
    found = zone.find("zone-style")
    if found is not None:
        return found
    new = etree.Element("zone-style")
    _add_child(zone, new)
    return new


def _write_dashboard_rows(doc, rows: list) -> None:
    dashboards = doc.xpath("/workbook/dashboards/dashboard")
    zone_cache: dict = {}
    for row in rows:
        if row["scope"] != "dashboards" or row["action"] not in ("add", "force"):
            continue
        db = dashboards[row["_dash"]]
        value, attr = row["new"], row["attr"]
        if "_zone" in row:
            if row["_dash"] not in zone_cache:
                zone_cache[row["_dash"]] = _main_zones(db)
            zone = zone_cache[row["_dash"]][row["_zone"]][0]
            if row["action"] == "force":
                for f in zone.findall("zone-style/format"):
                    if f.get("attr") == attr and f.get("field") is None:
                        f.set("value", value)
                continue
            fmt = etree.Element("format")
            fmt.set("attr", attr)
            fmt.set("value", value)
            _add_child(_ensure_zone_style(zone), fmt)
            continue
        element, fscope = row["_element"], row["_fscope"]
        if row["action"] == "force":
            for f in db.xpath("style/style-rule[@element=$e]/format[@attr=$a]", e=element, a=attr):
                if f.get("field") is None and (f.get("scope") or "") == fscope:
                    f.set("value", value)
            continue
        style_el = _ensure_dashboard_style(db)
        rules = [r for r in style_el.findall("style-rule") if r.get("element") == element]
        if rules:
            rule = rules[0]
        else:
            rule = etree.Element("style-rule")
            rule.set("element", element)
            real = [i for i, c in enumerate(style_el) if c.tag == "style-rule"]
            _add_child(style_el, rule, real[-1] + 1 if real else 0)
        fmt = etree.Element("format")
        fmt.set("attr", attr)
        fmt.set("value", value)
        if fscope:
            fmt.set("scope", fscope)
        _add_child(rule, fmt)


def _ensure_sheet_style(table):
    """The worksheet's `table/style` (even an empty one), created right after `view` and before `panes`
    (`Workbook-VisualSpecification-G`)."""
    found = table.find("style")
    if found is not None:
        return found
    new = etree.Element("style")
    views = [i for i, c in enumerate(table) if c.tag == "view"]
    _add_child(table, new, views[0] + 1 if views else 0)
    return new


def _write_sheet_rows(doc, rows: list) -> None:
    sheets = doc.xpath("/workbook/worksheets/worksheet")
    for row in rows:
        if row["scope"] != "sheets" or row["action"] not in ("add", "force"):
            continue
        table = sheets[row["_sheet"]].find("table")
        element, attr, fscope, value = row["_element"], row["attr"], row["_fscope"], row["new"]
        if row["action"] == "force":
            for f in table.xpath("style/style-rule[@element=$e]/format[@attr=$a]", e=element, a=attr):
                if f.get("field") is None and (f.get("scope") or "") == fscope:
                    f.set("value", value)
            continue
        style_el = _ensure_sheet_style(table)
        rules = [r for r in style_el.findall("style-rule") if r.get("element") == element]
        if rules:
            rule = rules[0]
        else:
            rule = etree.Element("style-rule")
            rule.set("element", element)
            real = [i for i, c in enumerate(style_el) if c.tag == "style-rule"]
            _add_child(style_el, rule, real[-1] + 1 if real else 0)
        fmt = etree.Element("format")
        fmt.set("attr", attr)
        fmt.set("value", value)
        if fscope:
            fmt.set("scope", fscope)
        _add_child(rule, fmt)


def _write_title_rows(doc, rows: list) -> None:
    """Set the attributes the plan adds or forces on existing `<run>` elements; nothing else in a title changes."""
    sheets = doc.xpath("/workbook/worksheets/worksheet")
    dashboards = doc.xpath("/workbook/dashboards/dashboard")
    zone_cache: dict = {}
    for row in rows:
        if row["scope"] != "titles" or row["action"] not in ("add", "force"):
            continue
        if row["_tkind"] == "sheet":
            run = sheets[row["_sheet"]].xpath("layout-options/title/formatted-text/run")[row["_run"]]
        else:
            if row["_dash"] not in zone_cache:
                zone_cache[row["_dash"]] = _main_zones(dashboards[row["_dash"]])
            run = zone_cache[row["_dash"]][row["_zone"]][0].xpath("formatted-text/run")[row["_run"]]
        run.set(row["attr"], row["new"])


def _fill_format_report(report: Optional[dict], rows: list[dict], scopes, style: dict) -> None:
    if report is None:
        return
    label = lambda r: f"{r['scope']}: {r['where']}/{r['attr']}"                       # noqa: E731
    pick = lambda a: [label(r) for r in rows if r["action"] == a]                      # noqa: E731
    report.update(added=pick("add"), same=pick("same"), skipped=pick("skip"), forced=pick("force"),
                  unsupported=pick("unsupported"), no_target=pick("no-target"), failed=pick("fail"),
                  warnings=style_warnings(style))
    if any("feature-flagged" in r["reason"] for r in rows if r["action"] == "add"):
        report["warnings"].append("workbook: the target keeps its feature-flagged <_.fcp.*...style> block and gets a plain "
                                  "<style> beside it; how Tableau combines the two has not been checked")
    counts = {}
    for scope in scopes:
        mine = [r["action"] for r in rows if r["scope"] == scope]
        n = lambda a: mine.count(a)                                                    # noqa: E731
        counts[scope] = {"added": n("add"), "same": n("same"), "skipped": n("skip"), "forced": n("force"),
                         "unsupported": n("unsupported"), "no_target": n("no-target"),
                         "applied": n("add") + n("force")}
    report["counts"] = counts
    report["boilerplate_kept"] = _boilerplate_kept(rows)
    report["field_bound_present"] = {scope: _field_bound_present(rows).get(scope, 0) for scope in scopes}


def _format_target(target):
    kind, parser, path = _target(target)
    if kind == "tps":
        raise StyleError(f"{path.name} is a .tps: it holds palettes only and has no formatting. Give a .twb or .twbx")
    return parser, path


def plan_style(target: Union[PathLike, TwbParser], style: Union[dict, PathLike, TwbParser], scopes=("workbook", "dashboards"), dashboards=None, sheets=None,
               force: bool = False, on_clash: str = "skip") -> pd.DataFrame:
    """What applying the formatting of `style` to `target` would do, one row per format (`STYLE_PLAN_COLUMNS`).
    Nothing is written. `style` is a style dict, a `*.style.json` or a workbook (its formatting is extracted).

    Actions: `add` (absent, will be written), `same` (present with this value; colours compare without case),
    `skip` (present with another value; kept, because any format the target already has is explicit), `force`
    (the same, with `force=True`: replaced in place), `fail` (a `skip` under `on_clash="fail"`), `unsupported`
    (not produced by the built scopes today) and `no-target` (a role with no zone, a storyboard or zoneless
    dashboard). Dashboard roles are written onto the main layout's zones only, never device layouts.
    `dashboards` and `sheets` are exact names of the target's own dashboards and sheets; an unknown name raises
    `StyleError`. `force` with `on_clash="fail"` is refused. A `.tps` target is refused (it has no formatting)."""
    parser, _ = _format_target(target)
    rows = _plan_formats(parser.xml_doc, _resolve_style(style, False), scopes, dashboards, sheets, force, on_clash)
    return _plan_frame(rows)


def style_doc(doc, style: Union[dict, PathLike, TwbParser], scopes=("workbook", "dashboards"), dashboards=None, sheets=None,
              force: bool = False, on_clash: str = "skip", palettes: bool = False, palette_on_clash: str = "fail",
              report: Optional[dict] = None) -> list[dict]:
    """Write the formatting of `style` onto the open workbook document `doc` (an lxml tree, changed in place) by the
    rules of `plan_style` and return the plan rows. This is what `build_styled` does between planning and
    serialising; `make_template` and `apply_template` use it on the workbook they are about to save. With
    `on_clash="fail"` any `skip` raises `StyleClashError` before `doc` is touched. `report` is filled as for
    `build_styled`."""
    scopes = tuple(scopes)
    resolved = _resolve_style(style, palettes)
    rows = _plan_formats(doc, resolved, scopes, dashboards, sheets, force, on_clash)
    failed = [r for r in rows if r["action"] == "fail"]
    if failed:
        shown = ", ".join(f"{r['scope']}: {r['where']}/{r['attr']} (target has {r['current']!r}, style has {r['new']!r})"
                          for r in failed)
        raise StyleClashError(f"{len(failed)} format(s) already set in the target with another value: {shown}. "
                         "Use force (--force) to replace them or on_clash='skip' (--on-clash skip) to keep them")
    _write_workbook_rows(doc, rows)
    _write_dashboard_rows(doc, rows)
    _write_sheet_rows(doc, rows)
    _write_title_rows(doc, rows)
    pal_report: dict = {}
    if palettes:
        _add_palettes_to_doc(doc, resolved, palette_on_clash, None, pal_report)
    _fill_format_report(report, rows, scopes, resolved)
    if report is not None and palettes:
        report["palettes"] = pal_report
    return rows


def build_styled(target: Union[PathLike, TwbParser], style: Union[dict, PathLike, TwbParser], scopes=("workbook", "dashboards"), dashboards=None, sheets=None,
                 force: bool = False, on_clash: str = "skip", palettes: bool = False, palette_on_clash: str = "fail",
                 report: Optional[dict] = None) -> bytes:
    """Bytes of a copy of `target` (`.twb` or `.twbx`) with the formatting of `style` written onto it, following
    `plan_style`. Everything else is kept as it is and a `.twbx` keeps every other member untouched. With
    `on_clash="fail"` any `skip` raises `StyleError` before anything is built. Palettes in the style are ignored
    unless `palettes=True` (then `palette_on_clash` decides name clashes, as for `build_with_palettes`).
    `report` gets `added`, `same`, `skipped`, `forced`, `unsupported`, `no_target`, `failed`, `warnings` and `counts`
    per scope (`added`, `same`, `skipped`, `forced`, `unsupported`, `no_target`, `applied`)."""
    parser, _ = _format_target(target)
    doc = copy.deepcopy(parser.xml_doc)
    style_doc(doc, style, scopes=scopes, dashboards=dashboards, sheets=sheets, force=force, on_clash=on_clash,
              palettes=palettes, palette_on_clash=palette_on_clash, report=report)
    return _serialize_workbook(parser, doc)


def apply_style(target: Union[PathLike, TwbParser], style: Union[dict, PathLike, TwbParser], output_path: Optional[PathLike] = None,
                scopes=("workbook", "dashboards"), dashboards=None, sheets=None, force: bool = False,
                on_clash: str = "skip", palettes: bool = False, palette_on_clash: str = "fail", overwrite: bool = False,
                report: Optional[dict] = None) -> str:
    """Write a copy of `target` with the formatting of `style` applied and return its path (`build_styled` has the
    rules). The output defaults to `<name>_styled<ext>` beside the target, keeps its extension, and is never the
    input and never an existing file unless `overwrite`. The target is not modified."""
    _, source = _format_target(target)
    out = Path(output_path) if output_path else source.with_name(f"{source.stem}{STYLED_SUFFIX}{source.suffix}")
    if out.suffix.lower() != source.suffix.lower():
        raise StyleUsageError(f"output must end in {source.suffix}, got {out.suffix or 'no extension'}")
    if out.exists() and _is_same_file(out, source):
        raise OutputRefusedError(f"refusing to overwrite the input: {out}")
    data = build_styled(target, style, scopes=scopes, dashboards=dashboards, sheets=sheets, force=force,
                        on_clash=on_clash, palettes=palettes, palette_on_clash=palette_on_clash, report=report)
    _open_new(out, data, overwrite)
    return str(out)
