# WP7 slice 4: style follow-ups (Q2 pinned, title runs, a style picker in the Templates view, `template update` carrying the style)

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse). Spec only: no code is written by this page. Written 2026-12-12 (updated the same day with the owner's answers, section 0) against `main` at `7d40c70` (B8, #301, merged and **unreleased**; the last tag is `v0.6.1`). Plan: [../wp7-style-plan-slice2.md](../wp7-style-plan-slice2.md) (Q2 and Q4). Style pages: [../styles.md](../styles.md), [../style-model.md](../style-model.md). Template pages: [../templates.md](../templates.md), [wp7-3-template-with-style.md](wp7-3-template-with-style.md). Check list: [../tableau-check.md](../tableau-check.md).

Marks: **READ** = from code or docs I read on that commit; **VERIFIED** = I ran it. Nothing below says a result works in Tableau: no output of this slice has been opened in Tableau Desktop. "Schema-valid" is used only where a named test shows it (and only once the builder has written that test).

## 0. Owner decisions (2026-12-12, recorded as given; not re-asked)

- (a) **WP7 Q2 = YES.** Any format already present in a workbook, including Tableau's own boilerplate such as `margin 4`, counts as explicit, so a default restyle skips it. This changes the style writers (workbook rules, dashboards, sheets, formats) and needs new Tableau check rows.
- (b) **WP7 Q4 = YES.** Copy title run formatting (fonts inside `<run>`) without copying the text.
- (c) The next work is a GUI picker for a template's style plus `template update` carrying the style.
- (d) ONE spec for all three, then one builder PR later.
- (e) B8 (#301, merged as `7d40c70`) is unreleased; this work ships only on the owner's word.

Owner answers to the open points of the first draft (2026-12-12, verbatim choices, recorded here; not re-asked):
1. Q2 meaning: **"Yes, keep as shipped"**: no behaviour change; tests and wording only.
2. Field-bound or other-scope formats do **not** count as present; the shipped key stays, and a `field_bound_present` count is added to the report.
3. The `titles` scope copies `fontname`, `fontsize`, `fontcolor`, `bold`, `italic`, `underline`; not `fontalignment`.
4. Style file version 3 only when `title_runs` is non-empty; an older py-tbparse refuses it with the existing "newer" message.
5. `template update` **should re-apply an apply-time style without `--style`: store the style values** (the owner's choice over the draft's default of "no").
6. The picker's style source is the style loaded in the Styles view or the open workbook's own formatting; no separate upload in the Templates view.
7. Release and version: hold. Nothing releases, and no version is chosen, without the owner's word.

### 0.1 A premise that does not match the code (read this first)

Decision (a) says Q2 "changes the style writers". I checked, and the shipped writers **already implement Q2 = YES**:
- READ: `_clash_row`, `_flagged_row` and the workbook branch of `_plan_formats` in `py_tbparse/styleformat.py` treat any present name-free format for the key as explicit; `_BOILERPLATE` ("margin 4", "border-style none", "border-width 0", "padding 0") is "information only, they still count as explicit"; `docs/styles.md` says the same for all three scopes.
- VERIFIED (ran `plan_style` with `tests/fixtures/style/format.style.json`, scopes workbook, dashboards, sheets, on `.venv/bin/python`): `format-bare.twb` plans `add: 27`; `format-target.twb` plans `skip: 13, add: 7, same: 7`. The kept rows include zone formats with a present value (for example `margin 2` against a wanted `8`).
- READ: `git show v0.6.0:py_tbparse/style.py` already holds the text "already sets this format; kept" (6 hits), so the rule shipped with the first release that had formatting writers. The docs still call Q2 "parked" (`docs/styles.md`, the dashboards bullet: "Whether such Tableau defaults should count as explicit is plan Q2; the owner parked it ... and the plan default stands"; also the sheets bullet), and the CLI/GUI line says "values Tableau writes by default (margin 4, no border); --force replaces them".

So (a) **changes no default for any existing user**. What it does change is: the rule becomes a decision instead of a parked default (docs and code comments say so), it gets pinned by a test per writer (section 2), the key definition gets one explicit edge (answer 2: field-bound and other-scope formats are not "present"; counted in `field_bound_present`), and it gets Tableau check rows (section 12). The owner confirmed this reading (answer 1 above): keep as shipped, tests and wording only.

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

### 2.3 Edge case, answered (owner answer 2)

A format that carries `field="..."`, or one in another scope attribute, is a **different key** (READ, `docs/styles.md`): the name-free format is added beside it and the bound one is left alone. That stays. The report gains `field_bound_present`: per scope, the number of planned keys for which a field-bound format of the same element and attribute exists in the target (information only; it changes no action). The CLI prints it as one line when above zero ("N keys also have a format bound to a field; those are not touched"). No other behaviour changes.

### 2.4 Tests that pin Q2 (new file `tests/test_style_explicit.py`; fixtures hand-made from `tests/fixtures/style/`)
1. `test_boilerplate_is_explicit_per_writer`: for each of workbook (a `style-rule` with `margin 4`), dashboards (zone `margin 4`, `border-style none`, dashboard rule `padding 0`) and sheets (`table/style` rule with a boilerplate value), a default plan has no `add`/`force` for that key and a `skip` row whose `current` is the boilerplate value; the written output is byte-equal to the input for those keys; with `force=True` the value is replaced in place and position and other attributes are kept.
2. `test_same_value_is_same_not_skip` (including colour case).
3. `test_flagged_block_is_explicit` for each scope (existing tests cover it; this one asserts the Q2 wording in the reason text).
4. `test_boilerplate_kept_counts_all_scopes`: counts workbook, dashboards and sheets rows; the CLI line appears when `> 0`.
5. `test_default_scopes_unchanged`: `("workbook", "dashboards")` still the default of `plan_style`, `build_styled`, `style apply` and `apply_template(style=)`.
6. `test_field_bound_present_counted`: a target with a `field=` format for a wanted key: the plan still says `add`, the bound format is byte-equal after the write, `report["field_bound_present"]` counts it, and a target without one counts zero.

## 3. Q4 in detail: title run formatting, not the text

### 3.1 What exists (READ)
- Sheet titles: `worksheet/layout-options/title/formatted-text/run` (XSD attributes include `fontname`, `fontsize`, `fontcolor`, `bold`, `italic`, `underline`, `fontalignment`; the copied set is the first six only, owner answer 3, and the builder checks that all six exist in the XSD in the test, as the whitelists are checked; `fontalignment` is never read or written). Dashboard titles: a title zone (`type-v2='title'`) with `formatted-text/run`. `fixtures/style/format-source.twb` has plain `<run>` titles, so a title may have no formatting attributes at all.
- Today `extract_style` never reads them (`test_extract_never_reads_panes_or_title_runs`) and the apply code never touches them (`test_sheet_title_runs_untouched`). Both tests are changed by this slice: they stay for the **default scopes** and a new pair is added for `titles`.

### 3.2 The rule: formatting yes, text never
- **Extract.** With scope `titles`, read, per kind (`sheet`, `dashboard`), the most frequent value of each whitelisted run attribute over all runs of that kind (a tie goes to the first in document order, as for zones; a tie or a spread is listed in `report["mixed"]` as today). Only attribute **names and values** are read. The run's text, and any text node, is never read, stored, hashed or printed. A run with no attribute contributes nothing.
- **Style file.** A new section `title_runs`: `{"sheet": {"fontname": "...", "fontsize": "...", "fontcolor": "#...", "bold": "true"}, "dashboard": {...}}`. It is a name-free, value-only section; the validator applies the existing checks (control characters, `_.fcp.` strings, duplicates, font warning) and rejects any key outside the whitelist and any value that looks like a field reference (`<[`, `[ds]`, `{{`). It is the only place a title can enter a style file, so a style file can never carry text.
- **Style file version.** `STYLE_VERSION` becomes 3 and a v3 file is written only when `title_runs` is non-empty (the Q6 rule of the plan: version only when needed). An older py-tbparse refuses it with its existing message ("style file version 3 is newer than this py-tbparse reads"), which is the right behaviour. Files without `title_runs` stay version 1 or 2, byte-for-byte as today. Owner answer 4.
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

## 5. `template update` carrying the style (the style values are stored)

### 5.1 What happens today (READ, and VERIFIED where marked)
- `update_from_answers` (`py_tbparse/template_update.py`) applies the new revision with `apply_template(new, ..., answers=carried, tokens=...)`. It passes **no `style`**. The new revision is a `.twbx` with its own workbook XML, so formats **baked in** by `template make --with-style` come along as part of the template. A style applied **at apply time** (`template apply --style`) lived only in the old output and is lost on update.
- B8 records provenance in two places: the template manifest key `style` and the answers key `style`, both **without values**: `name, sha256, scopes, force, applied, skipped` (answers add `on_clash`). The answers also keep a copy of the template manifest (`answers["template"]["manifest"]`).
- VERIFIED: no `style` argument on `update_from_answers`, `template_update_report` or the CLI `template update` parser (grep on `7d40c70`).
- B8 is merged but unreleased (last tag `v0.6.1`, VERIFIED with `git tag`), so no released py-tbparse has written a B8 `style` key. Templates and answers made by a development build exist only on the owner's machine; they are handled in 5.6.

### 5.2 What is stored (owner answer 5)
When a style is carried (`make_template(style=)`, `apply_template(style=)`), the entry keeps, in addition to the B8 fields, `values`: the **resolved style as written to disk by `style extract`** (the dict `_resolve_style` returns, canonical JSON): `fonts`, `workbook_rules`, `dashboard`, `sheet_defaults` and, when scope `titles` was used, `title_runs`; palettes only when `style_palettes` was set. Stored in:
- the **answers** `style` entry (output workbooks), always, because that is what `template update` reads to re-apply an apply-time style;
- the **manifest** `style` entry (templates made with `--with-style`), so the template carries its own style definition: `template show` can print it, and a later `template make --revision-of` run or an update can compare it with the baked one. Baked formats are still in the workbook XML; the stored values are the definition, not a second copy that is applied.

`sha256` stays the hash of the canonical JSON of `values`; a reader can check the two agree (a mismatch is a finding in `check_template`, new rule T011, and an error for update: exit 4, "the stored style does not match its hash").

**Privacy.** The stored values are formatting values only: font names, sizes, colours, margins, border and background values, title run **attributes**. They are exactly what a `*.style.json` already holds and pass the same validator (no control characters, no `_.fcp.`, no field-looking strings such as `<[`, `[ds]`, `{{`; the validator already guards the run text rule of section 3.2). **Never text**: no title text, no field or sheet names beyond the dashboard role names the style uses, no paths, no credentials (`_reject_credentials` still runs on answers and manifest). Palettes carry colour values and names only.

**Size cost.** A style file with all four sections is typically a few KB to a few tens of KB (`tests/fixtures/style/format.style.json` is the reference; the builder measures and states it in the docs, not guessed here). It is stored once per template and once per output, so a folder run of N workbooks adds N copies of the same few KB. The limit already applied to style files (`MAX_FILE_MB` in the GUI, the loader size checks) applies; a style above it is refused as today.

### 5.3 Versions
- **Manifest**: stays version 2 with the additive `style` key **unless a style with values is stored**; then `MANIFEST_VERSION` is written as 3 for that file only. A template made without a style is version 2, byte-compatible with today.
- **Answers**: same rule, `ANSWERS_VERSION` 3 only when a style with values is stored, else 2.
- **Older py-tbparse** (0.6.1 and earlier, and any build before this slice): `load_template` raises `TemplateError("<path> was made by a newer py-tbparse (manifest v3)")` and `load_answers` raises `TemplateError("answers were made by a newer py-tbparse (answers v3)")` (READ, `templates.py` lines 563 and 1441); both are exit 4. This is the existing message and is intended: the file is not silently half-read. **Cost the owner accepts by choosing this:** a template made with `--with-style`, and every output made with `--style`, cannot be opened by an older py-tbparse at all, not just its style. Templates and outputs made without a style are unaffected.
- Readers of this slice accept 1, 2 and 3 for both.

### 5.4 New behaviour of `template update`
Decided with evidence from the manifests and answers, never from memory. "Stored style" means a `values` entry in the answers `style` key.
1. **`--style STYLE` is given**: it overrides any stored apply-time style. It is applied last, after tokens, connection and parameters, with `--style-scope`, `--style-force`, `--style-on-clash`, `--style-palettes` as for `template apply`. The old stored style is **not** also applied. The answers entry is replaced by the new one (with values). If its sha256 equals the old entry's, the run says "same style as before".
2. **No `--style`, the old answers have a stored style, the new revision has no baked style**: the stored style is **re-applied** with the scopes, force and on_clash recorded in the entry (the user can change them only by passing `--style`). The note reads `note: re-applied the style "NAME" (sha256 PREFIX) stored with the old workbook`. The entry in the new answers is rewritten (same values; `applied`/`skipped` recounted).
3. **No `--style`, the old answers have a stored style, and the new revision has a baked style (manifest `style`)**: both exist. The baked formats are already in the workbook, so the stored apply-time style is planned **on top**: baked formats are present, hence explicit, and are kept; the stored style fills only what the baked one did not set (`force` as recorded in the entry still replaces). The note names both. This is the same rule as in 5.5; nothing is silent.
4. **No `--style`, the old answers have a stored style whose recorded `force` is true**: re-applied with `force` true (that is what the user chose the first time); the plan is printed on `--write` as stderr counts. A dry run shows the plan table.
5. **Old answers without a stored style, new revision with a baked style**: baked formats come with the template; answers record nothing.
6. **Old answers have a B8 entry without values** (migration, 5.6): the style cannot be re-applied; note and `needs-style`.
7. **Nothing on either side**: no change.
A style entry in the old **manifest copy** (baked in the old revision) is not re-applied when the new revision lacks one: the template author's revision is authoritative. The note says `the old revision had a baked style "NAME"; the new one has none`.

Plan and exit codes: without `--write`, `template update` prints the changes and the style plan table (the stored or the given style, planned against the new workbook in memory, the same code path as the write); exit 0, or 1 if a `fail` row exists. With `--write`, a `fail` row stops before writing: `StyleClashError`, exit 5; `--style-force` with `--style-on-clash fail`: exit 2; a stored style that no longer validates, or whose hash does not match: exit 4; unsupported or no-target rows after a successful write: exit 7. `report["style"]` has the `style_doc` keys plus `name`, `sha256`, `source` (`given`, `stored`, `baked`).

### 5.5 Conflict table for `template update`

| Old answers `style` | New revision manifest `style` | `--style` | Result |
| --- | --- | --- | --- |
| none | none | no | nothing to do |
| none | A (baked) | no | A's formats come with the template; nothing recorded in answers |
| X (values) | none | no | X re-applied (case 2); note |
| X (values) | A | no | A is in the workbook; X planned on top, A's formats kept, X fills gaps; both named in the note |
| X (no values, B8) | none or A | no | X cannot be re-applied; `needs-style` note; A (if any) comes with the template |
| any | any | B | B only, on top of A if baked (A kept, `--style-force` replaces); X not applied; answers get B |
| X | none | B equal to X (same sha256) | applied once, "same style as before" |

Report rows of `kind = "style"` in the changes table: `style-added`, `style-removed`, `style-changed` (hashes differ), `style-reapplied`, with `impact` `auto-carry`, `re-applied` or `needs-style`. No new column.

### 5.6 Migration of templates and answers made by a B8 development build
A B8 manifest or answers `style` entry is version 2 and has no `values`. What this slice does:
- Reading: accepted as is (additive key, no failure). `template show` prints "style NAME (sha256 PREFIX), values not stored".
- `template update`: the entry is a record only, so the stored style cannot be re-applied (5.4 case 6): the note asks for `--style`. Nothing is guessed, and the old file is never edited.
- Nothing rewrites such a file in place. To get a stored style the user remakes the template with `--with-style` (a new revision, `revision_of` keeps the id) or applies again with `--style`; the new files are version 3.
- Because B8 is unreleased, no migration code is written beyond "entry without `values` is readable" and its test.

### 5.7 API
```python
update_from_answers(template, workbook, ..., tokens=None,
                    style=None, style_scopes=None, style_force=None,
                    style_on_clash=None, style_palettes=None) -> Optional[str]
```
`None` for the four options means "as recorded in the stored entry, else the defaults". `style=None` means "the stored style, if any". `template_update_report` gains the `style` rows (it reads manifests and answers; it plans nothing). CLI: `template update TEMPLATE WORKBOOK [--style STYLE] [--style-scope LIST] [--style-force] [--style-on-clash {skip,fail}] [--style-palettes]`; a `--style-*` option without `--style` is exit 2. A new switch `--no-style` skips the stored-style re-application for one run (the user decided to drop it); with `--style` it is exit 2.

## 6. Manifest, answers and style-file versions

- **Style file**: version 3 only when `title_runs` is non-empty (owner answer 4). `style validate` and the Formatting card accept 1, 2 and 3. An older py-tbparse refuses a v3 style file with its existing "newer than this py-tbparse reads" message.
- **Template manifest**: 2 with the additive `style` key (no values) is what B8 wrote; **3 when `values` are stored** (5.3). `style.titles: true` is an additive field when scope `titles` was used.
- **Answers**: 2 without a stored style, 3 with one (5.3). `load_answers` ignores unknown keys but refuses a version above what it knows.
- **Both**: a file is never rewritten in place by any command of this slice.
- The conflict rules are in 5.5.

## 7. How Q2 and the other changes affect existing users (shipped `style apply`)

Facts (VERIFIED where marked, else READ):
- **Q2: no default changes.** `style apply` and `style import` (formats) in 0.6.0 and 0.6.1 already keep every present format (section 0.1; VERIFIED on the fixtures). Nothing a user runs today gives a different result after this slice. So no migration is needed and the release note must **not** claim a behaviour change for Q2.
- **What a user may still notice**: a default restyle of a workbook that already has formats changes little ("13 of 27 kept" on the fixture). The release note says it plainly, and the path is `--force` (`--style-force` on template commands; "Replace formats the workbook already has" in the GUI). There is no hidden list of overwritable defaults.
- **New in this slice, additive**: scope `titles` (opt-in), style file version 3 (only when `title_runs` exist), the `template update --style` options and the stored style values (format version 3 files only when a style is stored), the picker, the `boilerplate_kept` count for workbook and sheets rows (the CLI line may now appear on runs where it did not).
- **Versions**: Q2 wording and tests: any release (no behaviour). The rest ships with B8 in whichever release the owner chooses; B8 is on `main` after `v0.6.1`, unreleased. **Hold: nothing releases and no version is chosen without the owner's word** (owner answer 7); the builder bumps nothing. The stored style values make templates and outputs made with a style version 3 files that an older py-tbparse refuses (5.3); the release note must say so.
- **Release note must say** (draft, for the owner; the last sentence is new): "Style formats: a format a workbook already has is kept unless you ask to replace it, including Tableau's own defaults such as margin 4. This was already so since 0.6.0; it is now the documented rule. New: title fonts can be copied (`--scope titles`; the title text is never copied); templates can be made and applied with a style from the app; `template update` re-applies the style stored with a workbook. Templates and workbooks made with a style are format version 3 and cannot be opened by older py-tbparse versions; ones made without a style are unchanged. Nothing here has been opened in Tableau."
- **Escape hatch** for anyone who wants boilerplate overwritten: `--force` (library `force=True`, template `--style-force`, GUI "Replace"). No `--style-force` default for templates (the owner's B8 answer 3 stands).

## 8. GUI: the style picker in the Templates view

READ: the Templates view (`py_tbparse/webui/templates.js`, routes in `py_tbparse/webgui.py`) has a "Make a template" step (`/template/make`, takes only `name` and `description`; the file is named by the server in the session folder) and an apply step (`/template/plan`, `/template/apply`, `/template/save`). Payload keys are checked against `_TEMPLATE_KEYS` (unknown key: HTTP 400 naming the allowed keys). The Styles view holds a style loaded through `/style/upload` (`_sty_state()["style"]`), reads it with `_style_formatting_loaded()` and plans with `/style/format-plan` (100 rows per page, `PAGE = 100` in `styles.js`, the `aria-live` plan box `fmtPlanBox`).

### 8.1 What the user sees
- **Make step**: a collapsed group "Style for this template (optional)". Open it to choose: *None* (default), *The style file loaded in Styles* (shown by name, or "none loaded yet: add one in the Styles view"), or *The formatting of the open workbook* (extracted on the server; shown as "this workbook"). There is no upload in the Templates view (owner answer 6). Scope checkboxes: Workbook, Dashboards (both on), Sheets, Titles (off). "Replace formats the template already has" checkbox (off), as in the Formatting card.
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
5. **Templates**: `make_template(style=titles style)` then the existing round-trip helper; and `update_from_answers` with `style=`: a template revision pair made from the same workbook (use the `make_template_revision` helper pattern of `scripts/make_template_revision.py`), one output, update to revision 2 with and without `--style`; the output has no new schema error and the stored style and the answers key follow the table in 5.5; a template with a stored style round-trips through `load_template` at version 3.
6. **Idempotence**: apply twice: second plan has only `same`/`skip`.
7. A report line per run of totals only (counts of workbooks, rows by action); never names. Peak memory and load are reported with the result.

## 11. Test list

Unit (fixtures only; no corpus)
- Section 2.4 tests 1 to 6.
- Titles: `test_extract_titles_reads_formatting_never_text` (a run containing `<[ds].[field]>` text: the style holds attributes only; the text is absent from the JSON, the report and the plan); `test_title_runs_validator` (unknown key, field-looking value, control character, `_.fcp.`); `test_titles_scope_opt_in` (default scopes leave runs byte-equal: the old `test_sheet_title_runs_untouched` and `test_extract_never_reads_panes_or_title_runs` stay and still pass); `test_titles_add_skip_force` (a bare run, a run with `fontname`, boilerplate `fontname`); `test_titles_text_unchanged`; `test_titles_no_target_never_creates_title`; `test_titles_multi_run_rows`; `test_style_v3_only_when_title_runs`; `test_old_reader_message` (a v3 file is refused with the version message).
- Update and stored style: `test_stored_values_in_answers_and_manifest` (values equal the resolved style, sha256 equals the hash of the values, no text and no path in the stored entry, `_reject_credentials` passes); `test_stored_style_v3_and_old_reader_refuses` (a file with values has version 3; a reader pinned to version 2 semantics, simulated by asserting `load_template`/`load_answers` raise the "newer py-tbparse" message when `MANIFEST_VERSION`/`ANSWERS_VERSION` are monkeypatched to 2); `test_no_style_keeps_versions_2` (a template or output made without a style is version 2 and byte-equal to the pre-slice output); `test_update_reapplies_stored_style_without_flag`; `test_update_style_flag_overrides_stored`; `test_update_baked_and_stored_conflict_keep_and_force`; `test_update_no_style_switch`; `test_update_stored_hash_mismatch_exit_4` and check rule T011; `test_update_b8_entry_without_values` (readable, `needs-style`, not re-applied, nothing rewritten); `test_update_recorded_force_respected`; `test_force_with_fail_is_usage_error`; `test_report_style_row_kinds`; `test_stored_style_size_is_reported` (the builder measures, the test only asserts a cap from the style file limit).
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
| 52 | `52-update-stored-style.twbx`: make `52.template.twbx` from `format-bare.twb` **without** a style, apply it with `--style format.style.json --write` (output `52-old.twbx`, its answers hold the stored style values), make revision 2 without a style (`scripts/make_template_revision.py`), then `template update rev2.twbx 52-old.twbx --old 52.template.twbx --write` **without** `--style`. A second file, `52b-update-no-style.twbx`, is the same update with `--no-style` | `52`: the same formats as row 46 are present (the stored style was re-applied; stderr said so). Opens with no dialog; not dropped on save, close and reopen. `52b`: no style formats (the workbook looks like the unstyled apply). Fail: a dialog; `52` without the formats; `52b` with them. |

Assumption list in `docs/styles.md`: add 12 (a run's own attributes win or lose against workbook fonts in Tableau; unknown), 13 (a style written by `template update` behaves like one from `template apply`; unchecked).

## 13. Risks

1. **Premise mismatch** (section 0.1): settled by the owner (answer 1: keep as shipped). Residual risk: someone reads the release note as announcing a change; the note says the rule has held since 0.6.0.
2. **Text leaks through titles**: a run's text may name a field. Mitigation: attributes only, validator rejects field-looking values, tests 3 and `test_extract_titles_reads_formatting_never_text`, corpus text-hash test. A style file made by hand with odd values is validated, not trusted.
3. **Tableau and title runs**: run attributes against workbook fonts is unknown; opt-in scope plus rows 49 limit the blast radius. Never claim "works in Tableau".
4. **Style file v3 breaks older readers** (they refuse it). Intended and loud; only produced when `title_runs` exist.
5. **Update conflict surprises**: a user expects the old apply-time style to survive an update. Mitigation: the `needs-style` note, the report row, and docs saying why (no formatting is stored).
6. **Plan size in the GUI**: a style with several hundred rows. Mitigation: 100-row pages, one page in the DOM, a test; the existing 50k-row crash rule is respected.
7. **Corpus test cost**: 200 workbooks times several scopes on a 2-CPU shared machine. Mitigation: background, `nice`, timeout, a workbook cap parameter, memory check.
8. **Import cycle** `templates.py` / `styleformat.py` (already handled by function-level imports in B8); the update module follows the same pattern.
9. **Two terminals, one GitHub login**: the builder PR must be checked against `git fetch` state before each step (CLAUDE.md section 6).

10. **Stored style values make v3 files unreadable to older py-tbparse** (owner answer 5). A template made with `--with-style` or an output made with `--style` is refused whole by 0.6.1 and earlier ("made by a newer py-tbparse", exit 4), including everything in it that has nothing to do with style. Mitigation: version 3 only when values are stored; the existing message; the release note and `docs/templates.md` say it; `--no-style`-free runs stay v2. Further risks of the same choice: the answers file grows by the style size per output; a stored style that fails validation or its hash blocks `template update` (exit 4) until the user passes `--style` or `--no-style`; a user may be surprised that update re-applies a style they forgot (the note and the plan say so). Test: `test_stored_style_v3_and_old_reader_refuses`, section 11.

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
- `docs/templates.md`: "Carry a style" section: remove "`template update` does not carry the style forward, and the Templates view of the GUI has no style control yet"; add update behaviour (section 5), the stored values, the version 3 warning for older py-tbparse, the picker, the conflict table; keep the not-opened-in-Tableau line.
- `docs/cli.md`: options and exit-code rows. `docs/api.md`: `update_from_answers` and the scope. `docs/gui.md`: the picker (keyboard, states). Docstrings of every changed function.
- `docs/tableau-check.md`: rows 47 to 52; **status line stays "not run"**.
- `docs/wp7-style-plan-slice2.md`: Q2 and Q4 lines point here.
- `docs/ROADMAP.md`: not edited by this docs PR or by the builder; the coordinator adds a card.
- Release note draft: section 7.

## 16. Questions the owner must answer

None open. Every question of the first draft is answered (section 0). The two facts below are consequences the owner accepted, listed so the builder does not ask again:
- Templates and outputs made with a style are format version 3, which older py-tbparse refuses (5.3, risk 10).
- Release and version: hold; nothing releases without the owner's word.
