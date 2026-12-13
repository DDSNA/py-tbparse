# Command line

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse).

```bash
py-tbparse workbook.twb                        # overview
py-tbparse workbook.twb tables                 # list the tables
py-tbparse workbook.twb calculated-fields
py-tbparse workbook.twb fields --format csv -o fields.csv
py-tbparse workbook.twbx dashboard-sheets --dashboard "Sales Overview"
py-tbparse workbook.twb validate               # exit code 6 if a relationship is broken (4 if it cannot load the workbook)
py-tbparse workbook.twb graph > model.dot      # --include-inferred adds the guessed links
py-tbparse diff old.twb new.twb datasources
py-tbparse diff-xml old.twb new.twb           # unified diff of the XML, formatting noise removed; exit 1 if different
py-tbparse batch ./workbooks datasources
py-tbparse rename new.twb --reference old.twb --only-changed   # suggested clean field names
py-tbparse rename new.twb -r old.twb --datasource federated.abc123 --write-workbook   # and save new_renamed.twb
py-tbparse rename new.twb --acronyms ROI,CPC --acronyms vat   # keep these words in capitals (added to id, url, sku, ...)
py-tbparse rename report.twb --all --write-workbook       # sheets, dashboards, datasources, ... too
py-tbparse template make sales.twbx                        # see templates.md
py-tbparse template apply sales.template.twbx --data q3.csv --write
py-tbparse template check sales.template.twbx --fail-on warning   # lint a template; exit 1 on a finding at that level
py-tbparse template make sales.twbx --with-style brand.style.json    # write a style into the template once; --style-scope, --style-force, --style-on-clash, --style-palettes
py-tbparse template show sales.template.twbx --markdown -o SALES.md   # a documentation page for a template
py-tbparse template apply sales.template.twbx --answers sales_q3.twbx --explain --check   # repeat a run, and see what changes
```

Tables: `overview`, `datasources`, `parameters`, `fields`, `raw-fields`, `calculated-fields`, `joins`, `relations`, `relationships`, `inferred-relationships`, `dashboards`, `dashboard-sheets`, `custom-sql`, `initial-sql`, `published-refs`, `field-usage`, `field-usage-summary`, `missing-references`, `field-renames`, `report-renames`.

The `relationships` table also has `cardinality`, `left_cardinality`, `right_cardinality`, `left_referential_integrity` and `right_referential_integrity`. `cardinality` reads left-to-right as `<left>-to-<right>`, each side `one`, `many` or `unknown`: `one-to-one`, `one-to-many`, `many-to-one`, `many-to-many`; with one side missing it is `unknown-to-one` or `one-to-unknown` (and so on), and empty when both sides are missing. `left_cardinality` and `right_cardinality` hold `one`, `many` or empty (never `unknown`); a value other than true/false is passed through as text. `left_referential_integrity` and `right_referential_integrity` hold the end point's `guaranteed-value` as written (`true`), or empty. These readings are inferred from the attribute names `unique-key` (true = `one`, false = `many`) and `guaranteed-value`; the workbook was never opened in Tableau to confirm them. An absent attribute may mean Tableau's default rather than `unknown`. The `is-db-set-*` flags are ignored. In the 200 workbooks scanned, 70 relationships were found and only the value `true` was seen; `false` was never observed.

`field-usage` has a `table` column: the source table of each physical field, read from the workbook's column metadata (`parent-name`). It is empty for calculated fields, groups and parameters, and wherever the workbook does not name exactly one table (an extract hides its source table behind `Extract`, a field the metadata puts in two tables, a field with no metadata); it is never guessed. `field-usage-summary` has one row per (datasource, table): `affected` (placed first so it stays in view; `sheets` plus `calculations`: what removing the table would touch), `fields`, `used_fields`, `unused_fields`, `sheets` (worksheets that use any field of the table, directly or through calculations), `calculations` (calculations that reference any of its fields, directly or through other calculations). Fields with no known table share one row with an empty `table`. `affected` counts only what the workbook's worksheets and calculations say: a field used only by a dashboard action, a parameter's list, a published datasource or another workbook is not seen, and a calculation name used twice in one datasource counts once. Nothing was compared with Tableau. Example: `py-tbparse tests/fixtures/usage/coffee-shop-tables.twb field-usage-summary`. Like every table, `datasource` is the last column in the CLI and CSV output. **Position-based readers:** the `field-usage` CSV and JSON now begin with the new `table` column (`table,field,caption,...`), so a reader that takes columns by position must adapt; readers by name are unaffected.

