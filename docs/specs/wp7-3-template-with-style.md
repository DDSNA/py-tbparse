# WP7 slice 3: templates that carry a style (`apply_template(style=)`, `template make --with-style`)

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse). Spec only: no code is written by this page. Written 2026-12-12 against `main` at `8a2fce7`. Plan: [../wp7-style-plan-slice2.md](../wp7-style-plan-slice2.md) (lines 32 and 39, open question Q8). Style pages: [../styles.md](../styles.md), [../style-model.md](../style-model.md). Template page: [../templates.md](../templates.md).

Marks: **READ** = from code or docs I read on that commit; **VERIFIED** = I ran it. Nothing below says a result works in Tableau: no output of this slice has been opened in Tableau Desktop by me. Q8 waited for the owner's Tableau checks (rows 42 to 45 of [../tableau-check.md](../tableau-check.md)); the owner has since said they were all done, but the results were not recorded, so this spec does not rely on any outcome (owner question 1).

## 1. Goals and non-goals

Goals
- `apply_template(style=...)`: after the template is filled with data, parameters and tokens, write a style's formatting onto the output workbook with the same engine and the same rules as `style apply`. READ: `plan_style` / `build_styled` / `apply_style` in `py_tbparse/styleformat.py` already take a `.twbx` target and keep its other members.
- `template make --with-style STYLE`: make a template whose workbook already carries that formatting, so every workbook applied from it looks the same without a second step.
- Same clash rule as `style apply`: a format the target already has counts as explicit and is kept, unless `force`.
- A plan the user can read before anything is written, and a report after.

Non-goals (stay as in slice 2)
- Recolouring marks, per-value colours, `field=` formats, `encoding`, number formats, device layouts, bitmaps, `_.fcp.*` content (READ: plan page non-goals list).
- Merging or inheriting styles; installing fonts.
- Editing a template or output in place: output is always a new file (READ: `_write_new` / `_open_new` refuse an existing file).
- `template update` carrying a style forward, and a GUI control for it (follow-ups; owner question 5).
- A new style file version. The style is the existing `py-tbparse-style` v1/v2 file (READ: `STYLE_VERSION = 2` in `py_tbparse/style.py`).

## 2. What exists today (READ unless marked)

- `make_template(parser, output_path, name, description, keep_data, overwrite, template_id, revision_of, tokens)` deep-copies the workbook XML, scrubs credentials, strips extracts and packs a `.twbx` with `template.json`. It has no style argument. So a template made today already **keeps the source workbook's own formatting and palettes** (they are part of the copied XML).
- `apply_template(template, data, mapping, params, output_path, datasource, data_datasource, allow_missing, overwrite, report, answers, profile, sheet, experimental, tokens)` deep-copies `template.parser.xml_doc`, fills tokens, replaces the connection, sets parameters, then serialises with `etree.tostring(doc)` and packs with `_package`, adding `template-answers.json` and dropping `template.json`. Style is not touched.
- Style engine (`styleformat.py`): `plan_style(target, style, scopes, dashboards, sheets, force, on_clash) -> DataFrame` (columns `scope, target, where, attr, current, new, action, reason`; actions `add, same, skip, force, unsupported, no-target, fail`), `build_styled(...) -> bytes` (also `palettes`, `palette_on_clash`, `report`) and `apply_style(...) -> path`. Defaults: scopes `("workbook", "dashboards")`, `force=False`, `on_clash="skip"`. `sheets` scope is opt-in. The writers work on an lxml doc (`_write_workbook_rows(doc, rows)`, `_write_dashboard_rows`, `_write_sheet_rows`) and `build_styled` serialises with `_serialize_workbook(parser, doc)`; there is **no public function that styles an already open doc**, which slice 3 needs (section 4.3).
- VERIFIED (ran it with `.venv/bin/python` on `tests/fixtures/style`): a template made from `format-bare.twb` and styled with `format.style.json` plans `add: 27`; one made from `format-target.twb` plans `skip: 13, add: 7, same: 7`. `apply_style` on a `.template.twbx` writes a `.twbx` whose members are the workbook and `template.json`, and `load_template` still reads it. `plan_style(..., force=True, on_clash="fail")` raises `StyleError`, which the CLI turns into exit 4 (`exit_code_for`).
- Exit codes today (READ, `errors.py`, `cli.py`): `TemplateError` and `StyleError` are `PyTbparseError`, so exit 4; `StyleClashError` is a `RefusedError`, exit 5; `StyleUsageError` is a `UsageError`, exit 2; `OutputRefusedError` exit 5. `style apply` returns 1 for a dry run that finds a `fail` row, 5 for the same with `--write`, 7 when `--write` succeeded but `unsupported`/`no_target` rows were not written, 0 otherwise. `template apply` without `--write` returns 0; with `--write` 0 on success.

