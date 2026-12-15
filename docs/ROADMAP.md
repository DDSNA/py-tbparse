# Roadmap

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse). This is the one page that says what is built, what is being built, what comes next and in which order. The other plan pages keep the designs; this page points at them and does not repeat them.

Written 2026-10-22, refreshed 2026-12-15 against `main` at `2deaad8`. The history of `main` from `e481979` on was rewritten on 2026-12-12 (the commit ids after `e481979` changed; `v0.6.0`, `hotfix/0.6.0` and everything before are unchanged), so commit ids quoted in older notes may not resolve. The owner reported on 2026-12-12 that all Tableau Desktop checks were done and passed; per-row results are not recorded here. Version 0.6.1 is the last release (published 2026-12-12 09:37 UTC, tag `v0.6.1` at `f97fb2b`, PyPI 0.6.1, GitHub release and the `Release` and `Docker publish` runs checked on 2026-12-12; the GHCR tag was not read directly). `hotfix/0.6.0` and `hotfix/0.6.1` exist. Facts come from the plan pages listed below, `AGENTS.md`, `git log`, `gh pr list` and `gh issue list`.

How to keep this page true: when a pull request merges or the owner decides something, change the row here in the same PR. For the live state use `git log`, `gh pr list` and `gh issue list`; if they disagree with this page, they win. How the work moves from spec to release: [dev-loop.md](dev-loop.md).

## Status words

| Word | Meaning |
| --- | --- |
| built | merged to `main`. "Released in X" or "unreleased" says whether a PyPI release has it. |
| in progress | an open pull request exists. |
| planned for 0.6.0 | the owner has put it in 0.6.0. |
| planned | the owner wants it built; the release that carries it is not decided. |
| blocked | it cannot move until something outside the code happens (a Tableau check, a sample workbook, an owner answer). |
| dropped | the owner decided not to do it. |

## What shipped, by version

