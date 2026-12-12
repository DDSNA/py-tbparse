# WP7 slice 4: style follow-ups (Q2 pinned, title runs, a style picker in the Templates view, `template update` carrying the style)

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse). Spec only: no code is written by this page. Written 2026-12-12 against `main` at `7d40c70` (B8, #301, merged and **unreleased**; the last tag is `v0.6.1`). Plan: [../wp7-style-plan-slice2.md](../wp7-style-plan-slice2.md) (Q2 and Q4). Style pages: [../styles.md](../styles.md), [../style-model.md](../style-model.md). Template pages: [../templates.md](../templates.md), [wp7-3-template-with-style.md](wp7-3-template-with-style.md). Check list: [../tableau-check.md](../tableau-check.md).

Marks: **READ** = from code or docs I read on that commit; **VERIFIED** = I ran it. Nothing below says a result works in Tableau: no output of this slice has been opened in Tableau Desktop. "Schema-valid" is used only where a named test shows it (and only once the builder has written that test).

## 0. Owner decisions (2026-12-12, recorded as given; not re-asked)

- (a) **WP7 Q2 = YES.** Any format already present in a workbook, including Tableau's own boilerplate such as `margin 4`, counts as explicit, so a default restyle skips it. This changes the style writers (workbook rules, dashboards, sheets, formats) and needs new Tableau check rows.
- (b) **WP7 Q4 = YES.** Copy title run formatting (fonts inside `<run>`) without copying the text.
- (c) The next work is a GUI picker for a template's style plus `template update` carrying the style.
- (d) ONE spec for all three, then one builder PR later.
- (e) B8 (#301, merged as `7d40c70`) is unreleased; this work ships only on the owner's word.

### 0.1 A premise that does not match the code (read this first)

Decision (a) says Q2 "changes the style writers". I checked, and the shipped writers **already implement Q2 = YES**:
- READ: `_clash_row`, `_flagged_row` and the workbook branch of `_plan_formats` in `py_tbparse/styleformat.py` treat any present name-free format for the key as explicit; `_BOILERPLATE` ("margin 4", "border-style none", "border-width 0", "padding 0") is "information only, they still count as explicit"; `docs/styles.md` says the same for all three scopes.
- VERIFIED (ran `plan_style` with `tests/fixtures/style/format.style.json`, scopes workbook, dashboards, sheets, on `.venv/bin/python`): `format-bare.twb` plans `add: 27`; `format-target.twb` plans `skip: 13, add: 7, same: 7`. The kept rows include zone formats with a present value (for example `margin 2` against a wanted `8`).
- READ: `git show v0.6.0:py_tbparse/style.py` already holds the text "already sets this format; kept" (6 hits), so the rule shipped with the first release that had formatting writers. The docs still call Q2 "parked" (`docs/styles.md`, the dashboards bullet: "Whether such Tableau defaults should count as explicit is plan Q2; the owner parked it ... and the plan default stands"; also the sheets bullet), and the CLI/GUI line says "values Tableau writes by default (margin 4, no border); --force replaces them".

So (a) **changes no default for any existing user**. What it does change is: the rule becomes a decision instead of a parked default (docs and code comments say so), it gets pinned by a test per writer (section 2), the key definition gets one explicit edge (owner question 1), and it gets Tableau check rows (section 12). If the owner meant a different change (for example that Tableau boilerplate should be **overwritten** by default), that is the opposite of what (a) says and is not specified here; tell me and I will rewrite section 2 and section 6.

## 1. Scope

Built (one builder PR, steps in section 14):
1. **Q2 pinned** (section 2): tests that fail if any writer overwrites a present format without `force`; wording change in docs, CLI text and GUI text; one edge case settled (field-bound and other-scope formats, owner question 1); `boilerplate_kept` extended to all three scopes.
2. **Title run formatting** (section 3): a new opt-in scope `titles` for `extract_style`, `plan_style`, `build_styled`, `style apply`, `style extract`, the Formatting card, and `template make/apply --style-scope titles`.
3. **A style picker in the Templates view** (section 8): choose the style a template is made with, and the style an output is made with, with a plan the user reads first.
4. **`template update` carrying the style** (section 5).

Not built:
- Recolouring marks, `field=` formats, `encoding`, number formats, device layouts, bitmaps, `_.fcp.*` content, pane styles (all as in slice 2).
- Copying any title **text** (section 3.2) or creating a title that the target does not have.
- Storing formatting values inside a template or an answers file (provenance only, as B8).
- A GUI for `template update` (the GUI has no update view today; READ: no `/template/update` route in `webgui.py`).
- Changing the default scopes (`workbook`, `dashboards`) of any command.
- A release, a version bump or a ROADMAP edit (owner's word, coordinator edits `docs/ROADMAP.md`).

## 2. Q2 in detail: any present format is explicit

### 2.1 The rule (unchanged text, now a decision)

A format is **present** when the target already holds a `<format>` for the same key. The key is, per scope (READ, as built):
- workbook: `(element, attr, scope attribute)` in `/workbook/style/style-rule`; a format in a feature-flagged `<_.fcp.*...style>` block counts (never edited; `force` adds a plain format beside it);
- dashboards: zone roles `(dashboard, zone, attr)` in `zone-style`; dashboard rules `(dashboard, element, attr, scope)` in the dashboard's `<style>`; flagged blocks count;
- sheets: `(sheet, element, attr, scope)` in `table/style`; flagged blocks count;
- titles (new): `(sheet or dashboard, run position, attribute)` (section 3).

Present means present whatever its value: `margin 4`, `border-style none`, `border-width 0`, `padding 0` and a font Tableau picked are all explicit. Same value gives `same`; another value gives `skip` (`fail` with `on_clash="fail"`; `force` gives `force`, replaced in place). The plan is shown before anything is written.

### 2.2 What the builder changes for Q2

- `docs/styles.md`: remove "Q2 parked" and "the plan default stands" (dashboards bullet, sheets bullet); state "owner decision 2026-12-12: any present format is explicit". Keep the sentence that a default restyle changes nothing for margins on zones that already carry Tableau's `margin 4`, and say in the same place that `--force` is the way to restyle them.
- `docs/wp7-style-plan-slice2.md`: Q2 line points here ("answered YES 2026-12-12").
- CLI/GUI line: the text stays the same (it is accurate); `boilerplate_kept` is today counted for the dashboards scope only (READ: `_boilerplate_kept` filters `scope == "dashboards"`). Extend it to workbook and sheets rows (same four values) so the line is true for every scope; the report key keeps its name and gains no new key. Not a default change: a count and one line of text.
- A code comment in `styleformat.py` (`_BOILERPLATE`) names the decision instead of "plan Q2".

### 2.3 Edge case needing the owner (question 1)

Today a format that carries `field="..."` is a **different key**: the name-free format is added beside it and the bound one is left alone (READ, `docs/styles.md`). Read literally, (a) "any format already present" could include a field-bound format for the same element and attribute. The recommended default keeps the shipped key (a bound format is not the same format) and adds a report count `field_bound_present` per scope so the user can see how many keys have one. No behaviour changes either way until the owner answers.

### 2.4 Tests that pin Q2 (new file `tests/test_style_explicit.py`; fixtures hand-made from `tests/fixtures/style/`)
1. `test_boilerplate_is_explicit_per_writer`: for each of workbook (a `style-rule` with `margin 4`), dashboards (zone `margin 4`, `border-style none`, dashboard rule `padding 0`) and sheets (`table/style` rule with a boilerplate value), a default plan has no `add`/`force` for that key and a `skip` row whose `current` is the boilerplate value; the written output is byte-equal to the input for those keys; with `force=True` the value is replaced in place and position and other attributes are kept.
2. `test_same_value_is_same_not_skip` (including colour case).
3. `test_flagged_block_is_explicit` for each scope (existing tests cover it; this one asserts the Q2 wording in the reason text).
4. `test_boilerplate_kept_counts_all_scopes`: counts workbook, dashboards and sheets rows; the CLI line appears when `> 0`.
5. `test_default_scopes_unchanged`: `("workbook", "dashboards")` still the default of `plan_style`, `build_styled`, `style apply` and `apply_template(style=)`.
6. `test_field_bound_present_counted` (only if owner question 1 is answered "count it"; otherwise it asserts the count key exists and the bound format is untouched).

## 3. Q4 in detail: title run formatting, not the text

### 3.1 What exists (READ)
- Sheet titles: `worksheet/layout-options/title/formatted-text/run` (XSD attributes `fontname`, `fontsize`, `fontcolor`, `bold`, `italic`, `underline`, `fontalignment` exist; the builder checks the list against the XSD in the test, as the whitelists are checked). Dashboard titles: a title zone (`type-v2='title'`) with `formatted-text/run`. `fixtures/style/format-source.twb` has plain `<run>` titles, so a title may have no formatting attributes at all.
- Today `extract_style` never reads them (`test_extract_never_reads_panes_or_title_runs`) and the apply code never touches them (`test_sheet_title_runs_untouched`). Both tests are changed by this slice: they stay for the **default scopes** and a new pair is added for `titles`.

### 3.2 The rule: formatting yes, text never
- **Extract.** With scope `titles`, read, per kind (`sheet`, `dashboard`), the most frequent value of each whitelisted run attribute over all runs of that kind (a tie goes to the first in document order, as for zones; a tie or a spread is listed in `report["mixed"]` as today). Only attribute **names and values** are read. The run's text, and any text node, is never read, stored, hashed or printed. A run with no attribute contributes nothing.
- **Style file.** A new section `title_runs`: `{"sheet": {"fontname": "...", "fontsize": "...", "fontcolor": "#...", "bold": "true"}, "dashboard": {...}}`. It is a name-free, value-only section; the validator applies the existing checks (control characters, `_.fcp.` strings, duplicates, font warning) and rejects any key outside the whitelist and any value that looks like a field reference (`<[`, `[ds]`, `{{`). It is the only place a title can enter a style file, so a style file can never carry text.
- **Style file version.** `STYLE_VERSION` becomes 3 and a v3 file is written only when `title_runs` is non-empty (the Q6 rule of the plan: version only when needed). An older py-tbparse refuses it with its existing message ("style file version 3 is newer than this py-tbparse reads"), which is the right behaviour. Files without `title_runs` stay version 1 or 2, byte-for-byte as today. Owner question 3.
- **Apply.** A new scope `titles`, opt-in like `sheets` (`--scope titles`, GUI checkbox, `style_scopes=("titles",)`). Per target title and per `<run>`, per attribute:
  - the run has no such attribute: `add` (the attribute is set; the text and the run order are untouched);
  - the run has the attribute: explicit, per section 2 (`same` / `skip` / `fail` / `force`), including Tableau's own defaults (a run that says `fontname='Tableau Book'` keeps it);
  - the target has no title, or the title has no `<run>`: `no-target` (exit 7 after `--write`). **A title is never created**, because creating one would need text.
  - a title with several runs (mixed formatting inside one title): each run is its own row (`sheet title run 2`); this keeps a deliberate bold word bold only if the style does not set `bold` (it would be `skip` for a run that already has it, `add` for one that has none). The plan shows this, so a user can choose not to run `titles`.
  - runs inside a feature-flagged block are explicit and never edited (same as the other scopes).
- **Output.** Only attributes of existing `<run>` elements change; the document's other bytes stay. A test compares the text of every title before and after (section 11).
- Plan columns are unchanged (`scope, target, where, attr, current, new, action, reason`); `scope = titles`, `where = "sheet title run 1"` or `"dashboard title zone 6 run 1"`.

### 3.3 Why opt-in
The plan listed 111 of 200 corpus workbooks with run fonts; they hold most real fonts, and the XML does not tell a deliberate choice from a default. Opt-in keeps every existing command's output the same and makes the choice visible in the plan. Whether a run's own font wins over a workbook font in Tableau is not known; row 49 of the check list asks.

## 4. Exit codes (all commands in this spec; precedence 3, 2, 4, 5, 6, 7, 1, 0; READ `PRECEDENCE` in `errors.py`)

| Situation | Code |
| --- | --- |
| style plan clean, or only `skip`/`force`/`same`; update done | 0 |
| dry run (no `--write`) finds a `fail` row | 1 |
| `--style-force` with `--style-on-clash fail`; a `--style-*` option with no style; unknown scope name; `--style-scope` value other than `workbook,dashboards,sheets,titles` | 2 |
| unexpected exception | 3 |
| style file missing, unreadable, invalid, a `.tps` given as style, a v3 style file read by an old version, a title attribute outside the whitelist; template or answers unreadable | 4 |
| `fail` row on `--write`; output exists; palette name clash; update refuses to overwrite an input | 5 |
| integrity (6) | not produced here: styles write formats, never references. A dangling reference in the corpus test is a bug, not a code |
| `--write` succeeded but some rows were `unsupported` or `no-target` (a dashboard with no title zone, a sheet with no title run) | 7 |

The table in `docs/cli.md` gets the rows for `template update --style` and `style apply --scope titles`; `tests/test_exit_table_docs.py` and `tests/test_exit_codes.py` must stay green.

## 5. `template update` carrying the style

### 5.1 What happens today (READ, and VERIFIED where marked)
- `update_from_answers` (`py_tbparse/template_update.py`) applies the new revision with `apply_template(new, ..., answers=carried, tokens=...)`. It passes **no `style`**. The new revision is a `.twbx` with its own workbook XML, so formats **baked in** by `template make --with-style` come along as part of the template. A style applied **at apply time** (`template apply --style`) lived only in the old output and is lost on update.
- B8 records provenance in two places: the template manifest key `style` (`name, sha256, scopes, force, applied, skipped`) and the answers key `style` (the same entry plus `on_clash`; "a record, not an instruction"). The answers also keep a copy of the template manifest (`answers["template"]["manifest"]`), so the old revision's baked style entry is available to compare.
- VERIFIED: no `style` argument on `update_from_answers`, `template_update_report` or the CLI `template update` parser (grep on `7d40c70`).

### 5.2 New behaviour
Three cases, decided with evidence from the manifests and the answers, never by memory:
1. **The new revision has a baked style** (`manifest.style` present): the formats are in the new workbook already. The answers' `style` key is **replaced**: it is dropped from the answers, because the entry that matters is now `answers.template.manifest.style` (copied by the existing code). No format is re-applied.
2. **The old answers have an apply-time `style` entry and the new revision has no baked style**: update cannot re-apply it (no formatting is stored; the entry has a name and a sha256 only). The run prints `note: the old workbook had style "NAME" (sha256 PREFIX) applied at apply time; pass --style to apply it again` and keeps going. The report row says `needs-style`. Exit 0 (it is information, not a refusal).
3. **`--style STYLE` is given to `template update`**: applied last, after tokens, connection and parameters, with `--style-scope`, `--style-force`, `--style-on-clash`, `--style-palettes` as for `template apply`. Formats the new revision already has (baked) are explicit and are kept unless `--style-force`. If the given style's sha256 equals the old answers' entry, the run says "same style as before". If it differs, the new entry replaces the old one and the note names both (name, sha256 prefix): that is a **conflict** and it is not an error; the newer one wins and is recorded.

**Conflict when baked and apply-time styles differ** (new revision baked style A, user gives `--style B`): B is planned against the document that already holds A's formats, so the ordinary rule decides: A's formats are explicit and kept, B fills what A did not set, `--style-force` lets B replace A's values. The plan table shows every case; nothing is silent.

Report and dry run:
- `template_update_report` gains rows of `kind = "style"` in the changes table: `change` in `style-added`, `style-removed`, `style-changed` (manifest sha256 differs), with `impact` `auto-carry` (baked style, formats come with the template) or `needs-style` (case 2). No new column.
- Without `--write`, `template update` prints the changes (as today) and, when `--style` is given, the style plan table after it (as `template apply` does); exit 0, or 1 if a `fail` row exists.
- With `--write`, a `fail` row stops before anything is written: `StyleClashError`, exit 5. `--style-force` with `--style-on-clash fail` is exit 2.
- `report["style"]` has the keys `style_doc` fills plus `name` and `sha256`, as for `apply_template`.

### 5.3 API
```python
update_from_answers(template, workbook, ..., tokens=None,
                    style=None, style_scopes=("workbook", "dashboards"), style_force=False,
                    style_on_clash="skip", style_palettes=False) -> Optional[str]
```
It forwards the five values to `apply_template`. `template_update_report` takes no style argument (it only compares manifests). CLI: `template update TEMPLATE WORKBOOK [--style STYLE] [--style-scope LIST] [--style-force] [--style-on-clash {skip,fail}] [--style-palettes]`; a `--style-*` option without `--style` is exit 2.

## 6. Manifest, answers and style-file versions

- **Template manifest**: `MANIFEST_VERSION` stays 2. The additive `style` key is unchanged from B8. This spec adds one optional field to that entry: `"titles": true` when scope `titles` was used (older readers ignore it). Update never edits a template; it only reads the key.
- **Answers**: `ANSWERS_VERSION` stays 2. The `style` key stays additive and a record. `template update` rewrites it as in 5.2: dropped in case 1, kept as the old record plus the note in case 2 (the old record is **not** carried into the new file, because the new workbook does not carry that style), replaced by the new entry in case 3. `load_answers` still ignores keys it does not know; a v2 answers file from before B8 has no key and behaves as case "no entry".
- **Style file**: version 3 only when `title_runs` is non-empty (section 3.2). `style validate` and the Formatting card accept 1, 2 and 3.
- **Conflict summary**:

| Old answers `style` | New revision manifest `style` | `--style` given | Result |
| --- | --- | --- | --- |
| none | none | no | nothing to say |
| none | A | no | A's formats come with the template; answers record nothing |
| X (apply-time) | none | no | note `needs-style`; X is not re-applied |
| X | A | no | A wins (it is in the workbook); X dropped from the answers; note names both |
| any | any | B | B planned on top, keep rule, `--style-force` replaces; answers get B's entry |

## 7. How Q2 and the other changes affect existing users (shipped `style apply`)

Facts (VERIFIED where marked, else READ):
- **Q2: no default changes.** `style apply` and `style import` (formats) in 0.6.0 and 0.6.1 already keep every present format (section 0.1; VERIFIED on the fixtures). Nothing a user runs today gives a different result after this slice. So no migration is needed and the release note must **not** claim a behaviour change for Q2.
- **What a user may still notice**: a default restyle of a workbook that already has formats changes little ("13 of 27 kept" on the fixture). The release note says it plainly, and the path is `--force` (`--style-force` on template commands; "Replace formats the workbook already has" in the GUI). There is no hidden list of overwritable defaults.
- **New in this slice, additive**: scope `titles` (opt-in), style file version 3 (only when `title_runs` exist), the `template update --style` options, the picker, the `boilerplate_kept` count for workbook and sheets rows (the CLI line may now appear on runs where it did not).
- **Versions**: Q2 wording and tests: any release (no behaviour). The rest ships with B8 in the next release the owner chooses (B8 is on `main` after `v0.6.1`, unreleased; owner question 6 recommends 0.7.0 because of the new style file version and options). Nothing is released or bumped by the builder.
- **Release note must say** (draft, for the owner): "Style formats: a format a workbook already has is kept unless you ask to replace it, including Tableau's own defaults such as margin 4. This was already so since 0.6.0; it is now the documented rule. New: title fonts can be copied (`--scope titles`; the title text is never copied); templates can be made and applied with a style from the app; `template update` can apply a style. Nothing here has been opened in Tableau."
- **Escape hatch** for anyone who wants boilerplate overwritten: `--force` (library `force=True`, template `--style-force`, GUI "Replace"). No `--style-force` default for templates (the owner's B8 answer 3 stands).

## 8. GUI: the style picker in the Templates view

READ: the Templates view (`py_tbparse/webui/templates.js`, routes in `py_tbparse/webgui.py`) has a "Make a template" step (`/template/make`, takes only `name` and `description`; the file is named by the server in the session folder) and an apply step (`/template/plan`, `/template/apply`, `/template/save`). Payload keys are checked against `_TEMPLATE_KEYS` (unknown key: HTTP 400 naming the allowed keys). The Styles view holds a style loaded through `/style/upload` (`_sty_state()["style"]`), reads it with `_style_formatting_loaded()` and plans with `/style/format-plan` (100 rows per page, `PAGE = 100` in `styles.js`, the `aria-live` plan box `fmtPlanBox`).

### 8.1 What the user sees
- **Make step**: a collapsed group "Style for this template (optional)". Open it to choose: *None* (default), *The style file loaded in Styles* (shown by name, or "none loaded yet: add one in Styles, or here"), or *The formatting of the open workbook* (extracted on the server; shown as "this workbook"). Scope checkboxes: Workbook, Dashboards (both on), Sheets, Titles (off). "Replace formats the template already has" checkbox (off), as in the Formatting card.
- **Apply step**: the same group, "Style for this workbook (optional)", with the same options. Choosing a style shows a plan summary line (`Plan: N added, M kept, K replaced`) and a small paged table (100 rows per page, never all rows in the DOM), identical to the Formatting card's plan box and built from the same code (`styles.js` plan-table helper moved to a shared function, no new markup language).
- **After make or apply**: "Made X. N formats added, M kept. Schema-valid, not opened in Tableau" is allowed **only** once the builder's schema test exists and passes; until then the text is "Nothing here has been opened in Tableau." (same wording as the Formatting card status today).

### 8.2 Endpoints (all JSON; all local to the session; no path from the page)
- `/template/make` takes new optional keys `style` (`"none" | "loaded" | "workbook"`), `style_scopes`, `style_force`, `style_on_clash`. `/template/plan`, `/template/apply`, `/template/save` take the same four keys. Add them to `_TEMPLATE_KEYS`; validate types in `_payload_problem` (`style` one of the three words, `style_scopes` a list of names from `workbook, dashboards, sheets, titles`, booleans, `style_on_clash` `skip|fail`); unknown values: HTTP 400 with the existing message shape.
- New `POST /template/style-plan` with `{style, style_scopes, style_force, style_on_clash, target: "template"|"output", offset, limit}`. `target: "template"` plans against the open workbook (what make would style); `target: "output"` plans against the chosen template with the current mapping, tokens and parameters filled (what apply would style; same in-memory path as the CLI dry run). Answer: `{counts, total, offset, limit, rows, blocked, boilerplate_kept, will_apply, warnings}`, the same shape as `/style/format-plan`; `limit` is capped at 100.
- `/template/state` gains `style: {source, name, has_formatting, scopes, force, on_clash}` (no formatting values) so a reloaded page restores the group, and `made.style` / `output.style` carrying the provenance entry of what was written.
- `style = "loaded"` with nothing loaded: HTTP 400 "Add a .style.json with formatting first." (the Formatting card's message). `style = "workbook"` with no workbook open: HTTP 400 "Open a workbook first.". A `.tps` or a style with palettes only: "That file holds palettes only, no formatting."
- Errors map as in A9 (READ `docs/specs/exit-wp9-webgui-errors.md`: 400 usage and input errors, 409 refusals such as a clash under `fail`, 422 integrity, 500 anything else as "could not ..."): `StyleUsageError` and `StyleError` answer 400, `StyleClashError` 409. A `fail` row stops `make` and `apply` before the file is written (nothing in the session folder), and the plan box says so ("Stopped: some formats already have another value. Choose Keep them, or replace them, to go on.", the Formatting card's sentence).

### 8.3 States, keyboard and text
- **Empty state** (no style available): the group reads "No style chosen. The template is made from the workbook as it is." and *Make template* works as today. Nothing is disabled because a style is missing.
- **Loading**: plan box shows "Checking ..." with `aria-live="polite"`; the make/apply button is disabled until the plan answers (`will_apply` zero is allowed: "There is nothing to add or replace.").
- **Keyboard**: the group is a `<details>`/`<summary>` (Enter and Space toggle it); the style choice is a radio group (arrow keys); scope boxes and the replace box are checkboxes in tab order; the plan table has a caption and `scope` attributes on headers, the pager buttons are real buttons with `aria-label` ("Plan rows 101 to 200 of 640"); focus returns to the group's summary after a failed make, and to the status line after a success (as `makeTemplate` does today with `announce`). `prefers-reduced-motion` respected (no animation added).
- **Error text** (plain, no codes): "Could not read the style: ...", "The style could not be applied: N formats already have another value (kept formats are not changed unless you choose Replace).", "Nothing was written." Each error is also placed in the `role="alert"` message area already used by `tplMakeMsg`.
- **DOM limits**: no row counts in the DOM beyond one page of the plan table (100 rows), the same as the Formatting card; the counts are numbers in one text line. No list of palettes, fields or zones is rendered by the picker. A test asserts the row element count `<= 100` on a plan of several hundred rows.
- Theme and design tokens: reuse `lib-*` and `tpl-*` classes; no new colours. The screenshots (`docs/guide-*.png`) are not refreshed in this slice (owner rule: only at major releases).

### 8.4 Tests (GUI)
Server tests in `tests/test_webgui_templates.py` (as the existing ones there): keys accepted and refused, the three `style` words, `style-plan` paging cap, `fail` row stops make, `/template/state` round trip, no path accepted. Browser test (Playwright, headless, local only; one CSV and the fixtures; not run on the shared machine without the owner's go): tab order, radio arrow keys, `aria-live` text after a plan, the 100-row cap, focus after an error. The test list in section 11 marks which need Chromium.

## 9. API and CLI surface (summary)

Library
- `extract_style(..., scopes=(... "titles"))`, `plan_style(..., scopes=)`, `build_styled(..., scopes=)`, `apply_style(..., scopes=)`: new scope name `titles`; `FORMAT_SCOPES` gains it (default scopes unchanged).
- `apply_template`, `make_template`, `apply_template_folder`: `style_scopes` accepts `titles`; nothing else new.
- `update_from_answers`: five `style*` arguments (5.3).
- `StyleError` for a bad scope or a bad `title_runs` key; exit codes as section 4.

CLI
- `style apply|extract ... --scope workbook,dashboards,sheets,titles`; `style extract` writes `title_runs` only with `--scope titles` and version 3 only when found.
- `template make|apply|apply-folder ... --style-scope ...,titles`.
- `template update TEMPLATE WORKBOOK ... [--style STYLE] [--style-scope LIST] [--style-force] [--style-on-clash {skip,fail}] [--style-palettes]`.
- `docs/api.md`, `docs/cli.md` get the new options and the exit-code rows (section 12).

## 10. Schema-validity checks and the corpus test plan

Corpus: `tests/corpus`, read locally only; never committed, never printed (no file names or contents in logs, docs or the PR). Run with `nice -n 10`, in the background, with a timeout, as the existing corpus tests do (`tests/test_corpus.py`, pattern `test_style_formats_on_every_workbook` and `test_template_with_style_on_every_workbook`, READ). Needs about 1.5 GB free; check `free -m` first.

Per workbook, with the fixed style `tests/fixtures/style/format.style.json` plus a fixed titles style (a v3 style hand-made in the test), and with a self-extracted style:
1. `plan_style` and `build_styled` for each new scope and for `titles` alone, default and `force=True`: nothing raises; `force=False` output equals the input for every key the plan marks `skip`.
2. **Schema**: `schema_check.new_schema_errors` of the styled workbook against the original: no new error. Only then may a docs/test/GUI text say "schema-valid" for that scope. Known-issue dict `KNOWN_TITLE_ISSUES` with a documented reason per workbook; the test fails on any other.
3. **Text untouched**: the concatenated text of every `run` (sheet and dashboard titles) is equal before and after (compare hashes in the test; never print text).
4. **No dangling reference** (`validate_workbook`), no new `_.fcp.*` edit, device layouts and field-bound formats byte-equal.
5. **Templates**: `make_template(style=titles style)` then the existing round-trip helper; and `update_from_answers` with `style=`: a template revision pair made from the same workbook (use the `make_template_revision` helper pattern of `scripts/make_template_revision.py`), one output, update to revision 2 with and without `--style`; the output has no new schema error and the `style` answers key follows the table in section 6.
6. **Idempotence**: apply twice: second plan has only `same`/`skip`.
7. A report line per run of totals only (counts of workbooks, rows by action); never names. Peak memory and load are reported with the result.

## 11. Test list

Unit (fixtures only; no corpus)
- Section 2.4 tests 1 to 6.
- Titles: `test_extract_titles_reads_formatting_never_text` (a run containing `<[ds].[field]>` text: the style holds attributes only; the text is absent from the JSON, the report and the plan); `test_title_runs_validator` (unknown key, field-looking value, control character, `_.fcp.`); `test_titles_scope_opt_in` (default scopes leave runs byte-equal: the old `test_sheet_title_runs_untouched` and `test_extract_never_reads_panes_or_title_runs` stay and still pass); `test_titles_add_skip_force` (a bare run, a run with `fontname`, boilerplate `fontname`); `test_titles_text_unchanged`; `test_titles_no_target_never_creates_title`; `test_titles_multi_run_rows`; `test_style_v3_only_when_title_runs`; `test_old_reader_message` (a v3 file is refused with the version message).
- Update: `test_update_case1_baked_style_replaces_answers_entry`, `case2_needs_style_note`, `case3_style_given_applied_last`, `conflict_baked_a_given_b_keep_and_force`, `force_with_fail_is_usage_error`, `no_style_leaves_output_identical_to_today` (byte-equal with the pre-slice output on the template fixtures), `report_style_row_kinds`, `answers_version_stays_2`.
- CLI: dry run prints the plan and exits 0 or 1; `--write` with `fail` exits 5 and writes nothing; `--style-*` without `--style` exits 2; unsupported rows exit 7; every code of section 4 appears in a test (`tests/test_exit_codes.py` pattern).
- Docs tests: `tests/test_api_doc.py` (new public names have a `docs/api.md` bullet and a docstring), `tests/test_exit_table_docs.py` (the `docs/cli.md` table).
- GUI server tests and the Playwright test of section 8.4.
- Corpus test of section 10 (needs the corpus; local).

## 12. New Tableau check rows (for `docs/tableau-check.md`, numbered after row 46; the owner runs them; no result is claimed and none is recorded by this spec)

The builder adds them to the "Highest value first" table and to `scripts/make_tableau_check_pack.py`/`commands.txt` where a file can be made from committed inputs, and writes each as the owner's check ("Pass" and "Fail" as the page defines them). The Result column stays empty.

| Row | File and command | What to look for |
| --- | --- | --- |
| 47 | `47-boilerplate-keep.twb` and `47-boilerplate-force.twb`: a workbook whose dashboard zones carry Tableau's own `margin 4` and `border-style none` (a committed fixture the builder names; the demo has none), restyled with `format.style.json` `--scope dashboards`, default and `--force` | Default: zone margins and borders look exactly like the original (the style did not change them) and the file opens with no dialog. Force: the margins and borders change to the style's values. Fail: any dialog; the default changes margins; force changes nothing; formats gone after save and reopen. |
| 48 | `48-sheets-keep.twb` and `48-sheets-force.twb`: `format-bare.twb` with one sheet given an explicit header font weight first, then `--scope sheets` default and `--force` | Default: that sheet's header weight is as before, the other sheet's header is bold. Force: both bold. Also note whether a sheet rule or the workbook font wins when both are set. |
| 49 | `49-title-runs.twb`: a copy of `format-target.twb` (titles with plain runs) with `style apply titles.style.json --scope titles --write`, where `titles.style.json` is made by `style extract format-source.twb --scope titles` (builder adds the title attributes to a committed fixture) | Opens with no dialog. Sheet and dashboard titles show the style's font, size and colour; **the title text is the target's own, unchanged**; a title whose run already had a font keeps it. Fail: a dialog, changed title text, a title lost or created, or formats gone after save and reopen. |
| 50 | `50-gui-template-with-style.twbx`: a template made in the app (Templates, Make, style "loaded", scopes workbook and dashboards) from `format-bare.twb` with `format.style.json`, then applied to the same `D.csv` as row 46 | Same as row 46: formats present, no dialog, not dropped on save. Also compare the file with row 46 by eye: same fonts and zone backgrounds. |
| 51 | `51-template-update-style.twbx`: `template update rev2.twbx 46-template-with-style.twbx --old 46.template.twbx --write` (revision 2 made with `--with-style`), and `51b`: the same with a revision 2 made without a style and `--style format.style.json` | `51`: same formats as row 46 (they came with the template). `51b`: same formats (applied last). Fail: a dialog, formats missing, or a difference from row 46 that is not in the revision. |

Assumption list in `docs/styles.md`: add 12 (a run's own attributes win or lose against workbook fonts in Tableau; unknown), 13 (a style written by `template update` behaves like one from `template apply`; unchecked).

## 13. Risks

1. **Premise mismatch** (section 0.1): if the owner wanted boilerplate overwritten by default, this spec does the opposite. Mitigated by section 0.1 and question 1 being the first thing the owner reads; no code in this slice changes defaults.
2. **Text leaks through titles**: a run's text may name a field. Mitigation: attributes only, validator rejects field-looking values, tests 3 and `test_extract_titles_reads_formatting_never_text`, corpus text-hash test. A style file made by hand with odd values is validated, not trusted.
3. **Tableau and title runs**: run attributes against workbook fonts is unknown; opt-in scope plus rows 49 limit the blast radius. Never claim "works in Tableau".
4. **Style file v3 breaks older readers** (they refuse it). Intended and loud; only produced when `title_runs` exist.
5. **Update conflict surprises**: a user expects the old apply-time style to survive an update. Mitigation: the `needs-style` note, the report row, and docs saying why (no formatting is stored).
6. **Plan size in the GUI**: a style with several hundred rows. Mitigation: 100-row pages, one page in the DOM, a test; the existing 50k-row crash rule is respected.
7. **Corpus test cost**: 200 workbooks times several scopes on a 2-CPU shared machine. Mitigation: background, `nice`, timeout, a workbook cap parameter, memory check.
8. **Import cycle** `templates.py` / `styleformat.py` (already handled by function-level imports in B8); the update module follows the same pattern.
9. **Two terminals, one GitHub login**: the builder PR must be checked against `git fetch` state before each step (CLAUDE.md section 6).

## 14. Order of work for the builder (small steps; one PR, one commit per step; no version bump in the branch unless the owner asks for a merge)

1. Q2 pinning: tests 2.4 (1, 2, 3, 5), `boilerplate_kept` for all scopes (test 4), docs wording (`styles.md`, plan Q2 line), comment in `styleformat.py`. No default change; if a test fails, stop and report (it would mean section 0.1 was wrong).
2. `titles` extract and validator (style v3, `title_runs`), tests for extract and validator, XSD whitelist test.
3. `titles` plan and write for sheets and dashboards, then the CLI `--scope titles`, text-unchanged tests, exit rows.
4. `template make|apply|apply-folder --style-scope titles` (pass-through) and manifest `titles` flag.
5. `update_from_answers(style=...)`, report rows, CLI options, answers key rules, tests.
6. GUI server side: payload keys, `/template/style-plan`, state; server tests.
7. GUI page: the picker group, plan box (shared helper), keyboard and text; Playwright test (local).
8. Corpus tests (section 10), run locally with resource limits; report peak memory and load.
9. Docs (section 15) and the five check rows (section 12) last.

## 15. Docs to update (same PR as the code)

- `docs/styles.md`: Q2 decision; `titles` scope; style file version 3; assumptions 12 and 13; remove "parked" text.
- `docs/templates.md`: "Carry a style" section: remove "`template update` does not carry the style forward, and the Templates view of the GUI has no style control yet"; add update behaviour (section 5), the picker, the conflict table; keep the not-opened-in-Tableau line.
- `docs/cli.md`: options and exit-code rows. `docs/api.md`: `update_from_answers` and the scope. `docs/gui.md`: the picker (keyboard, states). Docstrings of every changed function.
- `docs/tableau-check.md`: rows 47 to 51; **status line stays "not run"**.
- `docs/wp7-style-plan-slice2.md`: Q2 and Q4 lines point here.
- `docs/ROADMAP.md`: not edited by this docs PR or by the builder; the coordinator adds a card.
- Release note draft: section 7.

## 16. Questions the owner must answer (each with a recommended default; none is settled by decisions (a) to (e))

1. **Does a format bound to a field (`field="..."`) or in another scope count as "present" for the same attribute?** Today it is a different key. Recommended default: no (keep the shipped key), plus a `field_bound_present` count in the report so it is visible.
2. **Which title run attributes are copied?** Recommended default: `fontname`, `fontsize`, `fontcolor`, `bold`, `italic`, `underline`; not `fontalignment` (it is layout, not font).
3. **Style file version for `title_runs`:** version 3 only when needed (older versions refuse it), or an additive section in version 2? Recommended default: version 3 only when `title_runs` is non-empty.
4. **Should `template update` re-apply the old apply-time style without `--style`?** It cannot unless formatting values are stored in the answers file (they are not today, to keep that file small and value-free). Recommended default: no; note and `--style` as in section 5.
5. **Where does the picker's style come from?** Recommended default: the style loaded in the Styles view, or the open workbook's own formatting; no separate upload in the Templates view in this slice.
6. **Release and version:** one release for B8 and this work, 0.7.0 (new style file version and options), or 0.6.2? Recommended default: 0.7.0, decided and released by the owner only; no bump in any branch until a merge is asked for.
