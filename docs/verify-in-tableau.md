# Checking py-tbparse output in Tableau

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse).

Short on time? [tableau-check.md](tableau-check.md) is a 30-minute list covering every kind of file the tool writes, made from committed workbooks with one script (`scripts/make_tableau_check_pack.py`). It has not been run yet.

Everything py-tbparse writes (renamed workbooks, templates, templates applied to new data) is checked by tests
against two things, and **never against Tableau itself**:

| Layer | What it proves | Where |
|---|---|---|
| Tableau's schema (the published `twb` XSD, 2026.2) | The structure is one Tableau's own schema allows. It says nothing about whether Tableau opens the file. Real workbooks are older than the schema and already fail it, so only errors the output has and its input did not are counted. | `tests/schema_check.py`, `tests/test_schema.py` |
| Reference checks (`py_tbparse.verify.validate_workbook`) | No worksheet uses a field its datasource lacks, no dashboard or window names a sheet that is gone, no text-file column points at a column the file does not list, types and Tableau's remote-type codes agree. | `py_tbparse/verify.py`, `tests/test_verify.py` |
| **Opening it in Tableau** | Everything else. This page. | you |

Both automated layers run over every workbook in the 200-workbook corpus (`python scripts/fetch_corpus.py`).
They found three real defects so far, all fixed: a template applied to a CSV dropped the object model of
workbooks that write it in the newer, unprefixed form; it gave the table column a new id the worksheets did not
use; and it could put the table column ahead of `<aliases>`. Opening the first pack in Tableau found a fourth that
neither check could see at the time: a worksheet summing `[Number of Records]` errored, because the template left out the
data column of that name and the built-in had no formula; apply now gives it the formula `1`, and
`validate_workbook` reports a `built-in-count` finding for the same state.

## Status

Done once, by the owner, with the default pack (`tests/fixtures/public/filtering.twb`): file 0 and file 1 asked for the
SQL Server connection (expected); files 2 and 3 opened without a prompt and drew both worksheets on the dashboard. Treated
as verified for the template path of that workbook shape (prefixed object model, one CSV table). Not yet looked at:
the plain object-model form, templates over several tables, and the renamed captions of file 1 with its data reachable.

## Make the files

