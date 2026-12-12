# Colour palettes

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse).

`py-tbparse style` moves named custom colour palettes between workbooks, `Preferences.tps` files and a small JSON file (`*.style.json`). It saves you from editing `Preferences.tps` by hand when a team shares a corporate palette. The same command also copies **formatting** (fonts, workbook style rules, dashboard zone formats and sheet header and label formats) from one workbook to another; see [Formatting](#formatting-fonts-and-workbook-rules).

**Read this first.**

- **It only adds palettes to the colour picker. It recolours nothing.** A workbook that already uses colours keeps them exactly: Tableau writes the colour of each value into the datasource, and this tool never touches that. Importing a palette does not change a single mark.
- **Nothing it writes has been opened in Tableau.** The `.tps` shape comes from Tableau's help page ("Create custom color palettes") and from the `<preferences>` block of three public workbooks; no real `Preferences.tps` file was seen. Try the output on a copy, with a backup of your own `Preferences.tps`, before you rely on it. The assumptions nobody has checked are listed at the end of this page.
- **Your files are never modified.** `import` and `export` always write a new file. They never write over the input and never over an existing file named `Preferences.tps`, not even with `--overwrite`. There is no in-place option: you copy the new file into place yourself.

## Where palettes live

- In a workbook: `<workbook><preferences><color-palette name=".." type="..">` with one `<color>#RRGGBB</color>` per colour.
- In `Preferences.tps` (folder `My Tableau Repository`, under Documents): the same element. Restart Tableau Desktop after changing it. Edit Colors shows at most 20 colours per palette.
- Palette types are `regular`, `ordered-sequential` and `ordered-diverging`.
- Not read: the unnamed colour ramps inside a sheet's colour encoding, and Tableau's built-in palettes (`green_10_0` and so on).

## Command line

```bash
py-tbparse style show brand.twb Preferences.tps                      # table of the palettes found (--format csv|json)
py-tbparse style export brand.twb -o acme.style.json                 # or -o acme.tps; also --palette NAME (repeatable), --name, --on-clash, --overwrite
py-tbparse style import acme.style.json Preferences.tps              # the plan only, nothing written
py-tbparse style import acme.style.json Preferences.tps --write      # writes Preferences_palettes.tps beside it
py-tbparse style import acme.style.json report.twbx --write -o report_acme.twbx
py-tbparse style check Preferences_palettes.tps                      # problems in a .tps or .style.json
```

`SRC` and `LIB` can each be a `.twb`, `.twbx`, `.tps` or `.style.json`. The target of `import` is a `.tps`, `.twb` or `.twbx`; the output keeps its extension and defaults to `<name>_palettes.<ext>` beside it. A `.twbx` output keeps every other file of the package as it was.

- `import` writes nothing without `--write`. After `--write` it says that the palettes are in the colour picker and the marks keep their colours. For a `.tps` it adds: copy the file over `Preferences.tps` (keep a backup) and restart Tableau Desktop.
- **Name clashes.** A clash is the same name with different colours (same name, type and colours is "already there" and skipped; names that differ only in case are not a clash, the plan notes them). `--on-clash` is `fail` (default: stop, write nothing, say which names), `skip` (keep the existing one), `rename` (add as `Name (2)`, or the next free number) or `replace` (swap the existing palette in place). Use `replace` for a new version of your palette and `rename` to keep both. Style and library imports both default to `fail`; only style has `replace`.
- Palettes that cannot be used (no name, an unknown type, no colours, a colour that is not `#RRGGBB` or `#RRGGBBAA`) are listed as `invalid` and are never written. The command still writes the rest and exits 7.
- Exit codes: 0 fine; 1 `check` found problems in a readable file, or a dry run of `import` where a name clashes under `--on-clash fail`; 2 a wrong output suffix (for `check`: a file that is not a `.tps` or `.style.json`); 4 an error (for `check`: the file is missing or is not JSON or XML); 5 output exists, or a clash under `--on-clash fail` with `--write`; 7 some palette was invalid but the rest was written. Every command's codes: [cli.md](cli.md#exit-codes).
- Everything else in the target is kept: other `<preference>` elements, unknown elements in a `.tps`, all sheets and formats. A workbook is written again as a whole by the XML library, so quoting and spacing of the whole file can change, as with `rename`.

## In the GUI

The **Styles** view of `py-tbparse-gui` does the same on the open workbook. It has three cards, and the first two are about palettes: list its palettes with colour chips and the `check` results, export the ticked ones as a style file or a `Preferences_palettes.tps` (downloads only), and add the palettes of an uploaded `*.style.json` or `.tps` with the clash policy chosen on the page (default `fail`, plan and clash list shown first). It writes nothing on the server, so it never changes the open workbook or your `Preferences.tps`; the result is a download. The third card, **Formatting**, shows what `style extract` would read from the open workbook (**Download as style file** saves it) and applies the formatting of an uploaded style file as a download, with the plan shown first; **Replace formats the workbook already has** is `--force`, and Sheets is not ticked unless you tick it. It adds or changes formats, recolours no marks, and the result is schema-valid, not opened in Tableau. See [the GUI page](gui.md#styles).

## The style file

`*.style.json` is UTF-8 JSON with sorted keys: `format` (`py-tbparse-style`), `version` (1 or 2, see [Formatting](#formatting-fonts-and-workbook-rules)), `name`, `description`, `created`, `py_tbparse_version`, `sources` and `palettes` (a list of `name`, `type`, `colors` and `attrs`, in source order; `attrs` holds the other attributes of the palette, such as `custom`, as strings). A file with another format, a newer version or an unknown key is refused. A palette-only file is still written as version 1, so existing files and older py-tbparse keep working.

## From Python

`extract_style`, `format_table`, `style_warnings`, `plan_style`, `build_styled`, `apply_style` (formatting, below), `read_palettes`, `palettes_table`, `export_palettes`, `import_palettes`, `plan_palette_import`, `build_with_palettes`, `tps_bytes`, `make_style`, `save_style`, `load_style`, `check_style_file`, and for bytes instead of files `build_export`, `palettes_from_bytes`, `palette_records` and `palette_problems`, all in `py_tbparse` (module `py_tbparse.style`; errors are `StyleError`, a `ValueError`).

## Formatting (fonts and workbook rules)

Slice 2 of the style work (plan: [wp7-style-plan-slice2.md](wp7-style-plan-slice2.md)) moves **name-free formatting**: fonts, workbook style rules, dashboard zone styles and sheet header, label and cell formats. You can **read** that formatting out of a workbook into a style file (`extract`) and **write it** onto a copy of another workbook (`apply`), by scope: `workbook`, `dashboards` (both on by default) and `sheets` (only when you ask). It **adds or changes formats and recolours no marks**; it does not touch anything tied to a field name or a value. `import` still ignores every formatting section (it is for palettes).

```bash
py-tbparse style extract brand.twb -o brand.style.json     # --dashboard NAME, --scope workbook,dashboards, --no-palettes, --name, --overwrite
py-tbparse style show brand.twb --what formats             # the same, as a table (--format csv|json)
py-tbparse style check brand.style.json                    # also validates the formatting sections
py-tbparse style apply brand.style.json other.twb          # the plan only, nothing written
py-tbparse style apply brand.style.json other.twb --write  # writes other_styled.twb beside it
py-tbparse style apply brand.style.json other.twb --scope dashboards --dashboard "Weekly Overview" --write
py-tbparse style apply brand.style.json other.twb --scope sheets --sheet "Sheet 1" --write
py-tbparse style apply brand.style.json other.twb --on-clash fail   # exit 1 if any format would be kept (for CI)
```

What `extract` reads:

- **Workbook rules**: the workbook's `<style><style-rule>` for `all`, `worksheet`, `title` and `tooltip`. The font attributes (`font-family`, `font-size`, `font-weight`, `font-style`, `color`) go to `fonts`, keyed by element; every other format goes to `workbook_rules`. Only 7 of the 200 corpus workbooks have such a block, so most workbooks give nothing here: fonts usually live on titles, sheets and dashboards instead.
- **Dashboards**: the `zone-style` formats (`background-color`, `border-color`, `border-style`, `border-width`, `margin`, `padding`) summed up **by zone role**: `root` (the zone directly under the dashboard's zones), `container` (other layout zones), `sheet` and `title`. For each role and attribute the most frequent value wins (a tie goes to the first in document order); the attributes that had more than one value are listed as `mixed` and in the `note` column of `show`. So the file is a summary of what the dashboards do, not a record of one zone. The root's background is stored as `dashboard.background`. The dashboards' own `dash-title`, `dash-subtitle` and `dash-text` rules go to `dashboard.rules`. Without `--dashboard` all dashboards of the workbook are pooled.
- **Not read, and counted**: any format with a `field=` attribute, `encoding` children (per-value colours), every `_.fcp.*` feature-flag element, rules for other elements, other zone kinds (filters, text, images, legends), device layouts, pane styles and sheet title text runs. Sheet formats are read only with `--scope sheets` (below).
- **Nothing is invented.** A workbook without such formatting gives empty sections (and a version 1 file when it has no other formatting either). A value that Tableau wrote as boilerplate (`margin 4`, `border none`) is read like any other: the file cannot tell a choice from a default.

The version 2 file adds four optional sections, all values strings exactly as in the XML: `fonts` (`{element: {attribute: value}}`), `workbook_rules` (`[{element, formats: [{attr, value, scope?}]}]`), `dashboard` (`background`, `roles` as `{role: {attribute: value}}`, `rules` like `workbook_rules`) and `sheet_defaults` (like `workbook_rules`; extracted and written only with `--scope sheets`). `fonts` is a view of the same rules as `workbook_rules`, so one (element, attribute) may not be in both, and `dashboard.background` may not be repeated as `roles.root.background-color`. Allowed names are fixed lists in `py_tbparse.style`, and a test compares them with Tableau's schema. Colour attributes are `color` and `background-color` (there is no `font-color`). `check` refuses an unknown role, element or attribute, an empty value, a control character and anything with `_.fcp.` in it. A font family that is not one of the "Tableau *" faces is only a **warning**: it may not exist on the machine that opens the result, and what Tableau does then has not been checked.

### Applying it (`style apply`)

`apply` takes a style file (or any workbook, whose formatting is extracted on the fly) and a `.twb` or `.twbx` target. It prints a plan first, one row per format, and with `--write` saves a copy named `<name>_styled.<ext>`. The input is never modified, an existing output is never replaced without `--overwrite`, and the input itself never.

- **A format the target already has is kept, whatever its value.** There is no marker in the XML that tells a choice from a default Tableau wrote, so even `margin 4` or a font Tableau picked counts as explicit. The plan shows these rows as `skip`, with the target's current value; `--force` replaces them in place (position and other attributes kept). So on a workbook that already sets a font, `apply` will say "kept" and change nothing for that font; this is intended, not a bug. Whether a workbook rule would even show through the sheets' own formats is not known (see the assumptions).
- Actions per format: `add` (absent, written; the `<style>` block or the `style-rule` is created when missing), `same` (already that value; colours compare without case), `skip`, `force`, `unsupported`, `fail`. `--on-clash fail` turns every `skip` into `fail` and writes nothing, which suits CI. `--force` and `--on-clash fail` together are refused.
- **The `workbook` and `dashboards` scopes are written.** Fonts (`fonts`) and `workbook_rules` become `<style><style-rule element=..><format attr=.. value=../>`. A new `<style>` goes after `preferences` (and `style-theme`) and before the datasources; a new rule goes after the last real `style-rule`; a new format goes at the end of its rule. Formats with a `field=`, `encoding` children, `_.fcp.*` elements and every other rule are left as they are. `sheet_defaults` is written only with `--scope sheets` (see "Sheet formats").
- **Dashboard roles (`--scope dashboards`).** Each role of `dashboard.roles` is written as `zone-style` formats on every zone of that role in the **main layout** of each selected dashboard: `root` (the layout zone directly under the dashboard's zones), `container` (any other layout zone), `sheet` (a worksheet zone) and `title` (the title zone). `dashboard.background` is a `background-color` on the root only. A zone that has no `zone-style` gets one as its last child; a new format goes at the end of it. `dashboard.rules` (`dash-title`, `dash-subtitle`, `dash-text`) go into the dashboard's own `<style>` (an existing one, even empty, is reused; a missing one is created before `<size>`). Filter, legend, text, image and other zones, and **device layouts** (phone and tablet), are never touched, so a device layout keeps its old look. A role the style names but the dashboard lacks (no title zone), a storyboard and a dashboard without zones are reported as `no-target` (exit 7 after `--write`), never an error. The same rule as for workbook rules decides what is kept: any format a zone already has for that attribute is explicit, whatever its value, so **most corpus zones carry Tableau's own `margin 4`, `border-style none` and `border-width 0` and a default run keeps them**. The report counts these (`boilerplate_kept`) and the CLI prints "N of the kept formats are values Tableau writes by default (margin 4, no border); --force replaces them". Owner decision 2026-12-12 (plan Q2): any present format is explicit, Tableau's own defaults included; this is how it has worked since 0.6.0, so nothing changed. A default restyle keeps margins on zones that already carry `margin 4`; `--force` is the way to restyle them. The same count is reported for the workbook and sheets scopes too. A format that lives only in a feature-flagged `<_.fcp.*...style>` or `<_.fcp.*...zone-style>` block counts as explicit too, as for the workbook scope: it is kept (never edited), and `--force` adds a plain format beside it. The output is schema-valid, not opened in Tableau: check 43 in [tableau-check.md](tableau-check.md) is for that.
- **Feature-flagged style blocks.** Many Tableau workbooks (90 of the 200 in the corpus) keep their only workbook style as a flagged element `<_.fcp.X.false...style>`. `apply` never edits that element. A format the flagged block already sets (same element, attribute and scope) counts as the target's own: the plan shows its value as `current` and the action is `skip` (`fail` under `--on-clash fail`), or `same` when the value matches, and no plain `<style>` is added for it unless `--force`. With `--force`, and for formats the flagged block does not set, a plain `<style>` is added beside it and the plan and the report say so. How Tableau combines the two is unknown.
- Palettes in the style file are ignored unless `--palettes` is given (then `--palette-on-clash` decides, default `fail`). `.twbx` members other than the workbook are copied untouched. `--dashboard` and `--sheet` take exact names of the target and an unknown name is an error; `--dashboard` narrows the dashboards scope; `--sheet` narrows the sheets scope.
- The report after `--write` gives, per scope, applied (added plus forced), same, skipped and unsupported counts, and ends with "formats were added to the workbook; marks keep their colours; nothing here has been opened in Tableau".

### Sheet formats (`--scope sheets`)

- `style extract --scope sheets` (or `workbook,dashboards,sheets`) reads the name-free formats of every worksheet's `table/style` into `sheet_defaults`, the most frequent value over all sheets (`mixed` lists the others). Elements: `header`, `label`, `title`, `worksheet`, `cell`. Attributes: the font attributes, `background-color`, `border-*` and `text-align`; a format with `scope="rows"` or `scope="cols"` is a separate key. `--dashboard` does not narrow sheets.
- `style apply --scope sheets` writes `sheet_defaults` into the `table/style` of every sheet of the target, or of the sheets named with `--sheet NAME` (repeatable, exact names). It is opt-in: the default scopes never touch a sheet.
- What counts as explicit is the same as for the other scopes (plan Q2, decided 2026-12-12: any present format is explicit): a format the sheet already has for the same element, attribute and `rows`/`cols` scope is kept, whatever its value, unless `--force`, and so is one in a feature-flagged `_.fcp.*...style` block (never edited; `--force` adds a plain format beside it). A format bound to a `field=` is a different key: the name-free format is added beside it and the bound one is left alone. The report counts these as `field_bound_present` (per scope; the CLI prints "N key(s) also have a format bound to a field; those are not touched"); it is information only and changes no action.
- Never read or written: formats with a `field=`, `encoding`, `_.fcp.*` content, pane styles (`table/panes/pane/style`), sheet title text runs (their formatting is the opt-in `titles` scope below; their text is never read) and datasource styles. A missing `table/style` is created between `view` and `panes`.
- Sheet-level formats may win over workbook formats in Tableau, so a workbook font written with the workbook scope may not show on a sheet that has its own; this has not been checked. The output is schema-valid, not opened in Tableau (check pack file 45).

### Title runs (`--scope titles`)

Opt-in, decided by the owner on 2026-12-12 (slice 4, [specs/wp7-4-style-followups.md](specs/wp7-4-style-followups.md)); no default scope or existing command changes.

- `style extract --scope titles` reads the **attributes** of the runs in worksheet titles (`worksheet/layout-options/title/formatted-text/run`) and dashboard title zones (the main layout's zone with role `title`) into a `title_runs` section: `{"sheet": {...}, "dashboard": {...}}` with `fontname`, `fontsize`, `fontcolor`, `bold`, `italic` and `underline`, the most frequent value over all titles (`mixed` lists the others). **Never the text of a title, and never `fontalignment`.** A value that does not look like a font name, a number, a colour or `true`/`false` (for example a value that looks like a field reference) is not stored and is listed as unsupported.
- `style apply --scope titles` sets those attributes on the runs a title **already has**. It never creates a title, a run or a text: a sheet with no title run, or a dashboard with no title zone, is a `no-target` row (exit 7 after `--write`). The same Q2 rule as the other scopes: a run attribute that is already present is kept, whatever its value, unless `--force`; a title with formatted text in a feature-flagged block is explicit as a whole.
- A style file that has `title_runs` is **version 3**; a file without them is still version 2, so older py-tbparse reads everything but a titles style (it refuses version 3 with its usual "newer" message).
- The GUI Formatting card has a **Titles** checkbox, off by default, and the Templates view picker has one too.
- Checked on the 200-workbook corpus by a test that compares a hash of all run text before and after (`tests/test_corpus_style_slice4.py`; counts only, no names). Not opened in Tableau: how a run's own attributes rank against the workbook fonts there is unknown (assumption 13).

## Not covered

Recolouring marks, per-value colours, device layouts, pane styles, logos and number formats. Those are bound to fields, values or positions in a workbook (`docs/style-model.md` has the evidence). Carrying a style in a template (`template make --with-style`, `template apply --style`) is slice 3: see [templates.md](templates.md#carry-a-style).

## Assumptions nobody has checked in Tableau

1. A `.tps` written like this is read after a restart and its palettes show in Edit Colors.
2. A palette in a workbook's `<preferences>` is offered in that workbook's picker on a machine whose `.tps` lacks it.
3. `custom="true"` is optional, and 8-digit (alpha) colours are accepted in a `.tps` (the tool warns about them).
4. The picker order follows the file order; names are compared case-sensitively; what Tableau does when a workbook palette and a `.tps` palette share a name is unknown.
5. Adding or replacing a palette leaves the marks that use it unchanged (strongly suggested by the corpus, not observed).
6. A `<preferences>` block inserted where the 2026.2 schema puts it also loads in older Tableau versions.
7. A palette named like a built-in one (for example "Tableau 10") does not upset the picker.
8. (Formatting, extract only) The "most frequent value per role" summary is a fair picture of a dashboard; the `all`, `worksheet`, `title` and `tooltip` workbook rules are the ones Tableau reads for Format > Workbook (which element it writes there is unknown); and a workbook `<style>` block that we did not write ourselves is what a later `apply` would imitate. None of this was opened in Tableau.
9. (Applying fonts and workbook rules) A workbook `<style>` or `style-rule` added by py-tbparse is read and applied by Tableau and is not dropped when the workbook is saved; the `all`, `worksheet`, `title` and `tooltip` elements are the ones that carry Format > Workbook; a workbook rule shows through on sheets that have their own formats (Tableau's merge order between workbook, sheet and zone rules is unknown); a plain `<style>` added next to a feature-flagged `<_.fcp.*...style>` is accepted; a font missing on the machine is replaced silently; `font-weight` and `font-style` values copied as strings are valid. Checks 42 and 44 in [tableau-check.md](tableau-check.md) are meant to settle the first of these.
10. (Applying dashboard roles) Tableau accepts a `zone-style` added to a zone that had none, with formats appended at the end; a dashboard `<style>` with `dash-title` rules is honoured; a zone format wins over sheet and workbook rules (or loses, the order is unknown); a device layout that keeps the old zone styles still works after the main layout changed. Check 43 in [tableau-check.md](tableau-check.md) is meant to settle the first two.
11. (Applying sheet formats) Tableau accepts a `table/style` with `header`, `label` or `cell` formats added to a sheet that had none, and a bold header shows in Format > Header; a sheet format wins over, or loses to, a workbook font (order unknown). Check 45 in [tableau-check.md](tableau-check.md) is meant to settle this.
12. (Templates) A style written into a template (`template make --with-style`) is still there after `template apply`, and Tableau reads it as it reads the output of `style apply`. Not checked; the file for it is row 46 of [tableau-check.md](tableau-check.md).

**The check list for formatting** is rows 42 (workbook fonts), 43 (dashboard roles), 44 (kept versus `--force`) and 45 (sheet formats) of [tableau-check.md](tableau-check.md); `python scripts/make_tableau_check_pack.py DIR` makes their files and `commands.txt`. The Formatting card in the GUI runs the same code as the command line and has no row of its own. No row has been run: every formatting result here is schema-valid, not opened in Tableau.
13. (Title runs) A run's own `fontname`, `fontsize`, `fontcolor`, `bold`, `italic` and `underline` set by `--scope titles` are shown by Tableau on sheet and dashboard titles, and an attribute a run already had wins or loses against workbook fonts in a way nobody has checked. Row 49 of [tableau-check.md](tableau-check.md) is the owner's check.
14. (Updates) A style written by `template update` (stored with the old workbook, or given with `--style`) behaves like one written by `template apply`. Not checked; rows 51 and 52 of [tableau-check.md](tableau-check.md).