## 3. The design in one paragraph

Style is applied **to a workbook document, once, at the end of the run that writes it**. `make_template(style=...)` styles the template's own workbook copy (the template then simply contains the formatting). `apply_template(style=...)` styles the output copy after tokens, connection and parameters. No style file is stored inside the template and nothing is re-applied later. The template's manifest records only where the style came from, so a reader can tell. This keeps the template a plain `.twbx` that Tableau opens as before, adds no new member to the zip, and keeps `template update`, `drift` and `check` untouched. The alternative (store `style.json` in the template and apply it on every apply) is owner question 2.

## 4. API

### 4.1 `apply_template` (new keyword arguments, all after `tokens`, all optional)

```python
apply_template(template, data=None, mapping=None, params=None, output_path=None, datasource=None,
               data_datasource=None, allow_missing=False, overwrite=False, report=None, answers=None,
               profile=None, sheet=None, experimental=False, tokens=None,
               style=None,                      # style dict | *.style.json path | workbook path | None
               style_scopes=("workbook", "dashboards"),
               style_force=False,
               style_on_clash="skip",           # "skip" | "fail", as for style apply
               style_palettes=False) -> str
```

- `style=None` changes nothing: no behaviour or output byte differs from today (test, section 8).
- `style` is anything `_resolve_style` accepts (READ): a dict, a `*.style.json`, or a `.twb`/`.twbx` whose formatting is extracted (palettes only when `style_palettes`). A `.tps` is refused (it has no formatting; READ `_format_target`).
- `style_force=True` with `style_on_clash="fail"` raises `StyleUsageError` (exit 2). Note the slice 2 engine raises a plain `StyleError` (exit 4, VERIFIED above) for the same mistake; the new entry points check it first. Whether to also move `plan_style` to the usage class is a one-line follow-up, not part of this slice.
- `style_palettes` is `False`; palette clash policy is not exposed here (see section 6).
- `report` gets, when a style was given, `report["style"]` with the keys `build_styled` already fills (`added, same, skipped, forced, unsupported, no_target, failed, warnings, counts`) plus `name` (the style's name) and `sha256` (of the canonical JSON the style resolved to).
- Order inside the function: resolve the style and plan it against the filled doc **before** `_write_new`; a `fail` row raises `StyleClashError` (exit 5) and nothing is written, as in `build_styled` (READ).

### 4.2 `make_template`

```python
make_template(parser, output_path=None, name=None, description=None, keep_data=False, overwrite=False,
              template_id=None, revision_of=None, tokens=None,
              style=None, style_scopes=("workbook", "dashboards"), style_force=False,
              style_on_clash="skip", style_palettes=False) -> str
```

- The style is written onto the deep-copied doc after `_scrub` and `_strip_extracts`, before `etree.tostring`. Same rules and same errors as 4.1.
- `build_manifest` gains one additive key, only when a style was applied: `"style": {"name", "sha256", "scopes", "force", "applied", "skipped"}` where the last two are counts. Older readers ignore it (READ: the `tokens` key was added the same way, "additive: older readers ignore it"). `MANIFEST_VERSION` stays 2 (owner question 6 if a bump is wanted).
- `revision_of` keeps working; the new revision records its own style entry, or none. A revision made without `style=` does **not** inherit the earlier style entry (the formatting is in the workbook XML anyway; the entry is provenance and would be misleading if the new revision was edited).

### 4.3 Internal change needed (no public name unless a test needs one)

Add `style_doc(doc, style, scopes, dashboards, sheets, force, on_clash, palettes, palette_on_clash, report)` to `styleformat.py`, containing what `build_styled` does between `_plan_formats` and `_fill_format_report`, and make `build_styled` call it (pure refactor, its tests must not change). `templates.py` calls it; `templates.py` already imports from the style module (READ: `style.py` uses `_templates._now`), so mind the import cycle: import inside the function, as `style.py` does for templates. If it is made public it needs a bullet in `docs/api.md` and a docstring (`tests/test_api_doc.py`).

`apply_template_folder(... style=, style_scopes=, style_force=, style_on_clash=)` passes the same values through to every file (one extra argument group; the style is read once). `template update` gets nothing in this slice.

## 5. CLI

```
py-tbparse template make WORKBOOK [-o OUT] [--name N] [--description D] [--keep-data] [--token NAME=DEFAULT]
        [--with-style STYLE] [--style-scope LIST] [--style-force] [--style-on-clash {skip,fail}] [--style-palettes]

py-tbparse template apply TEMPLATE [--data ...] [existing options] [--write [PATH]]
        [--style STYLE] [--style-scope LIST] [--style-force] [--style-on-clash {skip,fail}] [--style-palettes]

py-tbparse template apply-folder TEMPLATE DIR [existing options]
        [--style STYLE] [--style-scope LIST] [--style-force] [--style-on-clash {skip,fail}] [--style-palettes]
```

- `STYLE` is a `.style.json` or a `.twb`/`.twbx` (as `style apply`). `--style-scope LIST` takes `workbook,dashboards,sheets` with the same default and parser as `style apply --scope`. Per-dashboard and per-sheet narrowing (`--dashboard`, `--sheet`) is left out: names belong to the template, not the data (owner question 4 if wanted).
- The names say "style-" because `template apply` already has `--sheet` (an Excel sheet), `--write` and `--format`.
- `--style-force` with `--style-on-clash fail`, and any `--style-*` option without `--with-style`/`--style`, is a usage error: `ap.error`, exit 2.
- `template apply` without `--write`: prints the mapping as today, then (when `--style` is given) the style plan table in `--format` to stdout after the mapping, with the same summary lines `style apply` prints on stderr ("N format(s) would be kept because the target already sets them ..."). It plans against the template's workbook with tokens filled and the connection replaced, using the same code path as the write (build in memory, do not write). Exit 0 if no `fail` row, 1 if a `fail` row exists (the `style apply` dry-run rule; also the owner's dry-run answer of 2026-11-20 in `ROADMAP.md`, READ in `docs/specs/README.md`).
- `template make --with-style` has no dry run (as `template make` has none); `template apply` is where the plan is read. A `--dry-run` for make is not in this slice.
- Stderr after a write: `wrote OUT (N field(s) mapped, M missing, K parameter(s) set)` (unchanged), then the per-scope counts line and the "kept (the target already sets them): ..." line as `style apply` prints them, then `formats were added to the workbook; marks keep their colours; nothing here has been opened in Tableau`.
- `template apply-folder`: one style read, applied to each file's output. A `fail` row makes **that file** a `status=error` row in `summary.csv` (nothing written for it) and the run exits 7 as for any skipped or failed file (READ: `_run_apply_folder`). `summary.csv` gets four columns only when `--style` is given: `style_added`, `style_kept`, `style_forced`, `style_unwritten`.