| Version | Main contents | Pull requests |
| --- | --- | --- |
| 0.5.5 (2026-10-08, tag at `40b6b57`) | bug fixes from the 0.5.4 review (#119, #120, #121, #122, #123, #129, #130, #134 to #139); GUI polish (#142 to #144); zone counts on the Dashboards table (refs #84); `DeprecationWarning` for the library `on_clash` default (#128); exit-code table in `docs/cli.md` (refs #127); corpus workflow (#124); build-once Docker release flow (#140) | #145 to #183 |
| 0.5.6 (2026-10-16, tag at `e099787`) | `docs/api.md` public API reference (#185); `PyTbparseError` common base (#186, first part); `pathlib.Path` accepted everywhere (#187); Node unit tests for the GUI table (#184); `rename --acronyms` (#193) | #188 to #199 |
| 0.5.7 (tag 2026-11-16 at `7f19164`, GitHub release 2026-11-20) | Dashboards cards view (#84 option A, #197); layout preview panel (#215) with `GET /dashboard-layout` (#211) and the layout census (#209); `style apply` for fonts and workbook rules (#213), style file v2 and `style extract` (#210); a flagged style block is skipped unless `--force` (#221); clean `error:` line for an unreadable workbook, and `py-tbparse-gui` refuses a non-loopback `--host` in local mode (#219); CI: macOS in the PR matrix, doc tests on docs-only PRs, `release.yml` needs green CI (#218); Tableau check list and pack (#201, refs #82); writer measurement (#208, #214); plan pages and specs | #197 to #222 |
| 0.5.8 (2026-12-10, tag at `fd3d376`, cut from the `v0.5.7` tag) | only the field-usage fix from issue #240: `field-usage` names the source `table` of each physical field, and the new `field-usage-summary` table counts fields, used fields and what removing a table would affect, in the library, CLI and GUI (nothing opened in Tableau). The `field-usage` CSV and JSON now begin with the `table` column, so readers that go by position must adapt. Backport of #241 (#244), then the release PR (#246); published to PyPI (0.5.8), GHCR (0.5.8) and as GitHub release v0.5.8. None of the 0.6.0 work below is in it | #244, #246 |
| after 0.5.7, on `main` and not in 0.5.8 (0.6.0 work) | CI: `docker/login-action` bump (#224); library API `on_clash` default flipped to `fail` (#225, A11; #128 closes when 0.6.0 ships); layout panel follows the arrow keys with one request, keeps its dashboard through sort and filter, Escape closes it (#226, C4), plus a key-follow race and drawer fix (#230); `errors.py` (#227, A1); `OutputRefusedError` (#229, A2); error categories for library errors (#232, A3); `-o` never overwrites (#233, A12); central exit handling (#234, A4); exit codes of the check commands (#236, A5), the writer commands (#237, A6) and the copy, library, style and template writers (#238, A7); one status table and error answer in the GUI server (#235, A9); field usage `table` column and summary (#241, same change as 0.5.8); CI cancels superseded PR runs and the push matrix on `main` is 7 jobs instead of 20 (#242); `AGENTS.md` quick rules for agents (#243); roadmap refresh (#228); development loop page (#231) | #224 to #243 |
| 0.6.0 (2026-12-11, tag at `04f53b8`; this row lists the work merged after 0.5.8 that it carries, on top of the rows before it) | dashboard role styling `--scope dashboards` (#277, B3), phone layout and themes for the layout panel (#278, C5), name-free sheet formats `--scope sheets` (#279, B4), pre-commit hook wording by precedence (#280); pre-commit by precedence and the finished exit-code migration (#247, A8); API stability statement (#248); the safe output writer `_output.py` (#251) adopted by the remaining writers (#255); workbook export service (#249) and GUI Export page (#256, in 0.5.9 too) with a link on the Overview page (#264); GUI route table (#250); test that the exit-code docs match `ExitCode` (#254); CI runs macOS only for release commits and manual runs (#253, #257); an unknown dashboard in `diff` exits 4 and library `export` and `scaffold` refuse their own input (#259); a closed pipe keeps the command's real exit code (#261, #265, also `2>&1 \| head`); export lock held only for the build (#262); Relationships table gets cardinality and referential integrity (#266); docs corrections (#260) | #245 to #266, #277 to #280; release PR (#285), screenshots retaken (#284), roadmap (#267, #283). Release CI was 13 of 13 jobs green including macOS 3.9 and 3.13; published to PyPI, GHCR and as GitHub release v0.6.0, `hotfix/0.6.0` created. Not verified: nothing opened in Tableau or Excel (check rows 43 and 45, #268), no screen-reader or real-phone pass | #245 to #285 |
| 0.6.1 (2026-12-12, tag at `f97fb2b`) | Formatting card in the app with a corpus test on real workbooks (#281, #282, B5); export downloads straight to disk instead of holding the zip in the browser, same-site requests get 403 (#292, closes #271); `_xml.py` temp directory names unpredictable (#289, closes #270); flaky recent-files test fixed (#288, closes #269); docs screenshots of the layout panel and the Formatting card and Tableau check rows 43 and 45 (#290, #291); `style.py` split into `styleformat.py` with no behaviour change (#293); history cleanup of `main` and roadmap updates (#287, #294, #295) | #281, #282, #287 to #295; release PR (#299). Release CI was 13 of 13 jobs green including macOS 3.9 and 3.13; published to PyPI and as GitHub release v0.6.1 (the `Release` and `Docker publish` runs succeeded), `hotfix/0.6.1` created. The owner reported all Tableau Desktop checks passed; no per-row results. Not verified: Excel and Docker image only built in CI, no screen-reader or real-phone pass, streaming download not tried with huge files, Firefox or Safari | #281 to #299 |
| 0.6.2 (2026-12-12, tag at `6ec178c`) | Templates that carry a style (B8, #301: `template make --with-style`, `template apply --style`, `apply-folder --style`); slice 4 (B10, #305: opt-in `titles` scope, style picker in the Templates view, Titles box in the Formatting card, `template update` re-applies a stored style, rule T011); Chromium install retry in the `gui` job (#298, refs #297); specs and roadmap pages (#296, #300, #303, #304, #306) | #296 to #306; release PR (#307). Release CI was 13 of 13 jobs green including macOS 3.9 and 3.13; published to PyPI (wheel and sdist, sha256 matches) and as GitHub release v0.6.2 (the `Release` and `Docker publish` runs succeeded), `hotfix/0.6.2` created. Files made with a stored style are version 3 and 0.6.1 and earlier refuse them (checked with the 0.6.1 wheel: exit 4). Not verified: nothing opened in Tableau (check rows 46 to 52 are the owner's), GHCR tag not read directly, no screen-reader or real-phone pass | #296 to #307 |

| 0.5.9 (2026-12-11, tag at `6b59de3`, cut from the `v0.5.8` tag) | backport of the whole-workbook export: the export service (#249) and the GUI Export page (#256), as a hotfix release the owner asked for. Release CI ran without macOS (owner waived it for this release only; 20 of 20 jobs green). Known limitation: a second export started right after a finished download can get a spurious 409 (fixed on `main` by #262, not backported) | #258 |

The owner decides when the work after 0.5.9 ships. Merged is not released (`AGENTS.md`, "Release rules").

## The work, in order

The order below is the order the owner's decisions and the dependencies allow. Tracks A, B and C are independent of each other and can run side by side; inside a track the order is strict.

### Track A: 0.6.0 exit codes, error classes and the `on_clash` flip (issues #127, #186, #128)

Owner decisions (2026-10-16, with the plan's choices confirmed 2026-11-20, see "Owner answers recorded" below): the exit-code scheme of [plan-0.6.0-exit-codes-and-errors.md](plan-0.6.0-exit-codes-and-errors.md) is adopted (0 ok, 1 finding, 2 usage, 3 crash, 4 bad input, 5 refused, 6 integrity, 7 partial), all of it in 0.6.0 (no early 0.5.x patch for the error classes); the library `on_clash` default flips to `fail` in 0.6.0; the style default stays `fail` and `replace` stays opt-in.

| # | Item | Status | Plan | Spec | Blocked by |
| --- | --- | --- | --- | --- | --- |
| A1 | `errors.py`: base classes, `ExitCode`, `exit_code_for` (no behaviour change) | built, released in 0.6.0 (#227) | exit-codes plan, WP1 | `docs/specs/exit-wp1-errors-module.md` | nothing |
| A2 | 25 `raise FileExistsError` sites become `OutputRefusedError` | built, released in 0.6.0 (#229) | WP2 | `exit-wp2-output-refused.md` | A1 (built) |
| A3 | 38 library `raise ValueError` sites get a class; feature subclasses for refusal and integrity | built, released in 0.6.0 (#232) | WP3 | `exit-wp3-classify-errors.md` | A2 (built) |
| A4 | central exit handling in `cli.py`, crash = 3 everywhere, table commands, `diff`, `batch`, `docs` | built, released in 0.6.0 (#234) | WP4 | `exit-wp4-central-handling.md` | A3 |
| A5 | checks: `validate`, `audit`, `template check`/`drift`, `diff-xml`, `style check` | built, released in 0.6.0 (#236) | WP5 | `exit-wp5-check-commands.md` | A4 |
| A6 | writers: `sanitize`, `prune`, `slice`, `rename`, `scaffold`, `docs` | built, released in 0.6.0 (#237) | WP6 | `exit-wp6-writer-commands.md` | A4 |
| A7 | partial results and clashes: `sheet copy`, `dashboard copy`, `library`, `style`, `template` writers, `apply-folder` | built, released in 0.6.0 (#238) | WP7 | `exit-wp7-partial-and-refused.md` | A4 (built; dry-run codes answered: 0 if clean, 1 if changes found) |
| A8 | pre-commit wrapper by precedence, all docs, grep guard | built, released in 0.6.0 (#247) | WP8 | `exit-wp8-precommit-and-docs.md` | A5, A6, A7 (all built). Owner 2026-12-10: approved, mixed 4 and 5 now gives 4, to be stated in the 0.6.0 notes. `precommit.py` now uses precedence instead of `max()`. |
| A9 | `webgui.py` `ValueError` sites, one status table (`http_status_for`), one error answer with server paths scrubbed in `_send_json`; a refusal is now 409 and an integrity error 422 instead of 400 | built, released in 0.6.0 (#235) | WP9 | `exit-wp9-webgui-errors.md` | A3 |
| A10 | release notes and the 0.6.0 version bump | done, 0.6.0 released 2026-12-11 (release PR #285) | WP10 | `exit-wp10-release-checklist.md` | everything planned for 0.6.0 |
| A11 | library API `on_clash` default `rename` to `fail` | built, released in 0.6.0 (#225); #128 closes when 0.6.0 ships | [plan-0.6.0-clash-default.md](plan-0.6.0-clash-default.md) | `clash-flip-library-default.md` | nothing |
| A12 | `-o` never overwrites: shared `_write` refuses an existing file or the input (`OutputRefusedError`), clean error for an unwritable path; breaking, owner 2026-11-27 | built, released in 0.6.0 (#233) | none | none | nothing |

A1 to A9, A11 and A12 are built, so only the owner-run A10 (release notes, version bump, publish) stands between `main` and 0.6.0. The mixed-scheme window is over: the pre-commit hook follows the precedence.

### Track B: WP7 slice 2, fonts and formatting (roadmap card "style templates slice 2")

Owner decisions: build all of slice 2, one pull request per package (2026-10-16); the owner runs the Tableau checks himself, later and with no date, so the writers B3 to B6 stay paused until then (2026-11-20). Plan: [wp7-style-plan-slice2.md](wp7-style-plan-slice2.md). Slice 1 plan: [wp7-style-plan.md](wp7-style-plan.md).

| # | Item | Status | Spec | Blocked by |
| --- | --- | --- | --- | --- |
| B1 | 2a: style file v2, `style extract`, `style show --what` | built, released in 0.5.7 (#210) | (plan) | |
| B2 | 2b: `style apply` for the workbook scope (fonts, workbook rules) | built, released in 0.5.7 (#213) | (plan) | |
| B3 | Style the parts of a dashboard by role (title, text, filter and so on), step 2c | built, released in 0.6.0 (owner 2026-12-11, #277; schema-valid only, not opened in Tableau; Tableau check row 43) | `docs/specs/wp7-2c-dashboard-roles.md` | B2 built; owner question Q2 (what counts as explicit) |
| B4 | Style only the sheets you pick (`--scope sheets`), step 2d | built, released in 0.6.0 (owner 2026-12-11, #279; schema-valid only, not opened in Tableau; Tableau check row 45) | `wp7-2d-sheet-whitelist.md` | B2 built (B3 recommended first); owner question Q4 (title runs) only for one test |
| B5 | Formatting card in the app, and a test on real workbooks, step 2e | built in two stacked PRs (#281 corpus test, #282 card), both merged into `main` (2026-12-11/12); released in 0.6.1 (owner 2026-12-11; schema-valid only, not opened in Tableau; no screen-reader pass) | `wp7-2e-corpus-and-gui.md` | B3 (and B4 if the GUI should show sheets) |
| B6 | Docs and Tableau check rows for the formatting features (rows 43 and 45), step 2f | docs done and merged (#290: `docs/styles.md`, `docs/cli.md`); rows 42 to 45 already existed in the check list; not yet released; the check itself stays the owner's | `wp7-2f-docs-and-tableau-check.md` | B3, B4, B5 |
| CI1 | Retry the Chromium install step in the `gui` job after a 403 from packages.microsoft.com (issue #297) | merged (#298, after 0.6.1); its own `gui` run and main's push CI passed, but no 403 has been retried yet, so #297 stays open | one step in `ci.yml` |
| B7 | Turn colour ramps written inside a workbook into named palettes (slice 1b) | merged (#315, 2026-12-13, on `main` at `229a1b3`, not yet released): `--include-inline` on `style show`, `export` and `import`, `inline_ramps` in the library, the app checkbox and an origin column; a ramp with the same colours as an existing palette under any name counts as a duplicate (owner kept this, 2026-12-13); nothing to export exits 4 (owner kept); Tableau check rows 63 to 66 are the owner's (renumbered from 53 to 56 in #318); not opened in Tableau; recolouring sheets is not built | [wp7-style-plan.md](wp7-style-plan.md) section 7 | a spec |
| B8 | Templates that carry a style: `apply_template(style=)` and `template make --with-style` (slice 3) | merged (#301, 2026-12-12, on `main` at `7d40c70`; released in 0.6.2). Owner accepted two judgement calls: the plain workbook style goes after a feature-flagged style block (also changes `style apply`; 110 of 200 corpus workbooks needed it for the 2026.2 schema) and the corpus schema comparison covers the workbook and dashboards scopes only (follow-up #302). Not opened in Tableau: check row 46 is the owner's | slice 2 plan, Q8; `docs/specs/wp7-3-template-with-style.md` | #301 |
| B10 | Slice 4: opt-in `titles` scope (title run fonts without text, style file version 3 only when used), a template style picker in the Templates view (style from the Styles view or the open workbook), `template update` that re-applies a stored style (manifest and answers version 3 only when a style with values is stored; 0.6.1 and earlier refuse such files), Q2 tests and wording | spec merged (#303, 2026-12-12; owner answered every question); built and merged (#305, 2026-12-12, on `main` at `3d5f21e`; released in 0.6.2). The first CI run was red from three of its own test failures (a missing type hint, the new route, the T011 rule count), fixed before the merge. Local builder run on the final code: 3 new test files plus the GUI and corpus tests passed (74 of 200 corpus workbooks have title runs; title text compared equal by hash; 179 update round trips byte-identical). Files made with a stored style are version 3 and are refused by 0.6.1 and earlier, which the 0.6.2 release note says. Not opened in Tableau: check rows 47 to 52 are the owner's | `docs/specs/wp7-4-style-followups.md` | the spec |
| B9 | Your Tableau checks 40 to 44 for the style features (palettes, fonts, dashboard defaults, keep vs force) | checked by the owner (reported 2026-12-12, per-row results not recorded) | [tableau-check.md](tableau-check.md) | nothing; the owner may send per-row results |

The plan's own advice (Q1) was not to start 2c to 2e before Tableau check 40 is back. The owner has since said he will run the checks later, so B3 to B6 wait; B8 and B9 stay blocked.

### Track C: #84 layout preview of the Dashboards view

Owner decisions: option A cards shipped (#197); the preview panel replaces the row drawer on the Dashboards table, focus stays on the row, 200-zone cap shown as "N largest of M", the overlap sentence only above a threshold of crossing pairs (start at 5), `/dashboard-layout` may grow additive fields, WP5 (open the panel from a card) is not planned. Plan: [plan-84-layout-preview.md](plan-84-layout-preview.md); numbers: [layout-census.md](layout-census.md); mockups: `docs/design/84/`.

| # | Item | Status | Spec | Blocked by |
| --- | --- | --- | --- | --- |
| C1 | WP0 layout census | built, released in 0.5.7 (#209) | (plan) | |
| C2 | WP1 `GET /dashboard-layout` | built, released in 0.5.7 (#211) | (plan) | |
| C3 | WP2 panel, drawing, list (also the row integration and two additive endpoint fields) | built, released in 0.5.7 (#215) | (plan) | |
| C4 | WP3 Dashboards table integration: sort/filter survival, debounced requests, Escape, reload | built, released in 0.6.0 (#226) | `docs/specs/layout-wp3-table-integration.md` | C3 built (done) |
| C5 | WP4 phone layout, themes, docs | built, released in 0.6.0 (owner 2026-12-11, #278; no screen-reader pass, no real phone) | `layout-wp4-phone-themes-docs.md` | C4 |
| C6 | WP5 open the panel from a card | dropped (owner 2026-10-18) | | |
| C7 | screen-reader pass and a comparison with Tableau Desktop | blocked | plan, "What is unverified" | the owner (no screen reader or Tableau here) |

PR #215 already does part of what the plan called WP3 (a row opens the panel instead of the drawer, "All columns", focus stays on the row, changing table closes the panel). The WP3 spec covered only what was left; #226 built it.

### Track D: writer fidelity (WP8)

| Item | Status | Doc |
| --- | --- | --- |
| WP8 minimum: `diff-xml`, `template apply --xml-diff` | built (0.4.x/0.5.x) | [diff-xml.md](diff-xml.md) |
| Measurement of how much each writer rewrites | built, released in 0.5.7 (#208, #214) | [wp8-measurement.md](wp8-measurement.md) |
| WP8 stretch: byte-preserving output (text-level patching) | dropped (owner 2026-10-18: no spike, stay at the `diff-xml` minimum) | board card "Writer: byte-preserving workbook output" is still Todo; closing or moving it is to do by the caller |

### Track E: checks only a person with Tableau Desktop can do

| Item | Status | Doc / issue |
| --- | --- | --- |
| 30-minute check list for every writer | checked by the owner (reported 2026-12-12; per-row results not recorded) | [tableau-check.md](tableau-check.md), `scripts/make_tableau_check_pack.py`, #82 |
| Template on Excel, on a database target, several tables | checked by the owner (reported 2026-12-12; per-row results not recorded) | [verify-in-tableau.md](verify-in-tableau.md), [template-next-plan.md](template-next-plan.md) section 7 item 4 |
| WP4b leftovers: borrowed remote types, missing metadata children, Snowflake identifier case | checked by the owner (reported 2026-12-12; per-row results not recorded) | #39 |

Every planned writer change (B3 to B6) adds rows to the check list; none of them can be called "works in Tableau" until the owner reports back.

### Release 0.6.1 (owner, 2026-12-11 late)

| Id | Work | Status | Notes |
| --- | --- | --- | --- |
| B5 | Formatting card in the app and a corpus test | merged (#281 corpus test, #282 card) | schema-valid, not opened in Tableau; no screen-reader pass |
| S1 | Bug sweep of the #276 sub-issues: #269 flaky test, #270 `_xml.py` temp names, #273 export leftovers, #272 stale strings; #271 (export zip held in the browser) is investigated, not built | #269 flaky test fixed (#288), #270 temp dirs fixed (#289), merged; #272 nothing still stale found, re-checked and closed with a note on 2026-12-13; #273 owner chose a `--live` lookup and the narrow `lineage WORKBOOK --live` is merged (#316, 2026-12-13, on `main` at `cb4aee7`, not yet released; spec [live-lookup.md](specs/live-lookup.md)): read-only through the Metadata API, credentials only from `TABLEAU_PAT_NAME` and `TABLEAU_PAT_SECRET`, no GUI button, no NULL profiling; tested only against a fake local server, never against a real Tableau Server or Cloud site; the live check rows 58 to 62 are the owner's. Main's push CI on `cb4aee7` failed on one Windows 3.9 test job (a test bug in #316), fixed in #317 and green on `3307d6f`; #271 built as a direct streaming download (#292, merged; owner 2026-12-12) | one small PR each |
| S2 | Split `style.py` into `styleformat.py` (no behaviour change) | merged (#293); `styleformat.py` holds the extract and apply code; public names and 200-workbook outputs identical before and after | no behaviour change |
| S3 | Docs screenshots of the layout panel and the Formatting card | merged (#291): `docs/guide-layout-panel.png`, `docs/guide-formatting.png`, `--only` option in the script | no phone-width picture |
| B6 | Docs and Tableau check rows for the formatting features (rows 43 and 45) | merged (#290) | the check itself stays the owner's |

### Other open items

| Item | Status | Where |
| --- | --- | --- |
| #79 Datasources table limits | built in large part (#114, #167); closed on the owner's word 2026-12-14 (the reporter's workbook was never seen; a new issue with a failing example reopens the work) | #79 |
| Rename: custom acronyms and style in the GUI | the CLI has `--style` and `--acronyms` (verified in `cli.py`); the GUI has neither (verified: no match in `webui/` or `webgui.py`). Not scheduled. | board card "Rename: custom acronyms and style in the CLI and GUI" |
| WP6 next slice: bins, `overwrite`, sets, categorical bins, folders on import, cross-datasource calcs | not scheduled | [wp6-library-design.md](wp6-library-design.md) section 9 |
| WP12 fake data from an SQL-type schema | not scheduled | [template-next-plan.md](template-next-plan.md) 5.3 |
| WP3 stage C, three-way merge | not wanted yet (owner) | [template-roadmap-plan.md](template-roadmap-plan.md) WP3 |
| WP4b part 2: Oracle, Spark, Mongo, published data sources | blocked: no samples; refused without `--experimental` | [template-next-plan.md](template-next-plan.md) 4.4 |
| WP13 localisation, WP15 compatibility report, rest of WP16 scaffolds, WP17d/f unions | not started; no card, no owner decision to start | [template-roadmap-plan.md](template-roadmap-plan.md) 4b |
| Token scope: sheet and dashboard names, parameter captions, default filter values | parked, "not now" (owner 2026-11-20) | [next-steps.md](next-steps.md) section 4 |
| Complete export of a loaded workbook as one zip (decisions below) | GUI built (#249, #256, #264), released in 0.5.9, released again in 0.6.0 (owner interview 2026-12-10, decisions final). The command line is not in 0.6.0 (owner: GUI only). Nothing opened in Tableau or Excel. Pieces still exist separately: `docs`/`dictionary`, `audit --format`, one table at a time with `--format csv\|json`. | [cli.md](cli.md) |
| Full OS and Python version checks back, for major releases only: the 20 combinations (ubuntu, ubuntu-arm, macOS and windows at 3.9 to 3.13) that #242 trimmed to 7 on pushes to `main`, run again before a major release (0.6.0 counts as major, owner 2026-11-20) and not on ordinary pushes | built (#253, #257; owner 2026-12-11): macOS is out of the development CI and runs only on a release commit (a push whose diff changes the `version =` line of `pyproject.toml`) and on a manual "Run workflow". The push matrix on `main` is 5 jobs (ubuntu 3.9 and 3.13, windows 3.9 and 3.13, ubuntu-arm 3.12), 7 on a release commit (adds macOS 3.9 and 3.13). `release.yml` still only needs one green push run of `ci.yml` on the release commit. 0.5.9 shipped without macOS (owner's one-off waiver). | [ci-workflows.md](ci-workflows.md), #242 |
| Agent and MCP friendliness: `--format json` on every command, a JSON error object, schemas, `commands --json`, `llms.txt`, then an optional `py-tbparse[mcp]` read-only stdio server | parked, no commitment (owner 2026-12-10); nine open questions in the research report | research report of 2026-12-10 (agents' notes folder, not in the repo) |
| Architecture review 2026-12-10: findings P0 to P7 with a plan | only P0 (this roadmap clean-up) and P1 (A8, pre-commit by precedence) are scheduled; the rest is not. The owner said it is a one-time review, not a standing process. | review report of 2026-12-10 (agents' notes folder, not in the repo) |
| 0.6.0 pre-release bugs and shortcomings: parent issue #276 with eight sub-issues (#268 relationship mapping unverified in Tableau, #269 flaky GUI test, #270 `_xml.py` temp names, #271 export zip held in the browser, #272 stale docs and version strings, #273 #263 leftovers, #274 macOS only on releases, #275 skipped second `ci-ok`) | open, none blocks 0.6.0 unless the owner says so | #276 |
| Screenshots refresh: retake the README and docs screenshots with `scripts/gui_screenshots.py` before the 0.6.0 release PR (check that the header shows the release version, README line 30 still says 0.5.4) | planned for 0.6.0 (owner 2026-11-20 and 2026-12-11); to do by the coordinator after the last 0.6.0 merge | `scripts/gui_screenshots.py`, [README](../README.md) |

### Export of a workbook: decisions (owner interview 2026-12-10, final)

- One zip per workbook, nothing else (no import, no round trip). GUI built, released in 0.5.9.
- Layout: `manifest.json`, `README.md`, `dictionary.md`, `tables/<name>.csv` and `.json`, `audit/findings.csv` and `.json`.
- Tables: all data tables, with parameters and inferred relationships on; CSV with UTF-8 BOM, comma and CRLF; JSON as a list of row objects; no row cap, streamed; empty tables are still written.
- Audit findings: all rules, GUI skips ignored.
- `manifest.json`: tool and format version, source file name, size, SHA-256 and `twb` or `twbx`, per file the row count, columns and SHA-256, a notice that the zip holds formulas, SQL and connection details unmasked, and the audit rules that ran. `README.md` says the same in words.
- Deterministic zip: fixed member order and timestamps; the only time is `generated_at` in the manifest. For a `.twbx` only the workbook XML is read; the other members are listed in the manifest.
- GUI first: sidebar entry "Export" with an explanation page, a confirm checkbox before Download, an optional "Sanitize first" checkbox (off by default, with its caveats), a rough size estimate labelled "about", a "Building..." state; download name `<workbook-name>-export-<date>.zip`.
- CLI later: default `<workbook>_export.zip` beside the workbook; an existing file is refused (exit 5). The library function stays internal until the CLI ships. Owner 2026-12-11: not in 0.6.0, GUI only. The Overview page has a hint linking to the Export page (#264); the top-bar button stays as it was.

## Old work-package numbers, board cards and issues

The WP numbers come from [template-roadmap-plan.md](template-roadmap-plan.md) (2026-10-02). The board is GitHub project #6 (read with `gh project item-list 6 --owner DDSNA` on 2026-10-22).

| Old WP | What | Board card (status on the board) | Issues / PRs | Real state |
| --- | --- | --- | --- | --- |
| WP0 | verification harness | "Verify generated workbooks open in Tableau" (Todo) | #82, #201 | harness built; the manual part is Track E |
| WP1 | answers, ids, matcher, explain | none | | built |
| WP2 | Excel input | "Templates: read Excel files directly as data" (Done) | | built |
| WP3 | `template update` | "Templates: template update from saved answers" (Done) | | stages A, B built; C not wanted |
| WP4, WP4b | `apply-folder`; database targets | "Templates: apply one template across a folder of data files" (Done) | #39 | built; #39 needs Tableau |
| WP5 | `template check`, `show --markdown` | none | #23 | built |
| WP6 | calculation and parameter libraries | "Templates: calculated-field and parameter libraries" (Done) | | first slice built; next slice not scheduled |
| WP7 | style templates | "style templates slice 1 (palettes)" (Done); "style templates slice 2 (fonts, formatting)" (In Progress) | #210, #213 | Track B |
| WP8 | writer fidelity | "byte-preserving output, minimum (diff-xml)" (Done); "Writer: byte-preserving workbook output" (Todo) | #208 | minimum built; stretch dropped: the Todo card is stale |
| WP9 | GUI Templates view | "[UI] Phase 4: guided workflows and Templates view (0.6.0)" (Done) | | built (the "0.6.0" in the card title was an early guess; it shipped in 0.5.x) |
| WP10, WP10b, WP11 | audit, `prune`, data dictionary | "Run the corpus tests in CI" (Done) is related | #75, #98, #124 | built at the basic level |
| WP12 | `sanitize` | none | #91 | built; fake data from a schema not built |
| WP13 | localisation | none | | not started |
| WP14 | combine, extract, move sheets | none | sheet copy, dashboard copy, slice | built as 14b to 14f (the roadmap's own status box still says "not started": stale) |
| WP15 | compatibility report | none | | not started, parked |
| WP16 | dashboard scaffolds | none | | 16a, 16b built; rest not started |
| WP17 | unions, `template drift` | none | | 17b, 17c built; 17d, 17f wait for samples |
| WP18 | CI output formats | none | | built |
| WP19 | template tokens | none | #20, #42 | built; scope question open |
| (UI) | redesign phases 1 to 4 | four "[UI] Phase" cards (Done) | #12 and earlier | built ([ui-redesign-plan.md](ui-redesign-plan.md) section 11) |
| (new) | exit codes, error classes | none for the plan; issues on the board | #127, #186 | Track A |
| (new) | library `on_clash` default | issue on the board | #128 | Track A, A11 |
| (new) | Dashboards cards and preview | issue on the board | #84 | Track C |
| (new) | docs/api, Path handling, Node tests | #185 (Done), #187 (In Progress), #184 (In Progress) | #189, #191, #194 | built and released in 0.5.6; #184 and #187 are closed issues still shown In Progress: stale |
| (new) | rename acronyms | "Rename: custom acronyms and style in the CLI and GUI" (Todo) | #193, #195 | CLI part released in 0.5.6; GUI part not built |

Board cards that are out of date (the owner said to close or move them on 2026-11-20; the project change is to do by the caller, this page does not edit the board): "Writer: byte-preserving workbook output" (dropped), #184 and #187 (closed, shown In Progress), "Rename: custom acronyms..." (half done), "Verify generated workbooks open in Tableau" (now the check list of #82).

### Old plan sections that are stale

- [template-roadmap-plan.md](template-roadmap-plan.md): the status box (WP7 line says "2b onwards not started", WP14 "not started"), section 0 (commit identity "Dan", the handoff file, `python -m pytest`), section 2 WP9 ("separate track, do not start"), section 4 (questions all answered or superseded by `AGENTS.md` "Versioning"), section 5 (first message for WP1), the "Backlog hygiene" bullet in section 3 (`py-tbparse-backlog.json` is a local file, not in the repo). Its research (section 1, 4b) and the WP texts remain the record.
- [template-next-plan.md](template-next-plan.md) and [next-steps.md](next-steps.md): history, as their own headers say. Their "Current state" tables stop at 0.5.3 and say WP7 fonts "not started".
- [wp7-style-plan.md](wp7-style-plan.md) section 7 "Deferred" item 2 (slice 2 "needs owner answers Q3 and one Tableau check before design") and Q3: superseded by the owner's "build all of slice 2".
- [wp7-style-plan-slice2.md](wp7-style-plan-slice2.md) section 6 exit codes (0/1/2) will change with Track A; its status row says "2b onwards not started" (2b is in PR #213).
- [plan-84-layout-preview.md](plan-84-layout-preview.md): the "Questions for the owner" list (all four answered, recorded in #84) and the WP3 text (PR #215 did part of it).
- [plan-0.6.0-exit-codes-and-errors.md](plan-0.6.0-exit-codes-and-errors.md): site counts and line numbers were taken at `1fa6acd`; on `1130fa9` there are 38 library `ValueError` sites (same), 40 in `webgui.py` (plan: 39) and 25 `FileExistsError` sites (plan: 24; `style.py` has four). Open question 11 (early 0.5.x patch) is answered: no.
- `docs/cli.md` "Exit codes" says the scheme is "an open design question": it is decided. A1 (`errors.py`, #227) is merged but changes no command, so the table is still right about what the commands do today; the sentence is for A8 to fix.
- `AGENTS.md` `xmldiff.py` row ("The stretch ... is not built") is right but does not say it was dropped.

## Owner answers recorded

Answers of 2026-10-22, 2026-11-20 and 2026-12-10, moved here from the old question list.

- **Release grouping.** 0.5.7 first (done). WP7 slice 2 and the #84 preview ship after it; whether they group with 0.6.0 is left to the owner at release time.
- **Dry-run exit codes** (plan open question 5): 0 if the dry run ran clean, 1 if it found changes. A7 is no longer blocked on it.
- **`webgui.py` errors** (WP9): done in 0.6.0, after A3. A9 is unblocked and no longer optional.
- **The plan's choices are confirmed:** `validate` broken relationship = 6, unknown dashboard or sheet name = 4, precedence 3, 2, 4, 5, 6, 7, 1, 0 for the pre-commit wrapper, `apply-folder` with nothing written = 7, no compatibility switch, no `E001` codes, no `DashboardCopyError`.
- **Slice 1b** (inline ramps as named palettes): scheduled after 0.6.0; needs a spec first.
- **Token scope** (sheet and dashboard names, parameter captions, default filter values): parked, "not now".
- **Board hygiene:** close or move the stale cards listed above. To do by the caller; not done by this page.
- **Screenshots:** 0.6.0 counts as a major release, so they are retaken before the release PR (owner, 2026-11-20).
- **Tableau checks:** the owner reported on 2026-12-12 that all Tableau Desktop checks were done (style rows 40 to 45, the 30-minute list #82, relationship mapping #268, Excel and database targets and #39). The owner then confirmed that rows 42 to 45 all passed. The per-row results are not recorded; the owner may send them. The 0.6.1 release notes drop the "not opened in Tableau Desktop" caveat and say only what the owner reported.

Answers of 2026-12-10:

- **Loader errors:** wrapping the lxml and zip errors the loader raises in py-tbparse classes is deferred past 0.6.0.
- **Pre-commit by precedence** (A8): approved. A hook run that mixes a 4 and a 5 now exits 4; the 0.6.0 notes must say so.
- **Export of a workbook:** decisions are in "Export of a workbook: decisions" above.
- **Architecture review:** a one-time review, not a standing process; only P0 and P1 are scheduled.

Answers of 2026-12-11:

- **macOS:** the 0.6.0 release commit runs macOS in CI; development CI does not (0.6.0 drops macOS for everything except dedicated releases). 0.5.9 skipped macOS, once.
- **Overwriting the input** (#259): 0.6.0 only, no 0.5.x backport. **Export lock race** (#262): 0.6.0 only, no 0.5.10; the 0.5.9 notes may state the limitation.
- **Relationships table:** cardinality and referential integrity go into 0.6.0 (#263, built in #266). The one/many and integrity mapping is inferred from the `unique-key` and `guaranteed-value` attributes in sample workbooks and is not checked in Tableau.
- **Sample for that work:** the owner's investigation workbook inside `tests/corpus`, read locally only, never committed.
- **Export discoverability:** a hint on the workbook-loaded screen, top-bar button unchanged (#264).
- **Issues at release:** close #127, #128 and #186 with a note when 0.6.0 ships; leave #84 and #79 open (note 2026-12-11: #84 was found closed at 15:10Z by a change the coordinator did not make; unexplained, probably the owner).
- **Worktrees:** keep `agents-hard-rules` and `corpus-check` (unpushed work lives only there).
- **Closed pipe** with `2>&1 | head`: fix in 0.6.0 (#265).
- **WP7 slice 2 Q2 and Q4:** parked.
- **Style packages:** start B3, B4 and B5, in that order (B3 first; B4 and B5 after it merges). B3 and C5 go into 0.6.0 (owner, later the same day); B4 moved into 0.6.0 too (owner, 2026-12-11 16:15Z, #279); B5 is for 0.6.1 (stacked on B4, #281 and #282). The Tableau check stays the owner's, later; output is stated as schema-valid, not opened in Tableau.
- **Roadmap:** add the screenshots refresh (done: row under "Other open items").
- **After 0.6.0 (owner, 2026-12-11 late):** B5 merges now and ships in 0.6.1 (#281 merged, #282 follows). Work to start now: the bug sweep of the #276 sub-issues, the `style.py` split, docs screenshots that show the layout panel and the Formatting card, and B6 (docs and Tableau check rows). The mirror-script push failure gets a read-only diagnosis only.
- **Product direction (owner, 2026-12-11 late):** the browser app is the first-class interface. After 0.6.1 no new feature track starts without the owner's word (localisation and sets or bins are not started). The Tableau rule stays: a writer may ship as "schema-valid, not opened in Tableau" with the caveat in the notes. The README and roadmap list of R-port gaps is corrected to what is really missing; the rest stays "not yet ported".
- **After 0.6.1 (owner, 2026-12-12):** "Release now" meant 0.6.1 only (published 09:37 UTC). B8 was held on `main` until the owner said to add it to the next release (see below). Next work: a GUI style picker for templates and `template update` carrying the style, in one spec with Q2 and Q4 (#303). Q2 answered "keep as shipped": the shipped writers already treat any present format, Tableau boilerplate included, as explicit, so only tests and wording change; formats bound to a field or set in another scope do not count as present (a count is reported). Q4 answered yes: an opt-in `titles` scope copies title run fonts (name, size, colour, bold, italic, underline; never alignment, never text); style file version 3 only when used. `template update` re-applies a stored style: the style values are stored in the manifest and answers (version 3 only then); owner chose this over the spec's default of printing a note. The picker takes its style from the Styles view or the open workbook. Deleted: 12 finished worktrees and 42 merged remote branches (with restore scripts); closed #82, #268, #39 with a note that the owner's checks passed. Kept: the rewrite backup bundle. Follow-up filed: #302. The owner asked the coordinator to work autonomously until the next release (one time).
- **0.6.2 (owner, 2026-12-12):** "add them to the new release" (B8, slice 4 and the CI retry); version "0.6.x", read as the next patch, 0.6.2; scope "Prepare and publish when green". Published after the release commit's full push CI (13 of 13) was green.
- **After 0.6.2 (owner, 2026-12-13):** "refresh all the stale data; start working on the unfinished work". Done: the sheets-scope corpus comparison (#302, merged #313: 17 of 200 corpus workbooks showed errors that were already there and hidden, the writer adds none of its own), the B7 spec (#312) and the `--live` lookup spec (#311). Owner answers on the specs: build the narrow `lineage --live` (against the spec's own recommendation not to), no NULL profiling, credentials from environment variables only, no GUI button for it; B7 scope list/export/import, opt-in `--include-inline`, the GUI in the same PR, the other spec defaults accepted. Both builds merged the same day (#315, #316); no version or release is chosen, so neither is released. Answers: no Opus review after the release (the coordinator's own pass on 0.6.2 stands); keep the history-rewrite backup; keep the hourly watchdog and tracker schedules.
- **Open issues interview (owner, 2026-12-14):** #275 (second `ci-ok` shown as skipped): remove it, by folding the docs-only path into `ci.yml` and deleting `ci-docs-only.yml`; built and merged as #320, one `ci-ok` per PR, main's push CI green on `2deaad8`. Not yet exercised: a PR that changes only `docs/**/*.png`, a PR that mixes docs and code, and the red path of the new `ci-ok`. #274 (macOS only on release commits): keep the 2026-12-11 policy; issue closed. #79: closed (see the #79 row). #297: stays open until a 403 is actually retried. #273, #263 and #276: close together when the release that contains #316 ships, with a comment saying what was built (the narrow `lineage --live`), what was not (NULL profiling, a GUI button) and that live behaviour is unverified.

## Owner questions still open

Decided questions are not repeated here. Q2 and Q4 were answered by the owner on 2026-12-12 (see "Owner answers recorded"); no question is open.


## Product direction (answered 2026-12-11)

The owner answered the four questions of the earlier proposal (see "Owner answers recorded"): the browser app is first-class; the R-port gaps that remain (tooltips, axes and sorts, actions, calculation complexity, the replication brief) stay "not yet ported"; no next feature track until the owner says; the current Tableau rule stays. What the tool is for, who uses it and what is out of scope is in the README's first lines and the plan pages' non-goals.
