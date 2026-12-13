# Python API

Everything below is importable from `py_tbparse` and is listed in `py_tbparse.__all__`
(`tests/test_api_doc.py` fails when this page and `__all__` disagree). It is grouped by what
you want to do. Each line is a short summary; the page linked at the top of each group has the
details, the options and the limits. Full signatures: `help(py_tbparse.name)`.

Conventions that hold across the package:

- A function that takes a workbook accepts a path (`.twb` or `.twbx`) or a `TwbParser`, unless the line says otherwise. Functions starting `extract_`, and `list_dashboards`, `dashboard_sheets`, `zone_kind` and `integrity_check`, take the parsed XML (`wb.doc`) instead.
- A function that writes a file returns the path as a `str` and never overwrites an existing file unless you pass `overwrite=True`. A dry run (no `output_path`) returns the report only.
- Tables are `pandas.DataFrame`s. Findings from `audit`, `check_template`, `validate_workbook` and similar share the columns in `FINDING_COLUMNS` of `py_tbparse.findings`.
- Nothing here has been opened in Tableau Desktop. Open every written workbook there before you use it ([verify-in-tableau.md](verify-in-tableau.md)).

## Stability

What you can rely on between releases. While the version is 0.x, nothing here is a 1.0 promise, but the tiers
say how much care a change gets. `tests/test_api_doc.py` checks that every name in `__all__` appears in exactly
one tier below.

### Stable core

Changed only with a deprecation first (see the rule below), and the column names of the tables count as part of
the interface. This tier is `TwbParser` and the tables of its `get_*` methods (names and columns), the diff
functions, the error classes and the exit-code helpers. Every error class below subclasses `PyTbparseError`
(itself a `ValueError`); `OutputRefusedError` is also a `FileExistsError`. Exit codes follow the table in
[cli.md](cli.md) (Exit codes); `ExitCode` and `exit_code_for` map errors to them.

`TwbParser`, `diff_tables`, `diff_workbooks`, `PyTbparseError`, `UsageError`, `InputError`, `RefusedError`,
`OutputRefusedError`, `IntegrityError`, `ExitCode`, `exit_code_for`

### Provisional

Every other name in `__all__` (102 names). Supported and documented, but while the version is 0.x a minor
release may rename, move or change them, with a note in the release notes.

`LibraryError`, `PruneError`, `SanitizeError`, `ScaffoldError`, `SliceError`, `StyleError`, `Template`,
`TemplateError`, `apply_field_renames`, `apply_scaffold`, `apply_style`, `apply_template`,
`apply_template_folder`, `audit`, `broken_sheets`, `build_export`, `build_imported_workbook`, `build_styled`,
`build_with_palettes`, `check_data`, `check_drift`, `check_style_file`, `check_template`,
`compare_field_schemas`, `dashboard_sheets`, `diff_template_revisions`, `explain`, `export_library`,
`export_palettes`, `extract_calculated_fields`, `extract_columns_with_table_source`, `extract_custom_sql`,
`extract_datasource_details`, `extract_initial_sql`, `extract_joins`, `extract_named_connections`,
`extract_parameters`, `extract_published_refs`, `extract_raw_fields`, `extract_relations`,
`extract_relationships`, `extract_style`, `extract_twb_from_twbx`, `field_usage`, `field_usage_summary`,
`format_findings`, `format_table`, `graph_data`, `import_library`, `import_palettes`,
`infer_implicit_relationships`, `inline_ramps`, `integrity_check`, `library_table`, `list_dashboards`, `load_answers`,
`load_library`, `load_mapping`, `load_rename_mapping`, `load_scaffold`, `load_style`, `load_template`,
`make_scaffold`, `make_style`, `make_template`, `normalised_diff`, `normalize_name`, `palette_problems`,
`palette_records`, `palettes_from_bytes`, `palettes_table`, `plan_import`, `plan_palette_import`,
`plan_style`, `prune`, `prune_doc`, `read_data`, `read_many`, `read_palettes`, `resolve_apply`, `run_rules`,
`sanitize`, `save_library`, `save_scaffold`, `save_style`, `scan_folder`, `slice_doc`, `slice_workbook`,
`style_from_bytes`, `style_warnings`, `suggest_field_renames`, `suggest_mapping`, `suggest_renames`, `template_markdown`,
`template_update_report`, `to_dot`, `tps_bytes`, `twbx_extract_files`, `twbx_list`, `update_from_answers`,
`validate_relationships`, `validate_workbook`, `workbook_markdown`, `zone_kind`