## 6. Behaviour when the target already has a style

The rule is slice 2's rule, unchanged (READ: `_clash_row`, `_flagged_row`, `docs/styles.md`):
- A format the target already has for the same element, attribute and scope is **explicit**, even if it is Tableau's own default (margin 4, no border). Same value: `same`. Another value: `skip` (kept, said in the plan) with the default `style_on_clash="skip"`, `fail` with `"fail"`, `force` with `style_force=True` (replaced in place).
- A format inside a feature-flagged `_.fcp.*...style` block is explicit and never edited; `force` adds a plain format beside it.
- Consequence for templates (VERIFIED on the fixtures above: 13 of 27 planned rows were `skip` for a target that already had formats): a template made from a real, formatted workbook already holds most of the formats a style would set, so `--with-style` and `--style` without `--style-force` will keep most of them. This is the same behaviour as `style apply` and is stated in the report, but a user who wants a house style over an existing workbook needs `--style-force`. Whether to default differently for templates is owner question 3.
- Palettes: only with `style_palettes`; a palette already in the workbook with other colours follows the existing palette policy `fail` (READ: `apply_style` default `palette_on_clash="fail"`), which raises `StyleClashError` (5). No separate `--style-palette-on-clash` in this slice; use `style apply --palettes --palette-on-clash ...` first if another policy is needed (owner question 4 lists it).

### on_clash summary

| Case | Library | CLI result |
| --- | --- | --- |
| default (`skip`), formats kept | report `skipped` lists them | exit 0 (dry run and write) |
| `fail`, a format would be kept | `StyleClashError`, nothing written | dry run 1, write 5 |
| `force`, formats replaced | report `forced` | exit 0 |
| `force` with `fail` | `StyleUsageError` | 2 |
| `unsupported` or `no-target` rows (a dashboard with no title zone, a storyboard) | listed in report | write succeeded: 7; dry run: 0 |
| style palettes clash (with `style_palettes`) | `StyleClashError` | 5 |

## 7. Exit codes (precedence 3, 2, 4, 5, 6, 7, 1, 0; READ `PRECEDENCE` in `errors.py`)

