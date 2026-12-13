# WP7 slice 1b: colour ramps written inside a workbook become named palettes

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse). Spec only: no code is written by this page. Written 2026-12-13 against `main` at `149dbfb` (0.6.2 released). Roadmap row B7 ("planned after 0.6.0, owner 2026-11-20; needs a spec first"). Plan: [../wp7-style-plan.md](../wp7-style-plan.md) section 7 (deferred item 1, "slice 1b, inline ramps"). Palette pages: [../styles.md](../styles.md), [../style-model.md](../style-model.md). Check list: [../tableau-check.md](../tableau-check.md). Model for structure: [wp7-4-style-followups.md](wp7-4-style-followups.md).

Marks: **READ** = from code or docs I read on that commit; **VERIFIED** = I ran it. Nothing below says a result works in Tableau: no output of this slice has been opened in Tableau Desktop, and the Tableau rows in section 11 are the owner's checks. "Schema-valid" is used only where a named test shows it (and only once the builder has written that test).

## 0. Questions for the owner (every one has a recommended default; none is asked by this page)

The coordinator asks these. Where the owner does not answer, the default is what the builder does.

| # | Question | Recommended default |
| --- | --- | --- |
| Q1 | The roadmap row names no builds. I read "A, B, C, not D" as: **A** list the inline ramps (`show`), **B** export them (`.tps`, `.style.json`), **C** import them into a workbook's `<preferences>` (the same workbook, or another), **D** make the sheets point at the new named palette (rewrite the encodings; recolour anything). Is that the intended split? | Yes, as read. D is not built (section 1). |
| Q2 | Name of a generated palette. Inline ramps have no name (all 19 in the corpus have `name=""`). | `<workbook stem> <field caption> ramp`; the field's bare name when it has no caption; the sheet name when that bare name is `Calculation_<digits>`; `ramp N` when the field cannot be read. A repeated name gets ` (2)`, ` (3)`. Section 3.3. |
| Q3 | Is reading inline ramps opt-in or always on? | **Opt-in**: `--include-inline` (library `include_inline=True`), off by default, so no existing output of `show`, `export`, `import` or `extract` changes. |
| Q4 | The same ramp (same type and colours) on several sheets: one palette or several? | **One** (first sheet's name wins), the others listed as `duplicate` in the report. |
| Q5 | A ramp whose encoding carries `reverse`, `num-steps` (stepped colour), `center`, `min`, `max` or `symmetric` (settings of the encoding, not of the palette). | Export the colours in the order stored in the workbook, drop the settings, and **report** how many were dropped (`settings_dropped`). Do not skip such ramps. Tableau check row 55 asks what `reverse` means for the picker. |
| Q6 | The app (GUI). | **Wait.** First PR: library and CLI. A second small PR adds only a checkbox, an `origin` column and the export of ticked ramps (section 6); it adds no "download the workbook with its ramps" action. |
| Q7 | Should `style extract` (formatting) also take inline ramps? | **No.** `extract` keeps its palettes as today, so every style file with formatting stays byte-identical (section 4). |
| Q8 | Clash default when a generated name matches a palette the target already has with other colours. | `fail`, as for every palette import (library, CLI, GUI), with the same four policies. No special default for ramps. |
| Q9 | A ramp with more than 20 colours (1 of 19 in the corpus; Edit Colors shows 20). | Keep the existing rule: a **warning**, never invalid, all colours written. |
| Q10 | Is a "promote the ramps of this workbook into itself" shortcut command wanted? | **No new command.** `style import WB WB --include-inline --write -o NEW` does it (dry run first), and the docs show that line. |
| Q11 | An inline ramp that does have a non-empty `name` (not seen in the corpus). | Use that name as given (it is the author's), with the clash rules of section 5. |
| Q12 | Release and version. | **Hold.** No version is chosen and nothing releases without the owner's word; the builder bumps nothing. |

## 0.1 Owner answers (2026-12-13)

1. **Scope: list, export, import** (A, B, C). Pointing sheets at the palette or recolouring (D) is not built.
2. **Names:** `<workbook stem> <field caption> ramp`, with the fallbacks in the question above.
3. **Inline ramps are opt-in:** `--include-inline`, off by default.
4. **The GUI is part of this work, in the same PR** (the owner chose this over the default of a second small PR): a checkbox, an `origin` column and export only; no action that writes the open workbook.
5. **Questions 4, 5, 7, 8, 9, 10, 11 and 12 take the defaults above:** identical ramps become one palette; encoding settings are dropped and counted; `style extract` ignores inline ramps; clash default `fail`; more than 20 colours warns and keeps; no promote command; a non-empty inline name is used as given; no release is chosen.

## 1. Scope

Built (one builder PR for A, B and C; the GUI is a second small PR, Q6):
1. **A. Read and list** inline ramps as palettes with generated names (section 3).
2. **B. Export** them to a `Preferences.tps` or a `*.style.json`, merged with named palettes if the user gives several sources (section 3.5).
3. **C. Import** them into a `.tps`, `.twb` or `.twbx` as named palettes in `<preferences>` (section 3.6), with the existing clash policies.

Not built:
- **D.** Pointing a sheet at a palette, removing the inline ramp from the sheet, or any change inside a `<worksheet>`: the encodings stay exactly as they are (the corpus test compares them byte for byte). READ: the plan lists "recolouring marks" as never (wp7-style-plan section 7, item 4); nothing in the XSD or the corpus shows a way for an encoding to reference a custom palette by name (READ: the `palette=` attributes seen name built-in ids such as `green_10_0`; VERIFIED only that 126 encodings carry one, not that none of them names a custom palette). The ramps in the sheet keep working as they do today.
- Per-value colours (`encoding type="palette"` with `<map>`/`<bucket>`: 157 plus 36 in the corpus), built-in palette ids, pane styles and any recolouring.
- Categorical (`regular`) palettes from inline data: inline ramps are only ordered (section 2.3).
- A new command, a new file format version, or a change to a default of an existing command.
- A release, a version bump or a `docs/ROADMAP.md` edit (the coordinator edits the roadmap).

Everything it writes **adds named palettes to the colour picker; it recolours nothing**, and the fixed CLI line of slice 1 stays ("palettes are now in the colour picker; existing marks keep their colours").

## 2. What the workbooks contain (investigation)

### 2.1 Method

VERIFIED: two read-only Python scripts (kept outside the repo, in the session scratch folder; they print counts only and no file name or content) walked the 200 workbooks of `tests/corpus` (all read, none unreadable) with a hardened `lxml` parser and counted every `<color-palette>` element by parent, attributes and colour count. The numbers are census numbers: they describe this corpus, not all workbooks. The corpus is read locally; nothing from it is copied, committed or printed by this spec, and the tests of section 9 print counts only.

### 2.2 Counts (VERIFIED)

| Fact | Count |
| --- | --- |
| Workbooks read | 200 |
| `<color-palette>` elements, all parents | 22 in 13 workbooks |
| ...of which named, in `/workbook/preferences` (slice 1 reads these) | 3 in 3 workbooks (two `regular`, one `ordered-sequential`; one has `custom="true"`) |
| ...of which **inline ramps**, inside an `<encoding>` (this slice) | **19 in 10 workbooks** |
| Inline ramps per workbook | 6 workbooks have 1, 3 have 2, 1 has 7 |
| Workbooks where an inline ramp and a named palette both occur | 0 (the 13 are disjoint) |
| Workbooks with at least one inline ramp that already have a `/workbook/preferences` element | 10 of 10 (so no `<preferences>` would have to be created for them; 14 of the 200 workbooks lack one) |
| Inline ramp `type` | `ordered-sequential` 10, `ordered-diverging` 9; **never `regular`** |
| Inline ramp `name` attribute | empty (`name=""`) in 19 of 19 |
| Inline ramp attributes | exactly `name`, `type`, `custom`; `custom="true"` in 19 of 19 |
| Colours per inline ramp | 11 colours: 15 ramps; 13: 2; 19: 1; 23: 1 (the 23-colour one is over the 20 Edit Colors shows) |
| Colour text | all `#RRGGBB`; none with alpha; none invalid |
| Same ramp (type and colours) in more than one workbook | 0 of the 18 distinct colour lists |
| A workbook that repeats an identical ramp | 1 workbook |
| Workbooks where one field has more than one inline ramp | 2 |
| Built-in palette ids (`encoding/@palette`, never copied): colour encodings that carry one | 126 (36 on `type="palette"` in 23 workbooks, 90 on `type="interpolated"` in 48 workbooks) |

The numbers the spec relies on are the first rows down to "A workbook that repeats an identical ramp"; the built-in id row is information only.

### 2.3 Where inline ramps sit, and how they differ from `Preferences.tps` palettes

VERIFIED on the corpus (19 of 19) and READ on `tests/fixtures/style/palettes.twb`:
- **Location.** `workbook > worksheets > worksheet > table > style > style-rule[@element='mark'] > encoding`, with the single child `<color-palette name="" type=".." custom="true">` and `<color>` children. The encoding is `attr="color"`, `type="custom-interpolated"` and carries a `field` in every case (19 of 19, always in the form `[datasource].[field]`; 12 are calculations, 7 plain fields).
- **Named palettes** (slice 1) live once in `/workbook/preferences` (or `Preferences.tps`), have a name and a type of any of the three kinds, and are **workbook-wide**. An inline ramp belongs to **one sheet's colour encoding** and has no name.
- **Kinds.** `regular` (categorical) palettes occur only as named palettes. Inline ramps are `ordered-sequential` (a ramp from low to high) or `ordered-diverging` (a ramp with a middle). A stepped colour encoding (`num-steps`) is also `custom-interpolated` here (7 of 19 carry `num-steps`).
- **Encoding settings that are not palette content**: `reverse` (5 of 19), `num-steps` (7), `symmetric` (4), `center` (1), `min` (1), `max` (1) are attributes of the `<encoding>`, so they cannot be written into a `<color-palette>`. READ: the XSD `ColorPalette-G` has only `name`, `type` and the five flags (`not-reference-band`, `not-filled`, `not-categorical`, `not-quantitative`, `custom`); the same group is allowed inside `Encoding-G` and inside `Preferences-G`, so the element has one shape in both places.
- **Identifiers.** There is no id or GUID: a ramp is identified only by position, its sheet and its encoding's `field`. All names the current code sees in the three named palettes are plain text (VERIFIED: no GUIDs). So any name for an inline ramp must be **made up by py-tbparse** (section 3.3).
- **What the current code does with them.** READ: `_collect` in `py_tbparse/style.py` reads only `/workbook/preferences/color-palette`. VERIFIED: `read_palettes("tests/fixtures/style/palettes.twb")` returns the three named palettes and ignores the fixture's inline ramp (that fixture has one inline ramp, `attr="color"`, `type="custom-interpolated"`, `field="[Calculation_1]"`).

### 2.4 What the corpus cannot tell us

Whether Tableau shows a workbook-level palette whose colours equal a sheet's ramp in the colour picker, what `reverse` does to the order a picker shows, and whether a made-up name is fine for Tableau. None of this has been opened in Tableau; see section 11 and the assumptions (section 12).

## 3. Behaviour

### 3.1 Library surface (all in `py_tbparse.style`, exported from `__init__.py`; section 7 lists the API page entries)

```python
read_palettes(source, report=None, include_inline=False) -> list[dict]
palette_records(source, include_inline=False) -> list[dict]
palettes_table(source_or_palettes, include_inline=False) -> pd.DataFrame
inline_ramps(source) -> list[dict]                      # the raw ramps with their sheet, field and settings, for show and the GUI
build_export(sources, fmt, select=None, on_clash="fail", name=None, report=None, include_inline=False) -> bytes
export_palettes(sources, output_path, select=None, on_clash="fail", name=None, overwrite=False, report=None, include_inline=False) -> str
```

- `include_inline=False` is today's behaviour, byte for byte. `include_inline=True` applies only to `.twb` and `.twbx` sources; a `.tps` or `.style.json` source holds no inline ramps and is read as before (not an error, so one command line can mix sources).
- **No new import API.** `plan_palette_import`, `build_with_palettes` and `import_palettes` take a list of palette dicts (READ: `palettes: list | dict | str`); the caller passes `read_palettes(wb, include_inline=True)`. The CLI does that for `--include-inline`.
- Palette dicts stay `{name, type, colors, attrs}` (READ: `_PALETTE_KEYS`; VERIFIED: a palette entry with an extra key, `origin`, is refused by `load_style` with `StyleError`). So **provenance is not stored in a palette**; it lives in the records and the report (`origin`, `sheet`, `field`).
- `read_palettes(..., include_inline=True)` returns named palettes first (file order, as today), then the inline ramps in document order (sheet order, then encoding order).

### 3.2 What counts as an inline ramp

Every `//worksheet/table/style/style-rule/encoding/color-palette` (the XPath is deliberately by shape: any `<color-palette>` whose parent is an `<encoding>`; the corpus holds them only at the path of 2.3, and the builder's test asserts that every `<color-palette>` of the corpus is either under `/workbook/preferences` or under an encoding, so an unseen location fails loudly). The same validity rules as for named palettes apply (`_problem`): a ramp with no colour, a colour that is not `#RRGGBB`/`#RRGGBBAA`, or a `type` outside the three kinds is `invalid` and never exported; an 8-digit colour and more than 20 colours are warnings. `type="regular"` on an inline element would be valid and exported as given (never seen).

### 3.3 The generated name (default, Q2)

Deterministic, no clock, no random:
1. Base text: `<workbook stem> <caption> ramp`, where the stem is the workbook file name without extension (for a `.twbx`, the package name) and `caption` comes from the encoding's `field`, parsed as `[datasource].[field]`: take the last bracketed part, strip a Tableau derivation prefix and suffix (`none:Calculation_1:nk` gives `Calculation_1`), look it up as `column[@name='[Calculation_1]']/@caption` in the datasource named by the first bracket, and use the caption when there is one; otherwise the bare name.
2. If the caption is absent and the bare name matches `Calculation_<digits>`, use the **sheet name** instead of the bare name (`<stem> <sheet> ramp`).
3. If the field cannot be parsed: `<stem> ramp N`, N the 1-based position among the workbook's inline ramps.
4. Whitespace collapsed, control characters removed, no other change (no case change, non-Latin text kept; no length clipping: Tableau's limit, if any, is unknown, assumption 17).
5. **Deduplicate within the workbook**: an identical ramp (type and upper-cased colours) seen again is not a new palette (`duplicate`, Q4); a different ramp with a name already taken gets ` (2)`, ` (3)` (the same shape as the existing `rename` policy). This deduplication is **not** governed by `on_clash`: those names are ours to make unique.

VERIFIED (crude, datasource-blind lookup; the builder re-measures with the datasource-aware rule): a column caption was found for 11 of the 19 ramps' fields; the other 8 would fall to rule 2 or 3. So rule 2 matters for real workbooks.

The name uses a workbook's own field and sheet names. That is the user's own data in the user's own output file; it is never printed from the corpus tests, which compare counts and hashes only.

### 3.4 `style show --include-inline` (A)

`py-tbparse style show SRC [SRC ...] --include-inline [--format table|csv|json]` lists named palettes as today plus the inline ramps. With the flag the table has three more columns after `reason`: `origin` (`workbook` or `inline`), `sheet` and `field` (empty for named palettes). Without the flag the columns are exactly `PALETTE_COLUMNS` as today (`PALETTE_COLUMNS_INLINE = PALETTE_COLUMNS + ["origin", "sheet", "field"]` is a new constant). `status` is `ok`, `warning`, `invalid` or `duplicate`; `reason` says why. A workbook with no inline ramps prints the named ones only and exits 0.

### 3.5 `style export --include-inline` (B)

`py-tbparse style export SRC [SRC ...] -o OUT.tps|OUT.style.json --include-inline [--palette NAME ...] [--on-clash ...] [--name N] [--overwrite]`. Inline ramps join the merge in source order after each source's named palettes; clash handling between sources is the existing one. `--palette NAME` selects by exact name, which for a ramp is the generated name; a name not found is an error (exit 4, as today). The output is an ordinary `.tps` or `.style.json` (section 4). Report: the existing keys plus `report["inline"] = {"found", "exported", "duplicates", "invalid", "warnings", "settings_dropped"}` (counts and, for names, only generated names). The CLI prints one extra stderr line when ramps were exported: `N colour ramp(s) written as named palettes; their sheets still use their own ramps; ramp settings (reverse, steps, centre) are not part of a palette (M ramps had some)`.

### 3.6 `style import ... --include-inline` (C)

`py-tbparse style import LIB TARGET --include-inline [--palette NAME ...] [--on-clash ...] [-o OUT] [--overwrite] [--write]`: reads LIB with `include_inline=True`, then the existing plan and write. LIB and TARGET may be the same workbook (the output is a new file; READ: only an output equal to the input is refused). Dry run (no `--write`) prints the plan table (`add`, `skip-identical`, `skip`, `rename`, `replace`, `invalid`, `fail`) and writes nothing. Written palettes go after the last existing `<color-palette>` (existing rule); `<preferences>` is created only if missing (the 10 corpus workbooks with ramps all have one). Everything else in the target, including the sheet ramps, is untouched.

**Idempotence.** Importing a workbook's own ramps into itself twice: the second plan is all `skip-identical` (same generated names and colours), so `--on-clash fail` does not fail on the second run; a test pins this.

## 4. File format effects

- **Style file (`*.style.json`)**: no change. An exported ramp is an ordinary palette entry `{name, type, colors, attrs}`; `attrs` is `{"custom": "true"}` when the ramp had it. The file stays **version 1** when it holds palettes only (READ: `PALETTE_ONLY_VERSION`; VERIFIED: `make_style` with one palette writes version 1) and version 2 or 3 only when the file also holds formatting, which this slice never adds. `STYLE_VERSION` is not changed, so **no version-2 file changes** and no older py-tbparse refuses a file because of this slice. `sources` lists the workbook as today. Per-palette provenance is not stored (section 3.1).
- **`Preferences.tps`**: no change in shape (`tps_bytes`).
- **Workbook**: only `/workbook/preferences` gains `<color-palette>` elements, placed by the existing rule. No `<worksheet>` byte changes, so the inline ramps remain; this is what makes D unnecessary for the claim "nothing is recoloured".
- **`style extract`** (Q7) and `template make --with-style` do not read inline ramps; their style files are byte-identical to today's. The option exists only on `show`, `export` and `import` (a `--include-inline` on `check`, `apply` or `extract` is an unknown option, exit 2).
- **Workbook XML schema**: the added elements are `ColorPalette-G` children of `Preferences-G`, the shape slice 1 already writes. The test of section 9 compares with `new_schema_errors`; until it passes no text may say "schema-valid".

## 5. Clash rules (consistent with the existing palette `on_clash`)

READ: `CLASH_POLICIES = ("fail", "skip", "rename", "replace")`; the library functions and the CLI default to `fail`.
- A **clash** is the same exact, case-sensitive name with a different definition (type or colours; `attrs` ignored), in the target or between sources. Same name and same definition is `skip-identical`. A name that differs only in case is not a clash and gives the existing warning.
- `fail` (default): any clash stops the whole plan before anything is written; the message lists the names and suggests `replace` ("new version of my palette") or `rename` ("keep both"). Under `--write` exit 5; a dry run exits 1.
- `skip`, `rename` (` (2)`, next free number) and `replace` (same position) behave as for named palettes.
- Within one workbook the generated names are made unique first (section 3.3 rule 5), so a clash can only be with a palette that is already in the target or another source.
- `select` by exact name; `rename`'d names are not re-selectable in the same run.

## 6. GUI (small; recommended to wait, Q6)

READ: the Styles view (`py_tbparse/webui/styles.js`, routes in `py_tbparse/webgui.py`) lists the open workbook's named palettes with colour chips, 100 rows a page, and exports ticked ones as downloads; it never writes the open workbook on the server. A second PR may add, and nothing else:
- A checkbox **"Also list the colour ramps inside sheets"** (off), a small `origin` text on those rows ("ramp on sheet X") and the same chips and export of ticked rows. The generated name is shown as the palette name.
- Allowed-keys entries: `/style/palettes` GET parameter `inline=1`; `/style/export` key `include_inline` (boolean; unknown values HTTP 400 as today). `/style/state` gains `inline_found` (a count).
- States: with no ramps, "This workbook has no colour ramps inside its sheets." Empty list handling, paging (100 rows, never all rows in the DOM) and keyboard behaviour stay those of the existing card; the checkbox is in tab order with a visible label and `aria-live="polite"` on the count line.
- **Not in the GUI**: adding ramps to the open workbook, or any "download the workbook with its ramps as palettes" action (it would be a new writer with its own plan view). Until the owner wants it, the GUI user exports and uses the CLI to import.
- GUI tests: a server test for the key checks and the row cap; the Playwright test is local and not run on the shared machine without the owner's go.

## 7. API and CLI summary

Library: section 3.1. CLI: `--include-inline` on `style show`, `style export`, `style import`; nothing else changes. Docs tests: `tests/test_api_doc.py` (every new public name has a `docs/api.md` bullet and a docstring) and `tests/test_exit_table_docs.py` must stay green.

### 7.1 Exit codes (scheme of `plan-0.6.0-exit-codes-and-errors.md`; precedence 3, 2, 4, 5, 6, 7, 1, 0; READ `PRECEDENCE` in `errors.py`)

| Situation | Code |
| --- | --- |
| `show` lists (with or without ramps, with or without invalid ones); `export` or `import --write` done; a dry run that is clean | 0 |
| `import` dry run that finds a clash under `--on-clash fail` | 1 |
| unknown option (`--include-inline` on a command that lacks it); wrong output suffix | 2 |
| unexpected exception | 3 |
| source unreadable, not a workbook/`.tps`/`.style.json`; `--palette NAME` not found; invalid style file | 4 |
| output exists; a clash under `--on-clash fail` with `--write`; output equals an input | 5 |
| integrity (6) | not produced: palettes add no references. A dangling reference in a test is a bug, not a code |
| some ramps or palettes `invalid` but the rest were written | 7 |

VERIFIED (ran `python -m py_tbparse.cli style export` on a workbook with no palettes): that case exits **1** with "no usable palettes found". The builder keeps today's behaviour for "nothing to export" with and without the flag and writes a test that pins the code it finds; if the scheme says 4 or 7 there, it is a separate fix, not part of this slice (listed in section 10 as a risk to confirm).

## 8. Order of work for the builder (small steps; one commit per step; no version bump)

1. Fixtures (`tests/fixtures/style/ramps.twb`, section 9) and the reader: `inline_ramps`, `read_palettes(include_inline=)`, naming rule, deduplication, report keys. Unit tests 1 to 8.
2. `palettes_table`/`palette_records` columns, `style show --include-inline`.
3. `build_export`/`export_palettes`, `style export --include-inline`, the stderr line, report.
4. `style import --include-inline` (reads with the flag; no import API change), idempotence and clash tests, CLI tests and exit rows.
5. Corpus test (section 9.2), run locally with resource limits; report peak memory and load.
6. Docs (section 10) and the Tableau rows (section 11) last.
7. Second PR, only if the owner agrees (Q6): the GUI of section 6.

## 9. Tests

### 9.1 Unit (fixtures only; `tests/test_style_ramps.py` plus additions to `tests/test_cli.py`)

Fixture `tests/fixtures/style/ramps.twb`: `palettes.twb` plus hand-made inline ramps: a sequential and a diverging ramp on different sheets; the same ramp twice on two sheets; two different ramps on one field; one with `reverse`, `num-steps`, `center`; one on a `Calculation_<digits>` field without caption; one on a captioned field; a non-Latin caption (for example `品牌色`); a 23-colour ramp; an 8-digit colour; a ramp with a bad colour and one with none; one ramp with a non-empty name (Q11). No corpus content.

1. `test_inline_off_by_default`: `read_palettes`, `palettes_table`, `export_palettes` give today's result on `ramps.twb` (the three named palettes only; `PALETTE_COLUMNS` unchanged).
2. `test_inline_ramps_found_in_order`: with the flag, named first, then ramps in document order; types and colours kept; `attrs == {"custom": "true"}`.
3. `test_generated_names`: the rules of 3.3 (caption, bare name, `Calculation_` falls to the sheet name, unparsable field gives `ramp N`, non-Latin kept, whitespace collapsed).
4. `test_duplicates_and_name_dedup`: identical ramp listed once (`duplicate`), different ramps with one name get ` (2)`, ` (3)`.
5. `test_invalid_and_warning_ramps`: bad colour and empty ramp are `invalid` and never exported; 23 colours and 8 digits warn.
6. `test_settings_dropped_and_reported`: `reverse`, `num-steps`, `center` counted in `report["inline"]["settings_dropped"]`; not present in the output.
7. `test_export_roundtrip`: export with the flag to `.tps` and `.style.json`; `check_style_file` is `[]`; `read_palettes` of the result equals the exported palettes; the style file is version 1 and has no extra key.
8. `test_style_file_versions_unchanged`: `style extract` on `ramps.twb` is byte-equal to the pre-slice output (Q7); a version 2 and a version 3 style file load as before.
9. `test_import_into_same_workbook`: `import WB WB --include-inline --write`: the ramps are in `<preferences>` after the last palette; every `<worksheet>` subtree is byte-equal; `new_schema_errors(before, after) == []`; `TwbParser(out)` works.
10. `test_import_idempotent`: importing the output's own ramps again is all `skip-identical` and exits 0 under `--on-clash fail`.
11. `test_clash_policies_for_ramps`: a target with a same-named palette of other colours: `fail` writes nothing (dry run exit 1, `--write` exit 5), `skip`, `rename`, `replace` keep position.
12. `test_select_by_generated_name`; an unknown name exits 4.
13. `test_include_inline_on_tps_and_json_sources`: accepted, no effect, no error.
14. `test_cli_exit_codes`: every code of 7.1 appears (pattern of `tests/test_exit_codes.py`); `--include-inline` on `apply` exits 2; the "nothing to export" code is pinned as found.
15. `test_cli_dry_run_writes_nothing`.

### 9.2 Corpus (`tests/test_corpus.py` or a new `tests/test_corpus_ramps.py`; local only; read the corpus, never copy, commit or print a file name or content)

Run with `nice -n 10`, a timeout, in the background if it takes minutes; check `free -m` first (about 1.5 GB free needed, as the other corpus tests).
1. Every `<color-palette>` of every workbook is under `/workbook/preferences` or under an `<encoding>` (an unseen location fails the test).
2. Census pinned as counts: 19 inline ramps in 10 workbooks, none `regular`, all `custom="true"`, 0 invalid, 1 with more than 20 colours, 0 workbooks with ramps and no `<preferences>`. If the corpus changes, the numbers are updated in the same commit with a reason; the test prints only totals.
3. For all 200 workbooks: `read_palettes(include_inline=True)` never raises; with the flag off the result equals today's (named ones only).
4. For the 10 workbooks with ramps: export to `.tps` and `.style.json` passes `check_style_file` and re-reads the same palettes; generated names are unique within each workbook; a self-import (workbook into itself) writes only `add` rows the first time and only `skip-identical` the second.
5. After the self-import: every `<worksheet>` is byte-equal to the input; `new_schema_errors` of the result against the original is empty (known issues in a named dict with a documented reason per workbook; the test fails on any other); no new `_.fcp.*` edit; `validate_workbook` finds no new problem.
6. Importing all generated palettes (merged, `on_clash="skip"`) into every workbook adds no new schema error (the pattern of `test_style_palettes_on_every_workbook`).
7. A hash of generated names is compared between two runs (determinism); names are never printed.
8. The log has totals only (workbooks, ramps, rows by action); peak memory and load are reported with the result.

## 10. Docs to update (same PR as the code)

- `docs/styles.md`: the "Not read: the unnamed colour ramps inside a sheet's colour encoding" bullet becomes "read only with `--include-inline`"; a section "Colour ramps inside a workbook" with the fixed warning (it recolours nothing; the sheet keeps its own ramp), the naming rule, the settings that are not carried, the `style import WB WB --include-inline` example and the dry run; assumptions 15 to 18 (section 12); the "Not covered" line keeps D.
- `docs/cli.md`: the three options and the exit-code line for `style`. `docs/api.md`: the new and changed names. `docs/wp7-style-plan.md` section 7 item 1: a one-line pointer to this spec ("built in slice 1b, see specs/wp7-1b-ramps-to-palettes.md"). `docs/style-model.md`: the census counts of 2.2 (counts only), if the builder wants the evidence there.
- `docs/gui.md`: only with the GUI PR. `docs/tableau-check.md`: rows 53 to 56 (section 11); **its status line stays "not run"**.
- `docs/ROADMAP.md`: not edited by this docs PR or by the builder; the coordinator updates row B7.
- Docstrings of every changed function.

## 11. Tableau check rows (the owner's checks; nothing here claims a result; the Result column stays empty)

For `docs/tableau-check.md`, numbered after row 52, and for `scripts/make_tableau_check_pack.py` where a file can be made from a committed input. "Pass" and "Fail" as that page defines them.

| Row | File and command | What to look for |
| --- | --- | --- |
| 53 | `53-ramps-into-itself.twb`: `style import ramps-check.twb ramps-check.twb --include-inline --write` (a committed fixture the builder names, with one sequential and one diverging ramp on two sheets) | Opens with no dialog. Both sheets still draw with their own ramps, colours unchanged. In Edit Colors of a sheet's colour legend, the palette list offers the new palettes under the right kind (sequential, diverging) with the generated names. Fail: a dialog, a changed sheet colour, a lost ramp after save and reopen. |
| 54 | `54-ramps.tps`: `style export ramps-check.twb --include-inline -o 54-ramps.tps`, copied (with a backup) over `Preferences.tps`, Tableau restarted | The palettes appear in the colour picker of a **new** workbook; the names and the order are as in the file. Fail: Tableau ignores the file or reports an error. |
| 55 | The same workbook with one ramp that has `reverse` in its encoding | Which way does the picker show the exported palette (as stored in the file, or as the sheet shows it)? Record it; it decides whether Q5 needs a follow-up. |
| 56 | A ramp with 23 colours and a stepped ramp (`num-steps`) | Edit Colors shows at most 20 colours; note what is shown for the stepped ramp's palette. Fail: a dialog or a broken picker. |

## 12. Assumptions nobody has checked in Tableau (for `docs/styles.md`, numbered after 14)

15. A named palette in `<preferences>` whose colours equal a sheet's inline ramp is offered in the colour picker of that sheet's legend (sequential or diverging list by its type). Not observed.
16. Tableau accepts a palette named by py-tbparse (workbook stem and field caption, with spaces and any script) without complaint, and compares names case-sensitively.
17. There is no name-length limit that the generated names exceed; a name with a leading or trailing space is not produced (the rule collapses whitespace).
18. The colour order stored in an inline ramp is the order the picker should show for the exported palette, also for ramps with `reverse` or `num-steps`.

## 13. Risks

1. **Users expect the sheet to switch to the new palette** (D). Mitigation: the fixed CLI line, the guide, the README limit; D is out of scope and said so.
2. **Made-up names**: they include the workbook stem and field or sheet name and depend on those. Renaming a field or reordering sheets changes the names of a later export, so a second `import --on-clash fail` may see a clash (same name, other colours) or a surprising ` (2)`. Mitigation: deterministic rule, dry run first, `rename`/`replace`, and the docs say names are not stable across edits.
3. **Name quality**: 8 of 19 ramps fall back from the caption (VERIFIED, crude); the sheet-name rule helps, `ramp N` is last. The owner may prefer another rule (Q2).
4. **Settings lost**: `reverse`, `num-steps`, `center`, `min`, `max` and `symmetric` are not part of a palette, so an exported palette may not look like what the sheet shows. Mitigation: counted and reported, check rows 55 and 56, assumption 18.
5. **Corpus is one sample** (10 of 200 workbooks, one with 7 of the 19 ramps). Unseen shapes (a ramp under another parent, a non-empty name) are handled by rule and by the "no unseen location" corpus test, not by evidence.
6. **Privacy**: names carry workbook and field text. They are written only to the user's own output; corpus tests print totals only; this spec quotes no name.
7. **"Nothing to export" exits 1** today (VERIFIED), which sits oddly with the scheme (4 for unusable input). Out of scope; pinned by a test so a later change is a decision.
8. **Resource use**: the corpus test reads 200 workbooks several times; nice, timeout, memory check, workbook cap parameter.
9. **Two terminals, one GitHub login**: before each step the builder checks `git fetch` and `gh pr list` state (CLAUDE.md section 6).
10. **Style-file growth**: a workbook with 7 ramps adds 7 palettes; the existing file limits apply, nothing new.

## 14. Not verified by this spec

- Anything in Tableau Desktop (picker behaviour, `reverse`, names, restart behaviour).
- The datasource-aware caption lookup (only a crude datasource-blind lookup was run: 11 of 19).
- The exact exit code of "nothing to export" through `py-tbparse` as installed (VERIFIED only via `python -m py_tbparse.cli`).
- The Playwright GUI behaviour (section 6 is a design, not run).