### Private

Anything not in `__all__`: names starting with an underscore, and every submodule (`py_tbparse.cli`,
`py_tbparse.webgui`, `py_tbparse.export` and so on) even when it can be imported. The workbook export
service behind the GUI's Export page is internal (the CLI does not offer it yet), so it is not listed here and may change at any time. So is `py_tbparse.live`, the Metadata API client behind `py-tbparse lineage WORKBOOK --live`: it is the only module that can open a network connection, nothing imports it except that command, and it is documented in [live-lookup.md](live-lookup.md), not here.

### Deprecation

When a Stable or Provisional name is going to change or go away, it keeps working for at least one minor version
and raises a `DeprecationWarning` that names the replacement, when that is feasible. If it is not (for example a
changed return shape), the release notes say so. Breaking changes to the Stable core are announced the same way
and wait for a 1.0 or a minor release that lists them under breaking changes.

## Read a workbook

The class and its tables. More: [cli.md](cli.md) (the same tables on the command line).

- `TwbParser`: parse a `.twb` or `.twbx`; `wb.get_datasources()`, `wb.get_fields()`, `wb.get_calculated_fields()`, `wb.get_parameters()`, `wb.get_dashboards()`, `wb.get_overview()` and the other `wb.get_*` methods return one table each.
- `extract_datasource_details`: the datasource details as a dict.
- `extract_named_connections`: the named connections.
- `extract_parameters`: the parameters.
- `extract_columns_with_table_source`: columns together with the table they come from.
- `extract_raw_fields`: the raw (physical) fields.
- `extract_calculated_fields`: the calculated fields, optionally with parameters.
- `extract_custom_sql`: custom SQL relations.
- `extract_initial_sql`: initial SQL.
- `extract_published_refs`: references to published datasources.
- `extract_relations`: the relations (tables, joins) of every datasource.
- `field_usage`: for every field, which worksheets, dashboards and calculations use it, and for a physical field the source `table` it comes from (empty for calculations, groups, parameters and whenever the workbook names no single table).
- `field_usage_summary`: one row per (datasource, table) with `affected`, `fields`, `used_fields`, `unused_fields`, `sheets` and `calculations` (`affected` comes first so it stays in view; it is the distinct sheets plus distinct calculations that use any field of the table, summed; blind to dashboard actions, parameter lists, published datasources and other workbooks).
- `workbook_markdown`: the data dictionary of a workbook as a Markdown string ([audit.md](audit.md)).

## Joins, relationships and the graph

- `extract_joins`: the joins.
- `extract_relationships`: the relationships (Tableau 2020.2 and later). It also has `cardinality`, `left_cardinality`, `right_cardinality`, `left_referential_integrity` and `right_referential_integrity`. `cardinality` reads left-to-right as `<left>-to-<right>`, each side `one`, `many` or `unknown`: `one-to-one`, `one-to-many`, `many-to-one`, `many-to-many`; with one side missing it is `unknown-to-one` or `one-to-unknown` (and so on), and empty when both sides are missing. `left_cardinality` and `right_cardinality` hold `one`, `many` or empty (never `unknown`); a value other than true/false is passed through as text. `left_referential_integrity` and `right_referential_integrity` hold the end point's `guaranteed-value` as written (`true`), or empty. These readings are inferred from the attribute names `unique-key` (true = `one`, false = `many`) and `guaranteed-value`; the workbook was never opened in Tableau to confirm them. An absent attribute may mean Tableau's default rather than `unknown`. The `is-db-set-*` flags are ignored. In the 200 workbooks scanned, 70 relationships were found and only the value `true` was seen; `false` was never observed.
- `infer_implicit_relationships`: guess relationships from matching field names.
- `validate_relationships`: check the relationships; returns a dict, `strict=True` raises.
- `to_dot`: the join and relationship graph as Graphviz DOT text.
- `graph_data`: the same graph as plain data for a drawing front end.

## Dashboards and scaffolds

A scaffold is the layout of one dashboard, kept as JSON so another workbook can get a new dashboard laid out the same way ([scaffolds.md](scaffolds.md)).

