"""Bring a workbook made from a template up to date when the template has changed.

Stage A, `template_update_report()`: compare the revision a workbook was made from with a newer one and say,
change by change, what that does to the answers the workbook kept (its mapping and parameter values). Writes
nothing. Stage B, `update_from_answers()`: apply the new revision with those answers and stop at whatever
needs a person (a new required field with no column). A three-way merge of edits made to the workbook itself
is not here.

The "before" is the manifest the answers keep (`answers["template"]["manifest"]`, written since this module
exists), a template or manifest passed as `old=`, or, with neither, nothing: the report then only checks the
new template against the answers.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Optional, Union

import pandas as pd

from .errors import OutputRefusedError
from .parser import TwbParser
from ._xml import PathLike
from .templates import (
    DataSource,
    Template,
    TemplateError,
    _answers_entries,
    _answers_entry,
    _type_status,
    allowed_as_saved,
    apply_template,
    default_output_path,
    load_answers,
    load_template,
    read_data,
    resolve_apply,
)

REPORT_COLUMNS = ["kind", "datasource", "item", "change", "old", "new", "impact"]

# What a change does to the saved answers (empty: nothing to do).
AUTO_CARRY = "auto-carry"        # the saved choice still applies
NEEDS_MAPPING = "needs-mapping"  # a required field has no column
ORPHANED = "orphaned"            # the saved choice names something the template no longer has
TYPE_CONFLICT = "type-conflict"  # the saved choice no longer fits (column type, allowed value)
OPTIONAL = "optional"            # a new field no sheet needs; it gets a suggestion, or stays unmapped
NEEDS_VALUE = "needs-value"      # a new token with no default and no saved value: it must be given
RE_APPLIED = "re-applied"        # a style py-tbparse writes again on this update (the stored one, or the one given)
NEEDS_STYLE = "needs-style"      # the old workbook recorded a style but not its values: pass one to apply it again


def _manifest_of(source: Union[Template, dict, str, os.PathLike, None]) -> Optional[dict]:
    if source is None:
        return None
    if isinstance(source, dict):
        return source
    if isinstance(source, Template):
        return source.manifest
    return load_template(str(source)).manifest


def _unique_pairs(old: list[dict], new: list[dict], key) -> list[tuple[dict, dict]]:
    """Pairs of one old and one new field sharing a non-empty `key`, where nothing else shares it."""
    def index(fields):
        out: dict = {}
        for f in fields:
            k = key(f)
            if k:
                out.setdefault(k, []).append(f)
        return out
    a, b = index(old), index(new)
    return [(a[k][0], b[k][0]) for k in a if len(a[k]) == 1 and len(b.get(k, [])) == 1]


def _match_fields(old: list[dict], new: list[dict]) -> tuple[list[tuple[dict, dict]], list[dict], list[dict], list[tuple[dict, dict]]]:
    """(matched, removed, added, renamed). Matched by uid, then by name (a type or role change alters the
    uid, not the name); what is left is paired as a rename when it shares a source column (else a caption)
    with exactly one field on the other side."""
    matched: list[tuple[dict, dict]] = []
    old_left, new_left = list(old), list(new)
    for key in (lambda f: f.get("uid"), lambda f: f["name"]):
        pairs = _unique_pairs(old_left, new_left, key)
        matched += pairs
        done_old, done_new = {id(o) for o, _ in pairs}, {id(n) for _, n in pairs}
        old_left = [f for f in old_left if id(f) not in done_old]
        new_left = [f for f in new_left if id(f) not in done_new]
    renamed: list[tuple[dict, dict]] = []
    for key in (lambda f: f.get("remote"), lambda f: f.get("caption")):
        pairs = _unique_pairs(old_left, new_left, key)
        renamed += pairs
        done_old, done_new = {id(o) for o, _ in pairs}, {id(n) for _, n in pairs}
        old_left = [f for f in old_left if id(f) not in done_old]
        new_left = [f for f in new_left if id(f) not in done_new]
    return matched, old_left, new_left, renamed


def _physical(f: dict) -> Optional[str]:
    return f.get("physical_type") or f.get("datatype")


def _words(required: bool) -> str:
    return "required" if required else "optional"


class _Saved:
    """What the answers say, per template datasource and for parameters, plus the new data if it can be read."""

    def __init__(self, answers: dict, data=None):
        self.answers = answers
        self.data = data
        self.mapping = {e["datasource"]: dict(e.get("mapping") or {}) for e in _answers_entries(answers)}
        self.params = dict(answers.get("parameters") or {})
        self.tokens = dict(answers.get("tokens") or {})

    def column_type(self, datasource: str, field: str) -> Optional[str]:
        column = self.mapping.get(datasource, {}).get(field)
        return self.data.datatype(column) if (self.data is not None and column) else None


def _field_impact(saved: Optional[_Saved], ds: str, change: str, o: Optional[dict], n: Optional[dict]) -> str:
    if saved is None:
        return ""
    mapped = (o or n)["name"] in saved.mapping.get(ds, {}) if change != "added" else False
    if change == "added":
        return NEEDS_MAPPING if n["required"] else OPTIONAL
    if change == "removed":
        return ORPHANED if mapped else ""
    if change == "type":
        if not mapped:
            return ""
        got = saved.column_type(ds, n["name"])
        if n.get("customized"):    # the author's own type wins; Tableau converts the column
            return AUTO_CARRY
        if got is None:            # no data to look at: cannot say it still fits
            return TYPE_CONFLICT
        return TYPE_CONFLICT if _type_status(_physical(n), got) == "type mismatch" else AUTO_CARRY
    if change == "required":
        return NEEDS_MAPPING if (n["required"] and not mapped) else (AUTO_CARRY if mapped else "")
    return AUTO_CARRY if mapped else ""    # renamed (the mapping moves with it), caption, role


def _accepts(manifest: dict, p: dict, literal: str, saved: Optional[_Saved]) -> bool:
    """True if a saved parameter value (a Tableau literal, filled with the saved run's token values) is still one the
    parameter allows: the allowed list is read with those token values too, so `ACME HQ` fits `{{customer}} HQ`."""
    allowed = p.get("allowed")
    return not allowed or literal in allowed or literal in allowed_as_saved(manifest, p, saved.tokens if saved else None)


def _diff(old: dict, new: dict, saved: Optional[_Saved]) -> tuple[list[dict], dict[str, dict[str, str]]]:
    """The rows of the report and the renames found, `{datasource: {old field name: new field name}}`."""
    rows: list[dict] = []
    renames: dict[str, dict[str, str]] = {}

    def row(kind, ds, item, change, o, n, impact=""):
        rows.append({"kind": kind, "datasource": ds, "item": item, "change": change,
                     "old": "" if o is None else str(o), "new": "" if n is None else str(n), "impact": impact})

    old_ds = {d["name"]: d for d in old.get("datasources", [])}
    new_ds = {d["name"]: d for d in new.get("datasources", [])}
    label = lambda d: d.get("caption") or d["name"]    # noqa: E731
    for name in old_ds.keys() - new_ds.keys():
        row("datasource", label(old_ds[name]), label(old_ds[name]), "removed", None, None,
            ORPHANED if saved is not None and saved.mapping.get(name) else "")
    for name in new_ds.keys() - old_ds.keys():
        row("datasource", label(new_ds[name]), label(new_ds[name]), "added", None, None)
    for name in [d["name"] for d in new.get("datasources", []) if d["name"] in old_ds]:
        o_ds, n_ds = old_ds[name], new_ds[name]
        ds = label(n_ds)
        matched, removed, added, renamed = _match_fields(o_ds["fields"], n_ds["fields"])
        for o, n in renamed:
            renames.setdefault(name, {})[o["name"]] = n["name"]
            row("field", ds, n["name"], "renamed", o["name"], n["name"], _field_impact(saved, name, "renamed", o, n))
            matched.append((o, n))    # a renamed field can have changed in other ways too
        for o in removed:
            row("field", ds, o["name"], "removed", _words(o["required"]), None, _field_impact(saved, name, "removed", o, None))
        for n in added:
            row("field", ds, n["name"], "added", None, _words(n["required"]), _field_impact(saved, name, "added", None, n))
        for o, n in matched:
            item = n["name"]
            if o.get("caption") != n.get("caption"):
                row("field", ds, item, "caption", o.get("caption"), n.get("caption"), _field_impact(saved, name, "caption", o, n))
            if o["required"] != n["required"]:
                row("field", ds, item, "required", _words(o["required"]), _words(n["required"]),
                    _field_impact(saved, name, "required", o, n))
            if (o["datatype"], _physical(o)) != (n["datatype"], _physical(n)):
                row("field", ds, item, "type", f"{o['datatype']} (data: {_physical(o)})", f"{n['datatype']} (data: {_physical(n)})",
                    _field_impact(saved, name, "type", o, n))
            if o.get("role") != n.get("role"):
                row("field", ds, item, "role", o.get("role"), n.get("role"), _field_impact(saved, name, "role", o, n))

    old_p = {p["caption"]: p for p in old.get("parameters", [])}
    new_p = {p["caption"]: p for p in new.get("parameters", [])}
    for caption in old_p.keys() - new_p.keys():
        row("parameter", "", caption, "removed", old_p[caption]["value"], None,
            ORPHANED if saved is not None and caption in saved.params else "")
    for caption in new_p.keys() - old_p.keys():
        row("parameter", "", caption, "added", None, new_p[caption]["value"])
    for caption in [p["caption"] for p in new.get("parameters", []) if p["caption"] in old_p]:
        o, n = old_p[caption], new_p[caption]
        held = saved is not None and caption in saved.params
        if o["datatype"] != n["datatype"]:
            row("parameter", "", caption, "type", o["datatype"], n["datatype"], TYPE_CONFLICT if held else "")
        if o["value"] != n["value"]:
            row("parameter", "", caption, "default", o["value"], n["value"], AUTO_CARRY if held else "")
        if (o.get("allowed") or []) != (n.get("allowed") or []):
            fits = not held or _accepts(new, n, saved.params[caption], saved)
            row("parameter", "", caption, "allowed values", "; ".join(o.get("allowed") or []) or "any",
                "; ".join(n.get("allowed") or []) or "any", (AUTO_CARRY if held else "") if fits else TYPE_CONFLICT)
    old_t = {t["name"]: t for t in old.get("tokens") or []}
    new_t = {t["name"]: t for t in new.get("tokens") or []}
    for name in sorted(old_t.keys() - new_t.keys()):
        row("token", "", name, "removed", old_t[name].get("default"), None,
            ORPHANED if saved is not None and name in saved.tokens else "")
    for name in new_t:
        held = saved is not None and name in saved.tokens
        if name not in old_t:
            row("token", "", name, "added", None, new_t[name].get("default"),
                "" if saved is None else (AUTO_CARRY if held else (NEEDS_VALUE if new_t[name].get("default") is None else AUTO_CARRY)))
        elif old_t[name].get("default") != new_t[name].get("default"):
            row("token", "", name, "default", old_t[name].get("default"), new_t[name].get("default"),
                "" if saved is None else (AUTO_CARRY if held or new_t[name].get("default") is not None else NEEDS_VALUE))
    for kind, key in (("worksheet", "worksheets"), ("dashboard", "dashboards")):
        for name in sorted(set(old.get(key, [])) - set(new.get(key, []))):
            row(kind, "", name, "removed", None, None)
        for name in sorted(set(new.get(key, [])) - set(old.get(key, []))):
            row(kind, "", name, "added", None, None)
    return rows, renames


def _state_rows(new: dict, saved: _Saved) -> list[dict]:
    """With no "before": only what the new template and the answers say about each other."""
    rows: list[dict] = []
    for e in new.get("datasources", []):
        ds = e.get("caption") or e["name"]
        mapping = saved.mapping.get(e["name"])
        if mapping is None:
            continue
        names = {f["name"] for f in e["fields"]}
        for f in e["fields"]:
            if f["required"] and f["name"] not in mapping:
                rows.append({"kind": "field", "datasource": ds, "item": f["name"], "change": "no column saved",
                             "old": "", "new": "required", "impact": NEEDS_MAPPING})
            elif f["name"] in mapping:
                got = saved.column_type(e["name"], f["name"])
                if got and not f.get("customized") and _type_status(_physical(f), got) == "type mismatch":
                    rows.append({"kind": "field", "datasource": ds, "item": f["name"], "change": "type",
                                 "old": got, "new": _physical(f), "impact": TYPE_CONFLICT})
        for field in sorted(set(mapping) - names):
            rows.append({"kind": "field", "datasource": ds, "item": field, "change": "not in the template",
                         "old": mapping[field], "new": "", "impact": ORPHANED})
    params = {p["caption"]: p for p in new.get("parameters", [])}
    for caption, literal in sorted(saved.params.items()):
        if caption not in params:
            rows.append({"kind": "parameter", "datasource": "", "item": caption, "change": "not in the template",
                         "old": literal, "new": "", "impact": ORPHANED})
        elif not _accepts(new, params[caption], literal, saved):
            rows.append({"kind": "parameter", "datasource": "", "item": caption, "change": "value not allowed",
                         "old": literal, "new": "; ".join(params[caption]["allowed"]), "impact": TYPE_CONFLICT})
    declared = {t["name"]: t for t in new.get("tokens") or []}
    for name, value in sorted(saved.tokens.items()):
        if name not in declared:
            rows.append({"kind": "token", "datasource": "", "item": name, "change": "not in the template",
                         "old": value, "new": "", "impact": ORPHANED})
    for name, t in declared.items():
        if t.get("default") is None and name not in saved.tokens:
            rows.append({"kind": "token", "datasource": "", "item": name, "change": "no value saved",
                         "old": "", "new": "required", "impact": NEEDS_VALUE})
    return rows


def _short(sha) -> str:
    return str(sha or "")[:12]


def _style_decision(answers: dict, before: Optional[dict], new: dict, style, scopes, force, on_clash, palettes,
                    no_style: bool, strict: bool) -> dict:
    """What `template update` does about the style, from evidence on disk (the answers' `style` entry, the manifests'
    baked `style` entries, the options): `{"rows": [...], "notes": [...], "apply": None | {...}}`. `apply` names what
    `apply_template` is called with: `style` (a dict or what the caller gave), `scopes`, `force`, `on_clash`, `palettes`
    and the `source` (`given` or `stored`). Nothing is written. With `strict` a stored style whose values do not match
    its hash (or are not a style) raises `TemplateError`; without it the row says `needs-style`."""
    from .style import FORMAT_SCOPES, FORMAT_CLASH_POLICIES, StyleUsageError, StyleError, _check_style
    from .styleformat import _resolve_style
    from .templates import stored_style_values, style_values_sha256

    opts = (scopes, force, on_clash, palettes)
    if style is None and any(v is not None for v in opts):
        raise StyleUsageError("the style options (style_scopes, style_force, style_on_clash, style_palettes) need a style")
    if style is not None and no_style:
        raise StyleUsageError("a style and no_style contradict each other: give a style or drop the stored one, not both")
    rows: list = []
    notes: list = []

    def row(change, name, old, new_, impact):
        rows.append({"kind": "style", "datasource": "", "item": name or "", "change": change,
                     "old": _short(old), "new": _short(new_), "impact": impact})

    # a style baked into a revision comes with the template: the author's revision is authoritative
    old_base = (before or {}).get("style") if before is not None else None
    new_base = new.get("style")
    if isinstance(new_base, dict) and not isinstance(old_base, dict) and before is not None:
        row("style-added", new_base.get("name"), None, new_base.get("sha256"), AUTO_CARRY)
    elif isinstance(new_base, dict) and isinstance(old_base, dict) and old_base.get("sha256") != new_base.get("sha256"):
        row("style-changed", new_base.get("name"), old_base.get("sha256"), new_base.get("sha256"), AUTO_CARRY)
    elif isinstance(old_base, dict) and not isinstance(new_base, dict):
        row("style-removed", old_base.get("name"), old_base.get("sha256"), None, "")
        notes.append(f'the old revision had a baked style "{old_base.get("name")}"; the new one has none')

    entry = answers.get("style") if isinstance(answers.get("style"), dict) else None
    decision = None
    if style is not None:
        scopes = tuple(scopes) if scopes is not None else ("workbook", "dashboards")
        bad = [x for x in scopes if x not in FORMAT_SCOPES]
        if bad or not scopes:
            raise StyleError(f"unknown scope {bad[0] if bad else ''!r}; choose from {', '.join(FORMAT_SCOPES)}")
        force, on_clash, palettes = bool(force), on_clash or "skip", bool(palettes)
        if on_clash not in FORMAT_CLASH_POLICIES:
            raise StyleError(f"on_clash must be one of {', '.join(FORMAT_CLASH_POLICIES)}, got {on_clash!r}")
        if force and on_clash == "fail":
            raise StyleUsageError("style_force and style_on_clash='fail' contradict each other: force replaces what 'fail' refuses")
        resolved = _resolve_style(style, palettes)
        sha = style_values_sha256(stored_style_values(resolved, palettes))
        name = resolved.get("name")
        if entry is not None and entry.get("sha256") == sha:
            row("style-reapplied", name, sha, sha, RE_APPLIED)
            notes.append(f'same style as before: "{name}" (sha256 {_short(sha)}) is applied again with the options given')
        elif entry is not None:
            row("style-changed", name, entry.get("sha256"), sha, RE_APPLIED)
            notes.append(f'applying the style "{name}" (sha256 {_short(sha)}) instead of the one stored with the old workbook')
        else:
            row("style-added", name, None, sha, RE_APPLIED)
        decision = {"style": resolved, "scopes": scopes, "force": force, "on_clash": on_clash, "palettes": palettes,
                    "source": "given", "name": name, "sha256": sha}
    elif entry is not None and no_style:
        row("style-removed", entry.get("name"), entry.get("sha256"), None, "")
        notes.append(f'the style "{entry.get("name")}" stored with the old workbook is not applied (--no-style)')
    elif entry is not None:
        values = entry.get("values")
        problem = None
        if not isinstance(values, dict):
            problem = ("the old workbook recorded the style but not its values (it was made by a development build); "
                       "pass a style to apply one")
        else:
            try:
                _check_style(copy.deepcopy(values))
            except StyleError as e:
                problem = f"the style stored with the old workbook is not a valid style: {e}"
            else:
                if style_values_sha256(values) != entry.get("sha256"):
                    problem = "the stored style does not match its hash (sha256): the values were changed after the workbook was made"
        if problem is not None and isinstance(values, dict) and strict:
            raise TemplateError(f'{problem}. Pass a style (--style) to apply one, or --no-style to drop it')
        if problem is not None:
            row("style-removed", entry.get("name"), entry.get("sha256"), None, NEEDS_STYLE)
            notes.append(f'the style "{entry.get("name")}" cannot be applied again: {problem}')
        else:
            scopes_ = tuple(entry.get("scopes") or ("workbook", "dashboards"))
            decision = {"style": values, "scopes": scopes_, "force": bool(entry.get("force")),
                        "on_clash": entry.get("on_clash") or "skip", "palettes": bool(entry.get("palettes")),
                        "source": "stored", "name": entry.get("name"), "sha256": entry.get("sha256")}
            row("style-reapplied", entry.get("name"), entry.get("sha256"), entry.get("sha256"), RE_APPLIED)
            notes.append(f're-applied the style "{entry.get("name")}" (sha256 {_short(entry.get("sha256"))}) stored with the old workbook')
            if isinstance(new_base, dict):
                notes.append(f'the new revision also carries the baked style "{new_base.get("name")}": its formats are '
                             f'already in the workbook, so they are kept and the stored style fills only what they did not set'
                             + (" (replacing, as recorded: force)" if decision["force"] else ""))
    return {"rows": rows, "notes": notes, "apply": decision}


def _readable_data(answers: dict, datasource: Optional[str], data):
    """The new data, for type checks: the one passed, else the file the answers name; None when unreadable."""
    if data is not None:
        return read_data(str(data)) if not hasattr(data, "fields") else data
    entry = _answers_entry(answers, datasource) if datasource else (_answers_entries(answers) or [{}])[0]
    file = (entry.get("data") or {}).get("file")
    if not file:
        return None
    if not Path(file).is_absolute() and answers.get("_base_dir"):
        file = str(Path(answers["_base_dir"]) / file)
    try:
        return read_data(file, datasource=(entry.get("data") or {}).get("datasource"),
                         sheet=(entry.get("data") or {}).get("sheet"))
    except (OSError, ValueError):
        return None


def _prepare(template, workbook, old, data):
    new = template if isinstance(template, Template) else load_template(str(template))
    answers = load_answers(workbook if isinstance(workbook, dict) else str(workbook))
    saved_template = answers.get("template") or {}
    if new.id and saved_template.get("id") not in (None, new.id):
        raise TemplateError("these answers were made for another template "
                            f"(id {saved_template['id']}, this one is {new.id})")
    before = _manifest_of(old) or saved_template.get("manifest")
    first = (_answers_entries(answers) or [{}])[0].get("datasource")
    saved = _Saved(answers, _readable_data(answers, answers.get("datasource") or first, data))
    return new, answers, before, saved


def diff_template_revisions(old: Union[Template, dict, PathLike], new: Union[Template, dict, PathLike]) -> pd.DataFrame:
    """What changed between two revisions of a template, with no workbook involved (the `impact` column
    stays empty). Fields are matched by `uid`, then by name, then a field that kept its source column or
    caption but changed its local name counts as renamed. See `template_update_report` for the columns."""
    return pd.DataFrame(_diff(_manifest_of(old), _manifest_of(new), None)[0], columns=REPORT_COLUMNS)


def template_update_report(
    template: Union[Template, PathLike],
    workbook: Union[str, os.PathLike, dict],
    old: Union[Template, dict, PathLike, None] = None,
    data: Union[PathLike, DataSource, None] = None,
    style: Union[dict, PathLike, TwbParser, None] = None,
    style_scopes=None,
    style_force=None,
    style_on_clash=None,
    style_palettes=None,
    no_style: bool = False,
) -> pd.DataFrame:
    """What a newer template revision changes for a workbook made from an older one. Writes nothing.

    `workbook` is a workbook made by `apply_template`, or its answers (see `load_answers`). The "before" is
    `old` (a template, its manifest or its path), else the manifest the answers kept; with neither the
    report only checks the new template against the answers. Columns: `kind` (field, parameter, worksheet,
    dashboard, datasource), `datasource`, `item`, `change` (added, removed, renamed, caption, required, type,
    role, default, allowed values), `old`, `new`, and `impact` on the saved answers: `auto-carry`,
    `needs-mapping`, `orphaned`, `type-conflict`, `optional` (a new field no sheet needs), or empty. `data`
    is the new data file, read to check column types (default: the file the answers name, if it still reads).

    Style rows (`kind` `style`; `change` `style-added`, `style-removed`, `style-changed`, `style-reapplied`; `impact`
    `auto-carry` for a style baked into the new revision, `re-applied` for one `update_from_answers` writes again, and
    `needs-style` for one the old workbook recorded without its values) come from the manifests, the answers and the
    `style*` arguments, which mean what they do for `update_from_answers`. Nothing is planned or checked against a workbook.
    """
    new, answers, before, saved = _prepare(template, workbook, old, data)
    rows = _diff(before, new.manifest, saved)[0] if before else _state_rows(new.manifest, saved)
    rows = rows + _style_decision(answers, before, new.manifest, style, style_scopes, style_force, style_on_clash,
                                  style_palettes, no_style, strict=False)["rows"]
    return pd.DataFrame(rows, columns=REPORT_COLUMNS)


def update_from_answers(
    template: Union[Template, PathLike],
    workbook: Union[str, os.PathLike, dict],
    output_path: Optional[PathLike] = None,
    overwrite: bool = False,
    report: Optional[dict] = None,
    allow_missing: bool = False,
    mapping: Union[str, os.PathLike, pd.DataFrame, None] = None,
    old: Union[Template, dict, PathLike, None] = None,
    data: Union[PathLike, DataSource, None] = None,
    datasource: Optional[str] = None,
    sheet: Union[str, int, None] = None,
    experimental: bool = False,
    tokens: Optional[dict[str, str]] = None,
    style: Union[dict, PathLike, TwbParser, None] = None,
    style_scopes=None,
    style_force=None,
    style_on_clash=None,
    style_palettes=None,
    no_style: bool = False,
    plan_only: bool = False,
) -> Optional[str]:
    """Apply a newer revision of a template to the data and answers of a workbook made from an older one;
    return the new workbook's path, or None when the answers were made from exactly this template (then
    there is nothing to do, and `report["status"]` is `"unchanged"`).

    Saved column choices follow a field that was renamed in the template. It stops with `TemplateError`
    when a required field has no column (a new one, or one whose saved column no longer fits), unless
    `allow_missing` (its sheets will break) or an edited `mapping` supplies it. A token the new revision
    added that has no default and no saved value stops it too (`impact` `needs-value`): pass `tokens=`; a saved
    token value the template no longer has is dropped and reported. A saved parameter value the
    template no longer accepts is dropped, so the parameter takes the template's default; `report` says
    which. `data` overrides the data file the answers name (`sheet` picks its worksheet, for Excel). The output defaults to
    `<workbook>_r<revision>.twbx` beside the workbook; nothing is overwritten unless `overwrite`.

    `report` is filled with `status`, `changes` (the stage A table), `needs_mapping`, `conflicts`,
    `dropped_parameters`, `dropped_tokens`, `needs_value`, `columns_added`, `columns_removed`, `id_checked` (False when the template or the
    answers predate template ids, so they could not be matched) and `output`.
    """
    new, answers, before, saved = _prepare(template, workbook, old, data)
    report = report if report is not None else {}
    sha = (answers.get("template") or {}).get("manifest_sha256")
    if sha and sha == new.manifest_sha256:
        report.update(status="unchanged", changes=pd.DataFrame(columns=REPORT_COLUMNS), output=None)
        return None
    id_checked = bool(new.id and (answers.get("template") or {}).get("id"))
    entries = [e for e in _answers_entries(answers) if (e.get("data") or {}).get("file")]
    if datasource is None and len(entries) > 1:
        raise TemplateError("the workbook was made from several datasources; update handles one at a time "
                            "(pass datasource=)")
    rows, renames = _diff(before, new.manifest, saved) if before else (_state_rows(new.manifest, saved), {})
    decision = _style_decision(answers, before, new.manifest, style, style_scopes, style_force, style_on_clash,
                               style_palettes, no_style, strict=True)
    changes = pd.DataFrame(rows + decision["rows"], columns=REPORT_COLUMNS)
    report["style_notes"] = decision["notes"]

    carried = copy.deepcopy(answers)
    for entry in carried.get("datasources") or []:
        moved = renames.get(entry.get("datasource"), {})
        entry["mapping"] = {moved.get(f, f): c for f, c in (entry.get("mapping") or {}).items()}
    top = renames.get(carried.get("datasource"), {})
    carried["mapping"] = {top.get(f, f): c for f, c in (carried.get("mapping") or {}).items()}
    saved_params = carried.get("parameters") or {}
    params_by = {p["caption"]: p for p in new.manifest.get("parameters", [])}
    dropped = []
    for caption, literal in list(saved_params.items()):
        p = params_by.get(caption)
        if p is None or not _accepts(new.manifest, p, literal, saved):
            dropped.append(caption)
            del saved_params[caption]

    saved_tokens = carried.get("tokens") or {}
    token_names = {t["name"] for t in new.manifest.get("tokens") or []}
    dropped_tokens = [n for n in list(saved_tokens) if n not in token_names]
    for n in dropped_tokens:
        del saved_tokens[n]
    plan = resolve_apply(new, data, mapping=mapping, datasource=datasource, answers=carried, sheet=sheet,
                         experimental=experimental, tokens=tokens)
    prior = _answers_entry(carried, plan.entry["name"])
    # a saved column whose type no longer fits the field is not kept: the field is asked for again
    conflicts = []
    by_field = {f["name"]: f for f in plan.entry["fields"]}
    if mapping is None:
        for i, r in plan.mapping.iterrows():
            f = by_field[r["field"]]
            if r["status"] == "from answers" and not f.get("customized") \
                    and _type_status(_physical(f), plan.data.datatype(r["mapped_to"])) == "type mismatch":
                conflicts.append(r["field"])
                plan.mapping.loc[i, ["mapped_to", "data_type", "score"]] = ["", "", None]
                plan.mapping.loc[i, "status"] = "type conflict"
    needs = [f for f in plan.entry["fields"] if f["required"] and not
             (plan.mapping.loc[plan.mapping["field"] == f["name"], "mapped_to"] != "").any()]
    before_cols = (prior.get("data") or {}).get("columns")
    report.update(
        status="updated", changes=changes, conflicts=conflicts, dropped_parameters=dropped, id_checked=id_checked,
        dropped_tokens=dropped_tokens,
        needs_value=[t["name"] for t in new.manifest.get("tokens") or []
                     if t.get("default") is None and t["name"] not in plan.tokens],
        needs_mapping=[f["name"] for f in needs],
        columns_added=sorted(set(plan.data.names()) - set(before_cols)) if before_cols is not None else None,
        columns_removed=sorted(set(before_cols) - set(plan.data.names())) if before_cols is not None else None,
    )
    if report["needs_value"]:
        raise TemplateError("update stopped: no value for token(s) " + ", ".join(report["needs_value"])
                            + " (the new revision added them with no default; pass tokens=)")
    if needs and not allow_missing:
        sheets = sorted({s for f in needs for s in f.get("used_by") or []})
        raise TemplateError(
            "update stopped: no column for required field(s) "
            + ", ".join(f.get("caption") or f["name"].strip("[]") for f in needs)
            + (f"; sheets that would break: {', '.join(sheets)}" if sheets else "")
            + " (map them with mapping=, or pass allow_missing)")

    todo = decision["apply"]
    style_kw: dict = {}
    if todo is not None:
        style_kw = dict(style=todo["style"], style_scopes=todo["scopes"], style_force=todo["force"],
                        style_on_clash=todo["on_clash"], style_palettes=todo["palettes"])
    if plan_only:
        report.update(status="planned", output=None)
        if todo is not None:
            probe: dict = {}
            apply_template(new, plan.data, mapping=plan.mapping, params=plan.params, datasource=plan.entry["name"],
                           allow_missing=True, answers=carried, tokens=plan.tokens, report=probe, _dry_run=True, **style_kw)
            report["style_plan"] = probe["style_plan"]
        return None

    if output_path is None:
        src = Path(str(workbook))
        output_path = str(src.with_name(f"{src.stem}_r{new.revision}.twbx")) if src.suffix.lower() == ".twbx" \
            else default_output_path(new, plan.data)
    if not isinstance(workbook, dict) and Path(output_path).resolve() == Path(str(workbook)).resolve():
        raise OutputRefusedError(f"refusing to overwrite an input: {output_path}")
    applied: dict = {}
    out = apply_template(new, plan.data, mapping=plan.mapping, params=plan.params, output_path=output_path,
                         datasource=plan.entry["name"], allow_missing=allow_missing, overwrite=overwrite,
                         answers=carried, tokens=plan.tokens, report=applied, **style_kw)
    if todo is not None:
        report["style"] = {**applied["style"], "source": todo["source"]}
    report["output"] = out
    return out