On the machine that has Tableau Desktop (the CSV connection stores the CSV's absolute path):

```bash
python scripts/make_verification_pack.py ~/tbparse-pack            # from tests/fixtures/public/filtering.twb
python scripts/make_verification_pack.py ~/tbparse-pack2 --workbook my.twbx   # or any workbook Tableau wrote
```

It refuses a folder that is not empty and prints the schema and reference result for each file, plus the size of its normalised XML diff ([diff-xml.md](diff-xml.md)): file 1 against file 0, files 2 to 5 against the template. The diffs are saved in `diffs/`, so you can see exactly what py-tbparse changed before you open anything.

| File | What it is |
|---|---|
| `0-original.twb` | The workbook as it was. The baseline: if this does not open, the rest says nothing. The default one reads a SQL Server database that does not exist for you, so Tableau asks for a server connection; the workbook itself should still open and list its sheets, and its sheets cannot draw. |
| `1-renamed.twb` | Every rename py-tbparse suggests, applied (field and dashboard captions). Renaming does not touch the connection, so it asks for the same server as file 0. |
| `2-template-on-csv.twbx` | A template made from the original, applied to `data/*-sample.csv` (made-up values, every column the template needs). |
| `3-template-on-workbook.twbx` | The same template applied to file 2, so the connection is borrowed from a workbook instead of written from a CSV. |
| `4-template-on-excel.twbx` | The same template applied to `data/*-sample.xlsx` (the CSV's rows in one sheet called `Data`, with real Excel dates and booleans); only made when `openpyxl` is installed. Not yet opened in Tableau: check that it opens without a prompt, that the sheets draw, and that date fields are dates. |
| `5-template-on-db.twbx` | The same template applied to `data/*-postgres.target.json`: a PostgreSQL table (`public.orders`, host `db.example.invalid`, which cannot exist) with the template's columns. Not yet opened in Tableau. **Expected**: Tableau asks for a server login (there is no username or password in the file) and then cannot connect; it should still open the workbook and list the sheets and fields, as file 0 does for its own unreachable server. Look for a repair or "unsupported feature" message, a missing datasource, or fields marked with a red `!`. |

## What to look at

For each of 1, 2, 3 (and 4 and 5, when present), in this order. Stop at the first thing that is wrong and keep the message word for word.

1. **Does it open?** No error dialog, no "repair" or "unsupported feature" message. A server-connection prompt on
   files 0, 1 and 5 is expected (file 5's host does not exist); on files 2, 3 and 4 it is not (they read a file and
   contain no server).
2. **The data pane.** The datasource is listed with the name you expect. Fields have the captions the rename
   gave (file 1) and the types the template says (files 2 and 3: a date column shows the calendar icon,
   numbers the `#` icon). Look for a red `!` beside any field: that is a field Tableau cannot find.
3. **The sheets.** Each worksheet draws. In files 2 and 3 it should show the sample values. A sheet that shows
   "unknown field" or is blank is a reference that did not survive. Check the Number of Records measure too:
   worksheets name it through the table column, which is the part this package once got wrong.
4. **The dashboard.** Opens and shows its sheets; in file 1 its tab has the new name and its filters and actions
   still work.
5. **Data > the datasource > Edit Data Source.** For 2 and 3 you should see one table, the CSV, with its columns;
   *Refresh* works. For 1 nothing about the connection has changed.
6. **Save and reopen.** Save the workbook from Tableau, close, reopen. If Tableau writes warnings at save time
   (repairs, dropped items), note them.

## Reporting back

For each file, one line: `opens / opens with a message / does not open`, then what you saw. A screenshot of
any dialog helps most. The roadmap's backlog item "Verify generated workbooks open in Tableau" stays open until
this has been done; the automated checks above do not close it.

Tableau Cloud 2026.2 and Server also offer a *Validate Workbook* REST call (syntactic and semantic); it needs a
site and credentials, so it is not part of the tests.

## Colour palettes (style import/export)

Palettes written by `py-tbparse style` have not been opened in Tableau. A five-minute check, on a machine with a backup of `Preferences.tps`:

1. `py-tbparse style export brand.twb -o Preferences_new.tps`, copy it to `My Tableau Repository/Preferences.tps`, restart Tableau Desktop. Do the palettes appear in Edit Colors (at most 20 colours show)? Do the names and order match the file?
2. `py-tbparse style import brand.twb other.twb --write`, open `other_palettes.twb` on a machine whose `Preferences.tps` lacks the palette. Is it offered in Edit Colors? Do the marks that were already coloured keep their colours?
3. Note any repair or "unsupported feature" message, and what happens when a workbook palette and a `.tps` palette have the same name.

## Fonts and workbook style rules (`style apply`)

Status: not run. `py-tbparse style apply STYLE TARGET --scope workbook --write` adds a workbook `<style>` and `style-rule`s with fonts. Open the result next to the original and check: (1) it opens with no dialog; (2) Format > Workbook shows the fonts; (3) after save, close and reopen the fonts are still there (Tableau may drop a block it does not recognise); (4) a format the target already set (default run) is unchanged and is replaced with `--force`; (5) on a workbook whose only style is a feature-flagged `<_.fcp.*...style>` (most Tableau-written ones), the added plain `<style>` is not rejected. Files 42 and 44 of the check pack cover (1) to (4).

## Dashboard defaults by zone role (`style apply --scope dashboards`)

Status: not run; the output is schema-valid, not opened in Tableau. `py-tbparse style apply STYLE TARGET --scope dashboards --write` adds a `zone-style` (last child of the zone) to every root, container, sheet and title zone of the main layout, and rules for `dash-title`, `dash-subtitle` and `dash-text` into the dashboard's own `<style>`. Open the result next to the original and check: (1) it opens with no dialog; (2) the root background, borders and margins show on root, containers, sheets and the title zone; (3) filter, legend and text zones are unchanged; (4) after save, close and reopen the formats are still there; (5) the phone layout of a dashboard that has one keeps its old look and still works; (6) which wins between a zone format, a sheet rule and a workbook rule. File 43 of the check pack covers (1) to (4).

## Sheet formats (`style apply --scope sheets`)

Status: not run; the output is schema-valid, not opened in Tableau. `py-tbparse style apply STYLE TARGET --scope sheets --write` adds the style's `sheet_defaults` (`header`, `label`, `title`, `worksheet`, `cell` formats, optionally for `rows` or `cols`) to the `table/style` of every worksheet, or of the sheets named with `--sheet`. Open the result next to the original and check: (1) it opens with no dialog; (2) Format > Header (or the element you wrote) shows the new value in the sheet; (3) after save, close and reopen the formats are still there; (4) a format the sheet already had (default run) is unchanged and is replaced with `--force`; (5) which wins between a workbook font (file 42) and a sheet format. Title text runs, pane formats and formats bound to a field are never written. File 45 of the check pack covers (1) to (3).

## Sliced workbooks (`slice`)

Workbooks written by `py-tbparse slice` have not been opened in Tableau. The corpus is not in the repository (`python scripts/fetch_corpus.py` fetches it into `tests/corpus/files`). Make three files:

```bash
F=tests/corpus/files
py-tbparse slice $F/PacktPublishing__Advanced-Analytics-with-R-and-Tableau__Chapter_4.twb -d "Dashboard 1" --write -o slice1.twb
py-tbparse slice $F/Triangle-Modeling-and-Analytics__TRMG2__university_trip_lengths.twb -d "TLFD ON (2)" --write -o slice2.twb
py-tbparse slice $F/b-o-r-i__BrasilianEcommerceAnalysis__Book3.twb -d "Purchases by type" --write -o slice3.twb
```

| File | Why it is in the pack |
|---|---|
| `slice1.twb` | Six sheets removed and five actions dropped (the report lists them); three unused calculations pruned. Check that the dashboard filters that remain still work. |
| `slice2.twb` | Ten sheets removed, one action dropped, and two datasources removed with them. Check the data pane lists only the datasource the dashboard uses, and nothing shows a red `!`. |
| `slice3.twb` | Six sheets removed and one datasource removed, six calculations pruned. |

For each: does it open without an error or "repair" message? Does the kept dashboard draw all its sheets (a tooltip that shows another sheet included)? Is any removed sheet still listed in the sheet tabs, or a field marked with a red `!`? Do the remaining actions fire? Then save, close and reopen, and note any warning at save time. Report as for the other packs: `opens / opens with a message / does not open`, then what you saw.

## Copied sheets (`sheet copy`)

Workbooks written by `py-tbparse sheet copy` have not been opened in Tableau. The corpus is not in the repository (`python scripts/fetch_corpus.py`). Three copies, each between two workbooks of the corpus that share a datasource (the plan without `--write` shows what is added and dropped):

```bash
F=tests/corpus/files/Kilo-Org__kilo-marketplace__
py-tbparse sheet copy ${F}action-filter.twb --sheets "line-chart" --to ${F}calculated-field.twb --write -o copy1.twb
py-tbparse sheet copy ${F}calculated-field.twb --sheets "TotalPrice" --to ${F}lod-expression.twb --write -o copy2.twb
py-tbparse sheet copy ${F}lod-expression.twb --sheets "LODRevenue" --to ${F}calculated-field.twb --write -o copy3.twb
```

`copy1.twb` has the action filter of `line-chart` dropped on purpose; `copy2.twb` and `copy3.twb` each add one calculation to the target. Add `--on-clash rename` if the target already has a sheet of that name.

For each: does it open without an error or repair message? Is the copied sheet in the tabs with the same chart? Are the added calculations and parameters in the data pane with the right values? Did a renamed one (`X (2)`) take the place of the old name in the sheet? Is any field marked with a red `!`? Does a sheet that had an action filter draw all its data (the filter is dropped on purpose)? Then save, close, reopen and note any warning.

## Copied dashboards (`dashboard copy`)

Workbooks written by `py-tbparse dashboard copy` have not been opened in Tableau. The corpus is not in the repository (`python scripts/fetch_corpus.py`). Three copies, each between two workbooks of the corpus that share a datasource (the plan without `--write` shows the sheets, the actions carried and the actions dropped):

```bash
F=tests/corpus/files/Kilo-Org__kilo-marketplace__
py-tbparse dashboard copy ${F}action-filter.twb --dashboards "Dashboard 3" --to ${F}calculated-field.twb --write -o dcopy1.twb
py-tbparse dashboard copy ${F}multi-sheet-layout.twb --dashboards "Dashboard 2" --to ${F}lod-expression.twb --write -o dcopy2.twb
W=tests/corpus/files/Willie-Conway__Meta-Data-Analyst-Portfolio__
py-tbparse dashboard copy "${W}Monthly_Analysis_of_Facebook_Ad_Clicks.twb" --dashboards "Dashboard 1" --to "${W}Facebook_Conversions_-_A_line_Chart_Analysis.twb" --on-clash rename --write -o dcopy3.twb
```

`dcopy1.twb` carries one action and drops the action filter state of one sheet on purpose. `dcopy3.twb` renames what already exists.

For each: does it open without an error or repair message? Is the dashboard in the tabs, with every sheet drawn in its zone and the same layout? Do its quick filters, parameter controls and legends work and show the same values? Does a carried action fire when you select a mark, and does it filter the sheets it should? Are the sheets of the dashboard hidden in the tabs as in the source? Is any field marked with a red `!`? Then save, close, reopen and note any warning.