- `list_dashboards`: the dashboard names.
- `dashboard_sheets`: the worksheets on each dashboard (or on one).
- `zone_kind`: what a dashboard `<zone>` is (`sheet`, `filter`, `text`, ...).
- `integrity_check`: reference checks on dashboards; an empty list means nothing was found.
- `make_scaffold`: the scaffold of one dashboard, as a dict.
- `save_scaffold`: write a scaffold as JSON.
- `load_scaffold`: read a scaffold back.
- `apply_scaffold`: write a copy of a workbook with a new dashboard laid out like a scaffold.
- `ScaffoldError`: a dashboard cannot be a scaffold, or a scaffold cannot be applied.

## Check a workbook

Rules, findings and CI output. More: [audit.md](audit.md), [ci.md](ci.md).

- `audit`: run the workbook audit rules (A001 to A011); returns findings.
- `validate_workbook`: dangling references in a workbook; one row per finding.
- `run_rules`: run the rules of one scope on a subject; the engine behind `audit` and `check_template`.
- `format_findings`: render findings as `table`, `csv`, `json`, `junit`, `sarif` or `github`.

## Compare workbooks

More: [diff-xml.md](diff-xml.md).

- `diff_tables`: row diff of two tables of the same shape.
- `diff_workbooks`: diff one named table between two parsed workbooks. `dashboard=NAME` raises `InputError` when no dashboard of that name is in either workbook.
- `scan_folder`: run one table over every workbook in a folder.
- `normalised_diff`: unified diff of two workbooks' XML after canonicalisation; empty when nothing really differs.
- `twbx_list`: the members of a `.twbx` archive.
- `twbx_extract_files`: pull chosen files out of a `.twbx`.
- `extract_twb_from_twbx`: pull the `.twb` out of a `.twbx`.

## Rename fields

Suggest clean names, edit them, write a renamed copy. More: [renaming.md](renaming.md).

- `normalize_name`: tidy one name (`style="title"` and others).
- `suggest_field_renames`: a clean name for every field, optionally against a reference schema.
- `suggest_renames`: the same for sheets, dashboards and other objects too.
- `compare_field_schemas`: which fields have no counterpart across a datasource switch.
- `load_rename_mapping`: read an edited rename table (CSV path or frame) back in.
- `apply_field_renames`: write a new workbook with the renames applied.

## Templates and new data

Make a reusable `.twbx` template from a finished workbook and fill it with new data. More: [templates.md](templates.md).

- `Template`: a loaded template (`.manifest`, `.parser`, `.path`).
- `TemplateError`: the template cannot be made or applied as asked.
- `make_template`: save a template made from a workbook; returns its path (a `str`). `style=` (with `style_scopes`, `style_force`, `style_on_clash`, `style_palettes`) writes a style into the template's workbook once and adds a `style` provenance entry to the manifest.
- `load_template`: open a template; returns a `Template`.
- `read_data`: describe new data (CSV, Excel sheet, database target file or another workbook).
- `read_many`: read a folder, glob or list of files as one source.
- `suggest_mapping`: pair the template's fields with the new data's columns.
- `load_mapping`: read an edited mapping back in.
- `load_answers`: answers for `apply_template` from a dict, an answers file or a workbook made from a template.
- `resolve_apply`: what `apply_template` would do, without writing.
- `broken_sheets`: required fields with no column, and the sheets that need them.
- `check_data`: what about the new data may mislead, without blocking anything.
- `explain`: what an apply changes besides the connection.
- `apply_template`: make the new workbook; returns its path. `style=` (and the same four `style_*` options) writes a style onto the output last and fills `report["style"]`; `StyleClashError` (exit 5) under `style_on_clash="fail"`, `StyleUsageError` (2) for `style_force` with `"fail"`.
- `apply_template_folder`: one workbook per data file in a folder; returns a summary table. `style=` (same options) is read once and written onto every output; the table then has `style_added`, `style_kept`, `style_forced` and `style_unwritten`.
- `check_template`: lint a template; returns findings.
- `check_drift`: compare a set of data files (say, monthly ones) with a template or saved answers.
- `diff_template_revisions`: what changed between two revisions of a template.
- `template_update_report`: what a newer template revision would change for a workbook made from an older one. It takes the same `style*` and `no_style` arguments and adds rows of kind `style` (`style-added`, `style-removed`, `style-changed`, `style-reapplied`; impact `auto-carry`, `re-applied` or `needs-style`).
- `update_from_answers`: apply the newer revision to such a workbook. `style=`, `style_scopes=`, `style_force=`, `style_on_clash=`, `style_palettes=` write a style last (replacing a stored one); with none, a style stored with the old workbook (its values are in the answers) is applied again with the scopes, force and clash policy it was applied with; `no_style=True` skips it for the run; `plan_only=True` returns None and leaves the style plan in `report["style_plan"]`. `report["style"]` is that of `apply_template` plus `source` (`given` or `stored`) and `report["style_notes"]` says what was decided. `TemplateError` for a stored style that does not match its sha256 or is not valid (pass `style` or `no_style`), `StyleUsageError` for a style option without `style` or `style` with `no_style`, `StyleClashError` for a `fail` row.
- `template_markdown`: a documentation page for a template, as Markdown.