| Situation | Code |
| --- | --- |
| template/apply/make done; style plan clean or `skip`/`force` | 0 |
| dry run (`template apply` without `--write`) finds a `fail` row | 1 |
| `--style-force` with `--style-on-clash fail`, `--style-*` without a style, unknown scope name | 2 |
| unexpected exception | 3 |
| style file missing, unreadable or invalid; `.tps` given as style; template or data unreadable (all as today) | 4 |
| `fail` row on `--write`; output exists; palette name clash under `fail` | 5 |
| integrity (6) | not produced by this slice: style writes formats, never references. If a corpus test shows a new dangling reference it is a bug, not a code |
| `--write` succeeded but some style rows were `unsupported`/`no-target`; `apply-folder` with a skipped or failed file | 7 |

When several apply, the highest-precedence code wins, as everywhere else. `docs/cli.md` exit-code table gets the `template make --with-style` and `template apply --style` rows.

## 8. What a template file stores

- READ: a template is a `.twbx` with the workbook, the other packaged members (data only with `--keep-data`) and `template.json` (format `py-tbparse-template`, version 2: `id`, `revision`, `name`, `description`, `source`, `created`, `created_with`, `datasources`, `parameters`, `worksheets`, `dashboards`, optional `tokens`).
- Slice 3 adds at most the optional `style` provenance key (section 4.2). It holds no formatting values and no paths. Credentials: none (the style file never holds any; answers and manifest are scanned by `_reject_credentials` where that already runs).
- The style itself lives in the workbook XML (`<style>`, zone `<zone-style>`, sheet `table/style`, optionally `<preferences>` palettes), as written by the slice 2 writers.
- `template-answers.json` (output workbooks) gets the same optional `style` provenance entry plus the options used (`scopes`, `force`, `on_clash`), so `--answers` can repeat a run. `ANSWERS_VERSION` stays 2; `load_answers` already ignores keys it does not know (READ: it checks format, version and credentials only). Repeating a run from answers does **not** re-apply a style unless `--style` is given again; the entry is a record, not an instruction (owner question 2 changes this).
- `check_template` (T001 to T010), `check_drift`, `template show --markdown` ignore the new key; `template show --markdown` prints a "Style" line when the key is present (one line: name, sha256 prefix, counts).

## 9. Tests to write

Unit (new file `tests/test_template_style.py`; fixtures from `tests/fixtures/style/` and `tests/fixtures/public`, hand-made where needed; no use of `tests/corpus`)
1. `style=None` (both entry points) gives bytes identical to today's output for the same inputs (compare with a run on a copy of `main`'s behaviour: same member names, same workbook bytes).
2. `apply_template(style=format.style.json)` on a template made from `format-bare.twb`: the plan counts equal `plan_style` on the filled workbook; the output has the formats; `template-answers.json` holds the `style` entry; the output is a valid workbook for `validate_workbook` and the XSD check (`schema_check.new_schema_errors`).
3. Same on a template made from `format-target.twb`: default keeps (`skipped` > 0, values unchanged), `style_force=True` replaces them (`forced` > 0), `style_on_clash="fail"` raises `StyleClashError` and writes no file.
4. `style_force` with `style_on_clash="fail"` raises `StyleUsageError`; a `.tps` as style raises `StyleError`; an unknown scope raises `StyleError`.
5. `make_template(style=...)`: the template workbook has the formats; `load_template` reads it; manifest has the `style` key with counts; a template made without a style has no `style` key; `revision_of` does not inherit the key.
6. Template made with a style, then applied with data: formats survive the apply (no loss, same plan on a second pass is all `same`).
7. Tokens and parameters still work with a style (a token in a title, a parameter set) and the style does not touch them.
8. Idempotence: applying the same style twice (second time to the first output as a template-like input) plans only `same`/`skip`.
9. `apply_template_folder(style=...)`: every output styled; a file whose style fails is a `status=error` row; `summary.csv` has the four style columns only with a style; exit 7 for a mixed run.
10. CLI (`tests/test_cli.py` style, `capsys`): dry run prints the plan and exits 0, a `fail` row exits 1; `--write` with `fail` exits 5 and writes nothing; `--style-*` without a style exits 2; `--write` with unsupported rows exits 7; every code in section 7 appears at least once in a test (`tests/test_exit_codes.py` has the pattern). `tests/test_exit_table_docs.py` (READ: it exists) must still pass after the `docs/cli.md` rows are added.
11. Public names: any new `__all__` name has its `docs/api.md` bullet and a docstring.

GUI: none in this slice (non-goal), so no Playwright test. If owner question 5 says yes, a separate package adds a style picker to the Templates view with the 50k-row rule respected (the plan table is small; cap it anyway).