`--format` takes `table` (default), `csv` or `json`; `validate`, `audit` and `template check` also take `junit`, `sarif` and `github` for CI (see [ci.md](ci.md)). `graph` always prints Graphviz text. `rename` takes `--reference`, `--datasource`, `--write-workbook [PATH]`, `--style`, `--cutoff`, `--acronyms`, `--only-changed`, `--all`, `--kinds`, `--apply MAPPING.csv`, `--missing`, `--format` and `--output`. `--acronyms` only has an effect with `--style title` (the default) and when suggesting names: with `--style snake|lower|keep`, with `--apply` and with `--missing` it is ignored, and `rename` prints a `warning:` line on stderr (the exit code does not change). An entry with a space (`"foo bar"`) can never match, because names are split into single words first; that also gets a warning. `diff` and `batch` accept the same table names except `graph`, `validate` and `tables`. `diff --dashboard NAME` exits 4 with a message that lists the dashboards that exist (at most 10) when NAME is in neither workbook; a dashboard in only one of them is a real difference and exits 0 as before (**breaking in 0.6.0:** an unknown name used to exit 0).

`py-tbparse diff-xml A B [-U N] [-o FILE]` compares the XML of two `.twb`/`.twbx` files (the workbook member of a `.twbx`) and exits 0 (no differences), 1 (differences) 2 (usage error), 4 (unreadable file) or 5 (`-o` exists or names an input). See [diff-xml.md](diff-xml.md) and [Exit codes](#exit-codes).

`-o FILE` never replaces anything. The commands that write a report or a page with `-o` (the table commands, `graph`, `validate`, `diff`, `diff-xml`, `batch`, `audit`, `docs`/`dictionary`, `rename`, `template show --markdown` and `library export`) create the file exclusively: when `FILE` exists the command prints `error: FILE already exists; move or delete it first`, exits 5 with a refusal and leaves the file as it was. `-o` naming an input workbook gets its own refusal, also when it is reached by another path (it is compared with `samefile`). A missing folder or a folder without write permission gives `error: <reason>: FILE` and exit 4. A write that fails half way (disk full) exits 3 and removes the file it had just created. There is no `--overwrite` for these (`library export` keeps its own, which still never replaces the workbook it exports from; `scaffold make` likewise). **Breaking (0.6.0):** before this, `py-tbparse demo.twb fields -f csv -o demo.twb` overwrote the workbook with CSV and `-o existing.csv` replaced the old file silently; a script that relied on that now fails and must delete the file first. In Python, `save_library()` raises `OutputRefusedError` (a `FileExistsError`) instead of a bare `FileExistsError`.

## Exit codes

This table is the one place that lists every exit code, per command. 0.6.0 moves every command to one scheme (0 ok, 1 finding, 2 usage, 3 crash, 4 bad input, 5 refused, 6 integrity, 7 partial). Released versions up to 0.5.x use the old table. The per-command pages say the same as this table or link here. [ci.md](ci.md) has the CI view of `validate`, `audit` and `template check`.

| Command | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `WORKBOOK [TABLE]` (every table, `tables`, `graph`) | printed | not used | usage error (unknown table, a CI format on a table other than `validate`, bad option) | an unexpected error (traceback on stderr; a bug) | workbook not found or unreadable (malformed `.twb`/`.twbx`, not a zip, unsupported file type), or `-o` cannot be written (missing folder, no permission) | `-o` exists or is the workbook itself | not used | not used |
| `WORKBOOK validate` (any `--format`, also `junit`, `sarif`, `github`) | all relationships resolve | not used | usage error | an unexpected error (traceback on stderr; a bug) | workbook cannot be loaded, or `-o` cannot be written | `-o` exists or is the workbook itself | a relationship refers to a table or field the workbook lacks | not used |
| `diff A B` | printed (also when the two differ) | not used | usage error | an unexpected error (traceback on stderr; a bug) | a workbook not found or unreadable, or `-o` cannot be written | `-o` exists or is one of the workbooks | not used | not used |
| `diff-xml A B` | no differences | differences | usage error | an unexpected error (traceback on stderr; a bug) | a file cannot be read, or `-o` cannot be written (missing folder, no permission) | `-o` exists or is one of the inputs (nothing is written) | not used | not used |
| `batch DIR` | printed | not used | usage error | an unexpected error (traceback on stderr; a bug) | `DIR` is not a directory, or `-o` cannot be written | `-o` exists | not used | not used |
| `rename WORKBOOK` (also `--missing`, `--apply`, `--write-workbook`) | done | not used | usage error (`--missing` without `--reference`, `--missing` with `--apply`, `--cutoff` outside 0..1) | an unexpected error (traceback on stderr; a bug) | workbook, reference or mapping unreadable or invalid; or the table output `-o` cannot be written (missing folder, no permission) | `--write-workbook` output exists or is an input (a wrong extension there is 2; the table file given with `-o` is still written when `--write-workbook` is refused); or the table output `-o` exists or is the workbook | not used | not used |
| `audit WORKBOOK` | no finding at `--fail-on` (default `error`) | a finding at or above `--fail-on` | bad `--only`/`--skip`, or usage error | a rule crashed (whatever `--fail-on` says; traceback on stderr), or an unexpected error | workbook cannot be read, or `-o` cannot be written (missing folder, no permission) | `-o` exists or is the workbook | not used | not used |
| `template check TEMPLATE` | no finding at `--fail-on` | a finding at or above `--fail-on` | bad `--only`/`--skip`, or usage error | a rule crashed, or an unexpected error | template cannot be read (not a `.twbx` template, malformed manifest) | not used | not used | not used |
| `template drift TEMPLATE FILES` | no finding at `--fail-on` | a finding at or above `--fail-on` | bad `--only`/`--skip`, or usage error | a rule crashed, or an unexpected error | template, answers or data files cannot be read, no file matches, or more files than `--max-files` | `--save-answers` file exists | not used | not used |
| `template make`, `show`, `targets`, `target-make`, `update`, `apply` (dry run or `--write`) | done (a dry run, and `update` without `--write`, always 0; kept formats under `--with-style`/`--style` are not an error) | a dry run of `apply --style` that finds a format that would fail under `--style-on-clash fail` | usage error (a malformed `--param`/`--token`/`--column`, `--output` without `--markdown`, `--table` missing; `--style-force` with `--style-on-clash fail`, a `--style-*` option without `--with-style`/`--style`, an unknown `--style-scope`) | an unexpected error (traceback on stderr; a bug) | invalid input: `TemplateError` and other `ValueError`, missing file, bad zip or JSON, a style file that is missing, invalid or a `.tps` | `--output` exists, or is an input (including the template itself); `apply --style --write` with a format that would fail under `--style-on-clash fail` (nothing is written); a style palette whose name clashes with other colours | not used | `apply --style --write` succeeded, but some style rows had no target or were unsupported |
| `template apply-folder TEMPLATE DIR` | every file written | not used | usage error (also the `--style-*` mistakes above) | an unexpected error (traceback on stderr; a bug) | an error before the run: template unreadable, folder missing | the summary file exists (nothing is written) | not used | some file was skipped or failed (also when none was written, or a file's style plan had a fail row under `--style-on-clash fail`) |
| `library export`, `show` | done | not used | usage error | an unexpected error (traceback on stderr; a bug) | any error | output exists | not used | not used |
| `library import` | done, or a dry run with nothing that cannot be imported | a dry run with a clash under `--on-clash fail` or entries that cannot be imported | usage error | an unexpected error (traceback on stderr; a bug) | any other error | `--on-clash fail` meets a clash; output exists | not used | with `--write`: some entry failed or was skipped as a dependent; the others are written |
| `style show`, `extract` | done | not used | usage error, or a wrong output suffix | an unexpected error (traceback on stderr; a bug) | any error | output exists | not used | not used |
| `style check FILE` | no problem (warnings do not count) | a problem found in a readable file | usage error, or the file is not a `.tps` or `.style.json` | an unexpected error (traceback on stderr; a bug) | the file is missing, or is not JSON or XML | not used | not used | not used |
| `style export`, `import` | done | a dry run of `import` where a palette name clashes under `--on-clash fail` (nothing is written) | usage error | an unexpected error (traceback on stderr; a bug) | any other error | output exists; `--on-clash fail` meets a clash with `--write` | not used | some palette was invalid; the others are written |
| `style apply` (workbook, dashboard and, with `--scope sheets`, sheet formats) | done (a plan only, or a file written; kept formats are not an error) | not used | usage error | an unexpected error (traceback on stderr; a bug) | any error | output exists; a format that would be kept under `--on-clash fail` (also in the plan) | not used | something had no target (for example a dashboard without a title zone), but the rest was written |
| `scaffold make`, `show`, `apply` | done | not used | usage error | an unexpected error (traceback on stderr; a bug) | any other error: workbook, scaffold or dashboard unreadable or unknown, sheets that do not fit | output exists (without `--overwrite`) | not used | not used |
| `sanitize IN OUT` | written | not used | unknown `--keep`, bad extension, or usage error | an unexpected error (traceback on stderr; a bug) | input unreadable | `OUT` exists without `--overwrite`, or is `IN` | not used | not used |
| `prune WORKBOOK` (dry run or `--write -o OUT`) | done | not used | bad extension, or usage error | an unexpected error (traceback on stderr; a bug) | workbook unreadable | output exists without `--overwrite`, or is the input | not used | not used |
| `slice WORKBOOK` (dry run or `--write -o OUT`) | done | not used | usage error | an unexpected error (traceback on stderr; a bug) | workbook unreadable, unknown dashboard | `--strict` would drop something, no worksheet in the selection, or output refused (exists, or is the input) | the result has new integrity problems (with `--write` nothing is written; a dry run says so too) | not used |
| `sheet copy SRC --to TARGET` | done, or a dry run with nothing refused | a dry run with a refused sheet (a dry run is 0 if clean, 1 if it found what `--write` would refuse) | usage error | an unexpected error (traceback on stderr; a bug) | unreadable file, sheet not found in the source | clash under `--on-clash fail`, `--strict` refusal, nothing copyable, output refused (nothing written) | not used | some sheet was refused; the others are copied (written with `--write`); a dry run with a refused sheet returns 1 |
| `dashboard copy SRC --to TARGET` | done, or a dry run with nothing refused | a dry run with a refused dashboard (a dry run is 0 if clean, 1 if it found what `--write` would refuse) | usage error | an unexpected error (traceback on stderr; a bug) | unreadable file, dashboard not found in the source | as for `sheet copy` | not used | some dashboard was refused; the others are copied; a dry run with a refused dashboard returns 1 |
| `docs WORKBOOK`, `dictionary WORKBOOK` | written or printed | not used | usage error | an unexpected error (traceback on stderr; a bug) | workbook cannot be read, or `-o` cannot be written | `-o` exists or is the workbook itself | not used | not used |
| `python -m py_tbparse.precommit audit\|validate\|template-check FILE...` | every file gave 0 | a file gave 1 and none gave a code that comes before 1 in the precedence | a usage error, or an unknown hook command (a 3 still wins) | a file crashed (3 wins over every other code) | a file gave 4 (`validate` could not load it, `audit` could not read it) and none gave 3 or 2 | a file gave 5 (`audit` or `validate` with an `-o` that exists) and none gave 3, 2 or 4 | a file gave 6 (`validate`) and none gave 3, 2, 4 or 5 | not used by these commands (a 7 would be reported if one came) |

What the codes mean, across the table:

- **Several files at once:** the pre-commit wrapper runs the command for each file and returns the code that comes first in the precedence 3, 2, 4, 5, 6, 7, 1, 0, not the numeric maximum. Before 0.6.0 a run with a 4 and a 5 gave 5; it now gives 4.
- **Library checks:** four checks in `findings.py` and `docgen.py` (a rule id registered twice, a scope with no rules, a heading level, a table row width) used to raise a plain `ValueError` and now raise `UsageError`, so the command line exits 2 instead of 3 and the GUI answers 400 instead of 500; messages are unchanged and `except ValueError` still catches them.
- **0** is success everywhere. It also means "not a finding" for `audit`, `template check` and `template drift` below `--fail-on`, and `--fail-on never` makes it the answer to any finding.
- **1** means a verdict that is not clean: `style check` problems, a dry run that finds what `--write` would refuse and then exit 5 (`sheet copy`, `dashboard copy`, `library import`, `style import`, `style apply`: a clash, a `--strict` refusal, nothing copyable, entries that cannot be imported, a format that would be kept), a finding at `--fail-on` (`audit`, `template check`, `template drift`), and "the two files differ" (`diff-xml`).
- **2** means a usage error, in every command: an unknown option, a missing argument, a bad choice, the `ap.error` checks (such as `-o` without `--write`), a wrong output extension, a malformed `--param`/`--token`/`--column`, an unknown rule id, an unknown `sanitize --keep`, `rename --cutoff` outside 0..1. Nothing else uses 2.
- **3** is an unexpected error, a bug in py-tbparse: `internal error:` and the traceback on stderr. `audit`, `template check` and `template drift` also use it when a rule crashed.
- An error nobody expected exits 3 with `internal error:` and the traceback on stderr, in every command.
- **4** is input that cannot be used (a workbook that is missing or unreadable, an `-o` that cannot be written), **5** is a refusal (the `-o` file exists or is the input), **6** is a result with broken references and **7** a partial result. The plain table commands, `validate`'s load step, `diff`, `batch` and `docs`/`dictionary` use 4 and 5 now; `sanitize`, `prune`, `slice`, `rename` and `scaffold` use 4 and 5 too, and `slice` uses 6 for new integrity problems; `sheet copy`, `dashboard copy`, `library`, `style` and `template` (other than `check` and `drift`) use 4 and 5 too, and 7 for a partial result (also `template apply-folder`). A closed pipe (`| head`) does not change the result: py-tbparse drops the output it can no longer deliver, finishes the command and exits with its own code (1 for findings, 5 for a refusal, 3 for a crash, 0 only when the result is 0), with nothing extra on stderr and no traceback. This holds when stderr shares the pipe (`cmd 2>&1 | head`) too: a failed write to stderr also drops the rest of stderr, so the exit code is the command's own and not 120 from the flush at shutdown. After a closed pipe, file descriptors 1 and 2 stay pointed at the null device for the rest of the process. Before 0.6.0 (and in the 0.6.0 release candidates) it exited 0 whatever the result, so `py-tbparse audit wb.twb | head -1` under `set -o pipefail` looked green with findings. Every command now runs to its result after the pipe closes, (the rule is in `main`, so it holds for every command, and a long command takes as long as without the pipe). The few lines the command writes to stderr (the `audit` summary, for example) are still written. Only a `BrokenPipeError` raised somewhere other than the standard output (none is known) still exits 0. Ctrl-C exits 130.
- `--help` exits 0. An argparse usage error (an unknown option, a missing argument, a bad choice, and the `ap.error` checks such as `-o` without `--write`) exits 2 in every command, including those whose own errors use 1.

Not verified in Tableau Desktop; the codes were read from `py_tbparse/cli.py` and the modules it calls, and the failure paths were run on the test fixtures. The scheme (issue #127) is decided and the codes in `py_tbparse/errors.py` are the source of truth; `tests/test_exit_table_docs.py` fails when this page and that module disagree. `tests/test_exit_codes.py` runs one case per row and checks that the code is listed here.

## Templates

`py-tbparse template` has nine subcommands: `make`, `show`, `check`, `drift`, `targets`, `target-make`, `update`, `apply-folder` and `apply`. What a template is, mapping, answers, tokens, databases and the check rules are explained in [templates.md](templates.md). `py-tbparse template SUBCOMMAND --help` lists every option.

```bash
py-tbparse template make sales.twbx --token customer="Your company"   # --token NAME=DEFAULT; also --name, --description, --keep-data, -o
py-tbparse template show sales.template.twbx --markdown -o SALES.md   # --format table|csv|json without --markdown
py-tbparse template check sales.template.twbx --fail-on warning       # --format, --only T001,T003, --skip T008
py-tbparse template targets                                           # the database classes a target file can use
py-tbparse template target-make --class postgres --server db.example.com --dbname sales \
    --schema public --schema-file orders.sql -o orders.target.json    # or repeat --column NAME:TYPE
py-tbparse template apply sales.template.twbx --data q3.csv --mapping-out map.csv    # print the suggestion, save it to edit
py-tbparse template apply sales.template.twbx --data q3.csv --mapping map.csv -p "Top N=10" --token customer=ACME --write
py-tbparse template apply sales.template.twbx --data q3.xlsx --sheet Sales --write   # --sheet: a name or an index from 0
py-tbparse template apply sales.template.twbx --answers sales_q3.twbx --profile prod --write   # saved answers and a profile
py-tbparse template apply sales.template.twbx --data q3.csv --style brand.style.json   # the plan only; add --write to write it onto the output
py-tbparse template update sales.v2.template.twbx sales_q3.twbx --write              # bring a workbook up to a newer revision; a style stored with it is applied again
py-tbparse template update sales.v2.template.twbx sales_q3.twbx --style new.style.json --write   # or another style; --no-style skips the stored one
py-tbparse template apply-folder sales.template.twbx customers/ -o out/ --inputs customers.csv --min-mapped 0.9
py-tbparse template drift sales.template.twbx 'data/sales_*.csv' --fail-on warning   # do the monthly files still fit? --answers, --sheet, --save-answers, --format
```

Notes from `--help`:

- `template apply` writes nothing without `--write`. `--explain`, `--xml-diff`, `--check` and `--deep` add reports about what the apply changes, the normalised XML diff of the template and the output (see [diff-xml.md](diff-xml.md); the workbook is built in a temporary folder), and the new data. `--datasource` and `--data-datasource` pick one datasource when there are several, `--cutoff` sets how close a name must be, `--allow-missing` writes even when a required field has no column, `--format` takes `table`, `csv` or `json`.
- Styles in templates: `template make --with-style STYLE` writes the style's formatting into the template's own workbook copy, once. `template apply --style STYLE` (and `apply-folder --style STYLE`) writes it onto each output after the data, tokens and parameters. `STYLE` is a `.style.json` or a `.twb`/`.twbx` whose formatting is extracted (a `.tps` has none and is refused). The rule is that of `style apply`: a format the workbook already has is kept, even Tableau's own defaults, unless `--style-force`; `--style-on-clash fail` stops instead (nothing is written; a dry run exits 1). `--style-scope` takes `workbook,dashboards,sheets,titles` (default the first two; `titles` is opt-in and copies title fonts, never text); `--style-palettes` also adds the style's palettes. There is no per-dashboard or per-sheet narrowing here: use `style apply`. The values of the style are stored in the template's manifest and in the output's answers (format version 3, which py-tbparse 0.6.1 and earlier refuse; without a style the files stay version 2). Without `--write`, `template apply --style` prints the style plan after the mapping. With `apply-folder`, `summary.csv` gets `style_added`, `style_kept`, `style_forced` and `style_unwritten`. `template update` applies a stored style again unless `--no-style`, or the one given with `--style`. Nothing written this way has been opened in Tableau by py-tbparse; see [templates.md](templates.md#carry-a-style).
- `--experimental` (on `apply`, `update`, `apply-folder` and `target-make`) allows a connection class that was never checked against a workbook Tableau wrote; see `template targets`.
- `template update` takes `--old` (the revision the workbook was made from, when its answers do not keep it), `--data`, `--sheet`, `--mapping`, `--allow-missing` and `--token`, and the style options `--style STYLE`, `--style-scope`, `--style-force`, `--style-on-clash {skip,fail}`, `--style-palettes` and `--no-style`. A style stored with the old workbook is applied again with the scopes, force and clash policy it was applied with; `--style` replaces it; `--no-style` skips it for this run. Without `--write` it prints the changes and the style plan against the new workbook. Exit codes: 0 ok, 1 a dry run whose plan has a `fail` row, 2 a `--style-*` option without `--style`, `--style` with `--no-style`, or `--style-force` with `--style-on-clash fail`, 4 an unreadable style or a stored style that does not match its sha256 (pass `--style` or `--no-style`), 5 `--write` with a `fail` row (nothing is written) or an output that exists, 7 the workbook was written but some style rows were unsupported or had no target. `style apply --scope titles` exits like the other scopes (7 after `--write` when a sheet or dashboard has no title run to format).
- `template apply-folder` also takes `--pattern`, `--answers`, `--profile`, `--mapping`, `-p`, `--sheet`, `--on-error {skip,stop}`, `--workers` and `--overwrite`. Without `-o` the workbooks and `summary.csv` go to `DIR/out`. It exits 0 when every file was written, 7 when some file was skipped or failed (also with `--on-error stop` after something was written), 4 for an error before the run and 5 when the summary exists.
- `template drift TEMPLATE_OR_ANSWERS GLOB_OR_FOLDER` exits like `template check` (rules D001 to D011, see [templates.md](templates.md)).
- `template check` exits 0 (nothing at `--fail-on`), 1 (a finding at `--fail-on`), 2 (an option is wrong), 3 (a rule crashed) or 4 (the template cannot be read). The other subcommands exit 0, 4 (invalid input, missing file, bad zip or JSON), 5 (output exists or is an input) or 2 (usage error); see [Exit codes](#exit-codes).
- `.xlsx` and `.xlsm` input needs `pip install "py-tbparse[excel]"`.

## Audit and data dictionary

`py-tbparse audit WORKBOOK [--format table|csv|json] [--fail-on error|warning|info|never] [--only A001,A005] [--skip A006] [-o FILE]` lints a workbook (rules A001 to A011). It exits 0, 1 (a finding at `--fail-on`, default error), 2 (bad option), 3 (a rule crashed) or 4 (unreadable workbook; [Exit codes](#exit-codes) lists the other commands). `py-tbparse docs WORKBOOK [-o page.md] [--graph]` (also `dictionary`) writes a Markdown data dictionary. Both only read the workbook; nothing was opened in Tableau. See [audit.md](audit.md).

`py-tbparse prune WORKBOOK [--write -o OUT] [--sheets] [--no-calculations] [--no-parameters] [--overwrite] [--format table|json]` removes the unused calculations and parameters the audit finds (worksheets on no dashboard only with `--sheets`), if nothing that stays refers to them. A dry run unless `--write -o OUT`, which writes a new file and never the input. It exits 0, 2 (usage), 4 (unreadable workbook) or 5 (output refused). See [prune.md](prune.md).

`py-tbparse slice WORKBOOK --dashboards A,B [--write -o OUT] [--strict] [--no-prune] [--overwrite] [--format table|json]` keeps the named dashboards and the worksheets they show, drops everything else (other dashboards and worksheets, their windows, then the calculations, parameters and datasources only they used) and reports the actions it had to drop (`--strict` refuses instead). A dry run unless `--write -o OUT`. An unknown dashboard name fails and lists the valid ones. See [slice.md](slice.md).

## Libraries

`py-tbparse library` has three subcommands: `export`, `show` and `import`. They move calculated fields and parameters between workbooks; [libraries.md](libraries.md) explains the clash handling and what is not covered. The output was never opened in Tableau: check a copy first.

```bash
py-tbparse library export sales.twb -o kpis.library.json --folder KPIs   # also --field NAME (repeatable), --datasource, --no-dependencies, --no-parameters, --name, --description, --overwrite
py-tbparse library show kpis.library.json --markdown                     # without --markdown: a table and the formulas with captions
py-tbparse library import other.twb kpis.library.json                    # the plan only
py-tbparse library import other.twb kpis.library.json --mapping map.csv --on-clash skip --write -o out.twb
```

- `import` writes nothing without `--write`. The output defaults to `<name>_library.<ext>` beside the workbook, keeps the workbook's extension, and never replaces the input (`--overwrite` replaces an existing output only).
- `--on-clash` is `fail` (default), `rename` or `skip`. The default was `rename` before; it is `fail` now so the command line and the Libraries view agree, so an old script that relied on renaming needs `--on-clash rename`. `--mapping` is a CSV with `field` and `mapped_to`.
- Exit codes of `import`: 0, 4 (an error), 5 (`--on-clash fail` meeting a clash, or the output exists), 7 (with `--write`, some entry could not be imported; the others are written), 1 (a dry run that finds a clash or entries that cannot be imported). All commands: [Exit codes](#exit-codes).

## Sheet copy

Exit codes: 0, 4 (unreadable file, sheet not found), 5 (a clash under `fail`, `--strict` with something to drop, nothing copyable, output exists), 7 (with `--write`, some sheet was refused; the others are written), 1 (a dry run that finds what `--write` would refuse). See [sheet-copy.md](sheet-copy.md). Never opened in Tableau.

Exit codes: 0, 4 (unreadable file, dashboard not found), 5 (a clash under `fail`, `--strict` with something to drop, nothing copyable, output exists), 7 (with `--write`, some dashboard was refused; the others are written), 1 (a dry run that finds what `--write` would refuse). See [dashboard-copy.md](dashboard-copy.md). Never opened in Tableau.

## Colour palettes

`py-tbparse style` has six subcommands: `show`, `export`, `import`, `check`, `extract` and `apply`. They move named colour palettes between workbooks, `Preferences.tps` files and `*.style.json` files; [styles.md](styles.md) explains the clash handling. Palettes become selectable in the colour picker; nothing is recoloured. The output was never opened in Tableau: check a copy first.

```bash
py-tbparse style show brand.twb Preferences.tps                  # also --format csv|json
py-tbparse style show brand.twb --include-inline                 # also the colour ramps inside sheets (columns origin, sheet, field)
py-tbparse style export brand.twb -o acme.style.json             # or acme.tps; also --palette NAME (repeatable), --on-clash, --name, --overwrite
py-tbparse style import acme.style.json Preferences.tps          # the plan only
py-tbparse style import brand.twb brand.twb --include-inline     # the plan for adding the workbook's own colour ramps to it as palettes
py-tbparse style import acme.style.json Preferences.tps --on-clash replace --write
py-tbparse style check Preferences_palettes.tps
py-tbparse style extract brand.twb -o brand.style.json           # fonts, workbook rules, dashboard zone styles (and palettes); reads only
py-tbparse style show brand.twb --what formats                   # the formats extract would take; also --what all, --scope
py-tbparse style apply brand.style.json other.twb --scope workbook          # the plan only
py-tbparse style apply brand.style.json other.twb --scope workbook --write  # writes other_styled.twb beside it
py-tbparse style apply brand.style.json other.twb --scope dashboards --dashboard "Weekly Overview"   # narrow to one dashboard (repeatable)
py-tbparse style apply brand.style.json other.twb --scope sheets --sheet "Sheet 1" --write           # sheet formats, opt-in
py-tbparse style apply brand.style.json other.twb --on-clash fail    # exit 1 if a format would be kept; --force replaces instead
```

- `import` writes nothing without `--write`. It always writes a new file (default `<name>_palettes.<ext>` beside the target) and never replaces the input or an existing `Preferences.tps`; there is no in-place option.
- `--on-clash` is `fail` (default), `skip`, `rename` or `replace`.
- `--include-inline` (on `show`, `export` and `import` only; off by default) also reads the colour ramps written inside a workbook's sheets as palettes with generated names (`<workbook stem> <field caption> ramp`). It recolours nothing: the sheets keep their own ramps; `reverse`, steps and centre are not part of a palette and are counted on stderr. `extract`, `check` and `apply` do not take it (exit 2). Exit codes are those of `style export` and `import` in the table. See [styles.md](styles.md#colour-ramps-inside-a-workbook).
- `extract SRC -o OUT.style.json` reads a `.twb` or `.twbx` and writes a new version 2 style file: the workbook-level fonts and style rules (`all`, `worksheet`, `title`, `tooltip`), the dashboards' zone styles summed up by role (`root`, `container`, `sheet`, `title`, most frequent value) and the `dash-title`, `dash-subtitle`, `dash-text` rules, and the sheets' own name-free formats (`header`, `label`, `title`, `worksheet`, `cell`) with `--scope sheets` (opt-in; pane styles and title text runs are never read). Options: `--dashboard NAME`, `--scope workbook,dashboards,sheets` (default `workbook,dashboards`), `--no-palettes`, `--name`, `--overwrite`. It never overwrites an input or an existing output without `--overwrite`. Formats bound to a field, colour encodings and `_.fcp.*` feature flags are not read and are counted on stderr; roles with more than one value are listed as `mixed`. Nothing is invented for a workbook without such formatting.
- `apply STYLE TARGET` prints a plan and writes a new `<name>_styled.<ext>` only with `--write`. It keeps any format the target already has unless `--force`; `--on-clash fail` stops instead; `--force` with `--on-clash fail` is refused. `--scope` is `workbook,dashboards` by default, `sheets` is opt-in; `--dashboard` and `--sheet` take exact names (repeatable). The output is schema-valid, not opened in Tableau.
Exit codes: 0 done (a kept format is not an error); 4 an error; 5 the output exists, or a `fail` row with `--write`; 7 a dashboard or sheet had no target (for example no title zone) but the rest was written; 1 a dry run that shows a `fail` row.
Exit codes: 0, 4 (an error), 5 (output exists, or a clash under `--on-clash fail` with `--write`), 7 (some palette was invalid; the others are written), 1 (`check` found problems, or a dry run of `import` that meets a clash), 2 (a wrong output suffix). All commands: [Exit codes](#exit-codes).

## The GUI command

```bash
py-tbparse-gui workbook.twb                       # opens your browser with it loaded
py-tbparse-gui --no-browser --port 8765           # --host defaults to 127.0.0.1; --port to a free one
py-tbparse-gui --host 0.0.0.0 --allow-network-local   # local mode on the network: refused without the flag, see docs/gui.md
py-tbparse-gui --server-mode --allowed-host tbparse.example.com --trust-proxy   # behind a TLS proxy
```

`--max-sessions` (default 20) and `--session-ttl` (seconds, default 3600) belong to server mode, and each server option has a `PY_TBPARSE_*` environment variable. See [gui.md](gui.md) and [deployment.md](deployment.md).

## Dashboard scaffolds

`py-tbparse scaffold` has three subcommands: `make`, `show` and `apply`. They save the layout of one dashboard as a `*.scaffold.json` file and make a new dashboard from it in a copy of a workbook; [scaffolds.md](scaffolds.md) explains what is kept, what is dropped and listed, and the checks. The output was never opened in Tableau: check a copy first.

```bash
py-tbparse scaffold make sales.twb -d Overview -o overview.scaffold.json    # also --name, --description, --overwrite
py-tbparse scaffold show overview.scaffold.json                             # also --format csv|json
py-tbparse scaffold apply other.twb overview.scaffold.json --name Regional --sheets "Sales,Profit"   # the plan only
py-tbparse scaffold apply other.twb overview.scaffold.json --name Regional --sheet Sales --sheet Profit --write -o out.twb
```

- The source needs a single tiled root; floating layouts and storyboards are refused.
- `apply` writes nothing without `--write`. It always adds a new dashboard, writes a new file (default `<name>_scaffold.<ext>` beside the workbook) and never replaces the input. Every slot needs a sheet unless `--allow-empty` is given.