## Clean up and share

More: [prune.md](prune.md), [slice.md](slice.md), [sanitize.md](sanitize.md). All three are dry runs unless you give an output path.

- `prune`: remove unused calculations, parameters (and optionally sheets and datasources).
- `prune_doc`: the same on an lxml document, in place.
- `PruneError`: pruning cannot be done as asked.
- `slice_workbook`: keep the named dashboards and what they need, remove the rest.
- `slice_doc`: the same on an lxml document, in place.
- `SliceError`: slicing cannot be done as asked.
- `sanitize`: write a share-safe copy (connection details, SQL, extracts, comments and more removed).
- `SanitizeError`: the workbook cannot be sanitized as asked.
- `PyTbparseError`: the common base of the library's own exception classes (`SliceError`, `ScaffoldError`, `SanitizeError`, `SheetCopyError`, `StyleError`, `TemplateError`, `LibraryError`, `PruneError`, `PackageTooLargeError`); the categories that set the exit code are listed below and live in `py_tbparse/errors.py`. It is a `ValueError`, so `except ValueError` keeps working. Plain `ValueError` and `FileExistsError` raised elsewhere (for example a bad `table` name or a refused overwrite) are not instances of it, so catch those separately. Messages are unchanged. Four checks that used to raise a plain `ValueError` now raise `UsageError` (a `ValueError` subclass, same messages, so `except ValueError` still catches them): registering a rule id twice and running a scope that has no rules in `findings.py`, and the heading level and table row width in `docgen.py`. From the command line they now exit 2 instead of 3, and the GUI answers 400 instead of 500 for them.
- `UsageError`: a `PyTbparseError` for a bad argument value known without opening a file; exit code 2.
- `InputError`: a `PyTbparseError` for a file, or a name in it, that cannot be used; exit code 4.
- `RefusedError`: a `PyTbparseError` for something declined on purpose, nothing written; exit code 5.
- `OutputRefusedError`: a `RefusedError` that is also a `FileExistsError`, for an output that exists or is an input; exit code 5.
- `IntegrityError`: a `PyTbparseError` for a result that has, or would have, broken references; exit code 6.
- `ExitCode`: the `IntEnum` of the exit codes (`OK` 0, `FINDING` 1, `USAGE` 2, `CRASH` 3, `BAD_INPUT` 4, `REFUSED` 5, `INTEGRITY` 6, `PARTIAL` 7).
- `exit_code_for`: the exit code the command line gives for an exception (see `py_tbparse/errors.py` for the order).

The library's own error classes carry these exit codes, and the command line gives the code `exit_code_for` returns for the exception (see docs/cli.md).

## Calculation libraries

Move calculated fields and parameters between workbooks. More: [libraries.md](libraries.md).

- `export_library`: collect the calculations and parameters of one datasource into a library dict.
- `save_library`: write a library as `*.library.json`.
- `load_library`: read a library back.
- `library_table`: one row per entry and per item it needs.
- `plan_import`: what `import_library` would do, one row per item. `on_clash` defaults to `"fail"`.
- `build_imported_workbook`: the bytes of a workbook copy with the library added. `on_clash` defaults to `"fail"`.
- `import_library`: write a copy of the workbook with the library added; returns the path. `on_clash` defaults to `"fail"`.
- `LibraryError`: the library cannot be made, read or applied as asked.

## Colour palettes

Read, check and copy custom colour palettes (`Preferences.tps`, workbooks, style files). More: [styles.md](styles.md).