Corpus test (needs the fetched corpus; same pattern as `test_style_formats_on_every_workbook` in `tests/test_corpus.py`, READ). Add `test_template_with_style_on_every_workbook(tmp_path)`:
- for each corpus workbook: `make_template(path, style=EXTRACTED, ...)` where `EXTRACTED = extract_style(parser, scopes=S, palettes=False)` of that same workbook (self-style, `S = FORMAT_SCOPES_TESTED`), and again with the fixed style `tests/fixtures/style/format.style.json`; then `apply_template` of that template to the workbook's own data shape is not needed: use the existing round-trip helper of `test_template_round_trip_on_every_workbook` (READ, `tests/test_corpus.py` line 67) for the data;
- nothing may raise; a self-style `make_template` must leave the workbook tree equal to a no-style `make_template` apart from `add` rows (the same allowance as the existing test: a modal summary may add to a zone or sheet that lacks the most frequent value); with `style_force=True` and scope `workbook` the tree is unchanged;
- the output of the fixed style adds no schema error and no dangling reference compared with the same template made without a style (`schema_check.new_schema_errors`, `validate_workbook`);
- a `KNOWN_FORMAT_ISSUES`-style dict for workbooks with a documented reason; the test fails on any other.
Run with `nice -n 10`, in the background with a timeout, as the existing corpus tests do; do not print corpus file names or contents into docs.

## 10. Docs to update (same PR as the code)

- `docs/templates.md`: a short "Carry a style" section (two commands, the keep/force rule, the 13-of-27 style example only if re-run then, the "not opened in Tableau" line) and a pointer from "What gets written".
- `docs/styles.md`: replace "Template integration ... is slice 3 and waits for the Tableau checks below" in "Not covered" with a link to the new section; add assumption 11 (a style written into a template is still there after `template apply`, and Tableau reads it as it reads the output of `style apply`; unchecked).
- `docs/cli.md`: the new options on `template make`, `template apply`, `template apply-folder` and the exit-code table rows.
- `docs/api.md`: new parameters are described in the existing `apply_template`/`make_template`/`apply_template_folder` bullets; a bullet for any new public name.
- `docs/tableau-check.md`: one new check row (template made with `--with-style` from `format-bare.twb` applied to data, opened: formats present, no dialog, not dropped on save). The owner runs it; nobody here claims the result.
- `docs/wp7-style-plan-slice2.md`: slice table row 3 status and the Q8 line point to this spec (done in this PR as a one-line pointer).
- `docs/ROADMAP.md`: card B8 (status and spec link). Not edited in this docs PR; the coordinator does it.
- Docstrings of `apply_template`, `make_template`, `apply_template_folder`; `CHANGELOG`-style notes if the project keeps them at release (not checked here).

## 11. Order of work for the builder

1. Refactor `build_styled` into `style_doc` (no behaviour change; existing style tests prove it).
2. `apply_template(style=)` and report, library tests 2 to 4, 6, 7.
3. `make_template(style=)` and manifest key, tests 5 and 8.
4. CLI for `template apply` / `make`, then `apply-folder`, tests 9 and 10.
5. Corpus test, docs, Tableau check row.
One package, one PR; no version bump in the branch unless a merge is planned (rule from the memory notes: bump `pyproject.toml` only when the owner asks for a merge).

## 12. Owner questions (each with a recommended default)

1. **Tableau checks 42 to 45.** You said all were done but the results were not recorded. Did all four pass (no dialog, formats present, not dropped on save)? If any failed, which? Recommended default: record the four results in `docs/tableau-check.md`, and build slice 3 only if rows 42 to 44 passed; if a row failed, fix slice 2 first.
2. **Store the style in the template and re-apply it at every apply, or bake it in once?** Baking (this spec) means the template is just a styled workbook and the style is applied on top of the template's own formats. Storing means a new zip member and a rule for what wins at apply time. Recommended default: bake in; record provenance only.
3. **Default for formats the template already has.** With the slice 2 rule most formats of a real template are kept, so `--with-style` without `--style-force` may change little. Recommended default: same rule as `style apply` (keep), with the report saying how many were kept and a hint to use `--style-force`; do not make force the default for templates.
4. **Per-dashboard or per-sheet narrowing and a palette clash policy in the template commands.** Recommended default: not in this slice; use `style apply` for those.
5. **GUI and `template update`.** Add a style picker to the Templates view and carry the style entry through `template update`? Recommended default: not now; a follow-up package after the CLI and library are merged.
6. **Manifest version.** Keep `MANIFEST_VERSION = 2` with an additive `style` key (older readers ignore it) or bump to 3? Recommended default: keep 2, as `tokens` did.