- `read_palettes`: the usable palettes of a workbook, `.tps` or style file (`include_inline=True` adds the colour ramps inside a workbook's sheets, with generated names).
- `palettes_table`: one row per palette found (`include_inline=True` adds the columns `origin`, `sheet`, `field`).
- `palette_records`: every palette, valid or not, with a status (`include_inline=True` as above).
- `inline_ramps`: the colour ramps inside the sheets of a workbook, with their generated name, sheet, field and the encoding settings a palette cannot hold.
- `palette_problems`: the check lines for palette records.
- `palettes_from_bytes`: palette records from uploaded file bytes.
- `make_style`: a style dict holding palettes and, optionally, `fonts`, `workbook_rules`, `dashboard` and `sheet_defaults` (version 2 when any of them is filled, else version 1).
- `extract_style`: the name-free fonts, workbook style rules and dashboard zone styles by role of a workbook, as a style dict (reads only; `scopes=(..., "sheets")` also reads the name-free sheet formats into `sheet_defaults`).
- `format_table`: one row per format found in a workbook, style dict or style file.
- `style_from_bytes`: the checked style dict from uploaded `*.style.json` bytes (a `.tps` is refused: palettes only).
- `style_warnings`: things worth a look in a style, for example a font that may not exist on the target machine.
- `plan_style`: what applying a style's fonts and formatting to a workbook would do, one row per format (add, same, skip, force, unsupported); writes nothing.
- `build_styled`: the bytes of a copy of a workbook with the style's workbook-level fonts and rules written on it; a format the target already has is kept unless `force`.
- `apply_style`: write that copy as a new file (`<name>_styled.<ext>` by default); returns the path.
- `save_style`: write a style dict as JSON.
- `load_style`: read and check a style file (version 1 or 2).
- `check_style_file`: problems in a `.tps` or style file; empty means none found.
- `tps_bytes`: a fresh `Preferences.tps` as bytes.
- `plan_palette_import`: what importing palettes into a target would do.
- `build_with_palettes`: the bytes of a copy of the target with the palettes added.
- `import_palettes`: write that copy; returns the path.
- `export_palettes`: merge the palettes of several sources into one file (`include_inline=True` adds the sheets' colour ramps; `report["inline"]` counts them).
- `build_export`: the same, as bytes.
- `StyleError`: a palette, style file or import cannot be read or done as asked.

## Examples

Each block runs from the repository root against `docs/demo/coffee-shop.twb` (a made-up workbook) or a file in `tests/fixtures/`. `tests/test_api_doc.py` runs them.

Read the tables and check the workbook:

```python
from py_tbparse import TwbParser, audit, field_usage, validate_workbook

wb = TwbParser("docs/demo/coffee-shop.twb")
print(wb.get_datasources())
print(wb.get_calculated_fields()[["name", "formula"]])
print(wb.get_dashboards())
print(field_usage(wb).head())
print(audit(wb)[["rule", "severity"]])        # findings: rule id, severity, ...
print(validate_workbook(wb))                  # dangling references
```

Make a template and lint it (`make_template` returns the output path as a string, not a `Template`):

```python
import os, tempfile
from py_tbparse import make_template, load_template, check_template

out = tempfile.mkdtemp()
path = make_template("docs/demo/coffee-shop.twb", os.path.join(out, "coffee.template.twbx"))
template = load_template(path)
print(template.manifest["name"], check_template(template)["rule"].tolist())
```

Fill a template with a CSV (the coffee template needs no input columns, so the mapping is empty here; `docs/templates.md` has a case with real fields):

```python
import os, tempfile
from py_tbparse import apply_template, load_template, make_template, read_data, suggest_mapping

out = tempfile.mkdtemp()
template = load_template(make_template("docs/demo/coffee-shop.twb", os.path.join(out, "t.twbx")))
csv = os.path.join(out, "orders.csv")
with open(csv, "w") as fh:
    fh.write("order_id,sales_usd\n1,12.5\n")
data = read_data(csv)
mapping = suggest_mapping(template, data)
print(apply_template(template, data, mapping, output_path=os.path.join(out, "new.twbx")))
```

Dry-run a prune, write a share-safe copy and round-trip a library:

```python
import os, tempfile
from py_tbparse import TwbParser, export_library, library_table, load_library, prune, sanitize, save_library

out = tempfile.mkdtemp()
print(prune("docs/demo/coffee-shop.twb")["counts"])          # nothing is written
print(sanitize("docs/demo/coffee-shop.twb", os.path.join(out, "safe.twb")))

lib = export_library(TwbParser("tests/fixtures/test_for_wenjie.twb"))
path = save_library(lib, os.path.join(out, "wenjie.library.json"))
print(library_table(load_library(path)))
```
