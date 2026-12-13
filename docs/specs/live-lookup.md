# Live lookup (`--live`): SQL Proxy lineage and NULL profiling (issue #273)

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse). Spec only: no code is written by this page. Written 2026-12-13 against `origin/main` at `149dbfb` (the last tag is `v0.6.1`; 0.6.2 is recorded as released in the roadmap). Source issues: #273 (leftovers) and #263 (the owner's feedback on the export). Model for structure and tone: [wp7-4-style-followups.md](wp7-4-style-followups.md). Roadmap row: S1 in [../ROADMAP.md](../ROADMAP.md) ("#273 owner chose a later `--live` lookup (needs a spec, not started)").

Marks: **VERIFIED** = I ran it or grepped it on that commit. **READ** = from code or docs I read, or from public Tableau documentation (source named, fetched 2026-12-13). Nothing below was tried against a Tableau Server or Tableau Cloud: there is no such access here, so every statement about what a server returns is READ from documentation, not VERIFIED.

## 0. Questions for the owner (the coordinator asks; a recommended default for each)

1. **Build anything now?** Default: **no.** Record the limits in the docs (section 5) and keep `--live` parked until a real need and a real site exist. Reason: section 7.
2. **If built later, which part?** Default: **lineage only** (published data source to upstream database and table, through the Metadata API), read-only. NULL profiling is never built as a lookup of metadata (it does not exist there; section 3.3).
3. **NULL profiling at all?** Default: **no.** It needs a query that reads the data (VizQL Data Service or an extract), which moves real values, not metadata, to this machine. That is outside what "static metadata" and the export promise ("everything stays on your machine").
4. **Which commands get `--live`?** Default: **one new command only**, `py-tbparse lineage WORKBOOK --live`. Not the export zip, not the GUI, not `audit`: they stay offline.
5. **Where do credentials come from?** Default: **environment variables only** (`TABLEAU_PAT_NAME`, `TABLEAU_PAT_SECRET`) plus `--server` and `--site` on the command line. No flag that takes the secret, no config file, no GUI field.
6. **A GUI button?** Default: **no.** The GUI is a local web page; a form holding a token adds a place where it can leak.
7. **Do you have a Tableau Server or Cloud site where a throwaway test token is acceptable, and may agents never see it?** Default: **no agent gets a token.** Only the owner runs the live check rows by hand (section 6.4); no result is claimed until the owner reports it.
8. **Is a recorded-fixture test (a fake local server) enough for CI?** Default: **yes**, and the docs say plainly that it proves the client code and not the real server.

## 0.1 Owner answers (2026-12-13)

These replace the defaults above where they differ. Section 7's recommendation not to build is superseded by answer 1.

1. **Build the narrow lineage version now** (the owner chose this over the recommended "document the limits"): one new command `py-tbparse lineage WORKBOOK --live`, read-only, through the Tableau Metadata API, tested only against a fake local server. The export, the GUI, `audit` and `diff` stay offline.
2. **NULL profiling: no**, never from metadata. It stays out of scope.
3. **Credentials: environment variables only** (`TABLEAU_PAT_NAME`, `TABLEAU_PAT_SECRET`). No command-line flag, no config file, no GUI field. The secret is never logged or written.
4. **No GUI button.**
5. **Only the owner runs the live check rows** against a real site; no agent gets a token. CI uses the fake local server, and the docs say it does not prove real-server behaviour.

Not verified, and to be said in the docs and the release note: nothing here has run against a real Tableau Server or Cloud site.

## 1. What the issue asks, and what is true today

#263 listed two rows the owner could not get from the export: "Physical field-to-table lineage: Limited by SQL Proxy connection" and "Actual data NULL profiling: Outside static metadata scope". #273 asks to record what the tool can and cannot say, and to decide whether anything is worth building. This page does both.

### 1.1 What the tool says about a SQL Proxy connection today

- READ (`docs/template-next-plan.md`, section on published data sources): a published data source appears in a workbook as `<connection class='sqlproxy'>` with a `repository-location` and a `caption`. The workbook holds **no physical columns of its own** for it: the fields are the ones the published source exposes, with names (and, in the metadata records, the types Tableau records), but no database, schema or table behind them. That plan page also says no `sqlproxy` workbook is in the corpus.
- VERIFIED (grep of `tests/` for `sqlproxy`, no hit): no test fixture contains a `sqlproxy` connection. The only code that names the class is `py_tbparse/sanitize.py` (the "synthetic data" step skips such a datasource with the reason "published data source", READ) and the connection registry notes in `AGENTS.md` ("`sqlproxy` ... not in the corpus").
- READ (`py_tbparse/published.py`): `extract_published_refs` is a heuristic; it flags a datasource as "likely published" from `hasconnection=false` or markers such as `catalog-id` or `content-url`. It does not read the server or the published source.
- READ (`py_tbparse/templates.py`, `datasources.py`): "physical" lineage in this tool means the metadata record's `parent-name` (the table) and `remote-name` (the column) inside the workbook. For an embedded data source over a database table these are in the file. For a `sqlproxy` datasource they describe the published source's own exposed columns, not the database behind it, so the field-to-table lineage stops at the published data source's door.
- VERIFIED (grep of `py_tbparse/*.py`): the package has **no outbound network code**. `urllib.parse` is used only to build and parse local URLs, and `socket` appears only in the local web page's server (`webgui.py`). Offline is the shipped behaviour, not only a promise.

So the honest sentence for the docs: "For a workbook that uses a published data source, py-tbparse reports the fields the workbook sees and the name of the published source. It cannot tell which database table a field comes from, because the workbook does not contain that. Only the server knows."

### 1.2 Why the workbook cannot say more (READ)

The `.twb` is a client-side file. For a published source, Tableau stores a reference and the exposed field list, not the upstream connection. The upstream database, schema and table live in the published data source on the server (and in the server's metadata index). That is why #263 called it "limited by SQL Proxy connection". It is not a bug in the parser, and no offline change fixes it.

## 2. What Tableau can return (all READ; sources named)

### 2.1 Metadata API (lineage)

- Source: [Metadata API getting started](https://help.tableau.com/current/api/metadata_api/en-us/docs/meta_api_start.html) and [the data model page](https://help.tableau.com/current/api/metadata_api/en-us/docs/meta_api_model.html).
- One GraphQL endpoint, `/api/metadata/graphql`, POST or GET. Same authentication and token as the REST API.
- Tableau Cloud: on automatically for sites with Data Management. Tableau Server: installed but **off by default**; a server admin turns it on with the TSM command line (it restarts some services). Tableau Server also needs the REST API not disabled.
- Results are scoped to the permissions of the signed-in user: content they cannot see is not returned, and an empty answer is not proof that no lineage exists.
- Lineage is exposed through `upstream*` and `downstream*` fields. The `Column` type (source: [Column reference](https://help.tableau.com/current/api/metadata_api/en-us/reference/column.doc.html)) has `upstreamTables`, `upstreamDatabases`, `upstreamColumns`, `upstreamDatasources`, `upstreamFields`, `remoteColumn`, `remoteType` and `isNullable`. The data model page says a workbook's upstream databases are only those whose fields are used in one of its sheets.
- So the Metadata API can answer: "published data source D, column C: which database table and column is it from?" That is exactly the lineage the export lacks.

### 2.2 NULL profiling is not there (READ)

- The `Column` type's only profile-like fields are `remoteType`, `isNullable` (a declared property of the column, not a count of NULL values), `hasActiveWarning` and data quality warnings. The reference page lists no value statistics, no NULL count, no row count, no sample values. The data model page says nothing about data values.
- Therefore: **the Metadata API cannot give NULL profiling.** `isNullable` must never be shown as "has NULLs".
- Getting a NULL count needs a query on the data itself. Public options exist (the VizQL Data Service `query-datasource` call, [VDS docs](https://help.tableau.com/current/api/vizql-data-service/en-us/); it works on published data sources, needs Tableau Cloud or Tableau Server 2025.1 or later, and the user needs the API Access capability on the data source), but that returns real data values from the customer's database through a server query that costs server and database load. I did not read the VDS reference in detail; this page claims nothing about its request shape.

### 2.3 REST API (sign in, and the rest)

- Sign in with a personal access token (PAT): `POST /api/{version}/auth/signin` with the token name, the token secret and the site's content URL; the answer carries a session token used on later calls (READ from Tableau's REST API and PAT documentation; I did not re-fetch the sign-in reference page, so the exact JSON keys are not claimed here).
- PAT facts (source: [Tableau Cloud help, personal access tokens](https://help.tableau.com/current/online/en-us/security_personal_access_tokens.htm)): the secret is shown once and Tableau stores only a hash; a token expires after 15 days unused and otherwise follows the site setting (1 to 365 days); users create their own tokens; on sites activated in 2023.2 or later creation is off by default; **only one session per token**, so signing in again with the same token ends an earlier session (a second tool or a second run using the same token can log the first one out); a PAT session has the same access as its owner; a token is revoked when the user's authentication method changes. Tableau Server's PAT rules were not read separately.
- The REST API can also list a workbook's data source connections, but that gives the connection of the published source (server, port), not column-level lineage. Not needed for this spec.

## 3. Scope

### 3.1 Builds (only if the owner says yes to question 1; none of it now)

One new command, `py-tbparse lineage WORKBOOK --live --server URL --site NAME`:
- Reads the workbook offline as today, finds the `sqlproxy` datasources (their `repository-location`, `caption` and field names).
- Signs in with a PAT from the environment, queries the Metadata API **read-only** for each published data source named in the workbook, and writes a table: `datasource`, `field`, `upstream_database`, `upstream_table`, `upstream_column`, `source` (`workbook` or `server`), `status` (`found`, `not_found`, `no_permission`, `not_enabled`).
- Output goes through the safe output writer (`_output.py`): refuses to overwrite (exit 5).
- Says in the first line of the output that the lineage came from a server at a given time, with `generated_at` and the server host only (never the token name).

### 3.2 Does not build

- Any NULL, blank, distinct or row-count profiling (section 2.2). The two #263 rows stay documented as "not available offline; not available from metadata".
- Any call by default, on import, in the GUI, in the export zip, in `audit`, in `diff` or in pre-commit.
- Any write to the server (publish, update, delete): the client is read-only by construction (only the sign-in POST and read queries are in its allow list; section 4.5).
- A stored token, a config file with a secret, a keyring or OS credential integration.
- Following redirects to another host, a proxy configuration of its own, or retrying beyond the cap in section 4.4.
- A claim that the result is right in Tableau: it is what a server's index said, with the user's permissions.

## 4. Behaviour

### 4.1 Offline first

Without `--live` the command (and every other command) does exactly what it does today and opens no socket. `--live` is an explicit opt-in per run: there is no environment variable or setting that turns it on, and the GUI never offers it. If `--live` is given but `--server` or a token is missing: exit 2 (usage), nothing sent.

### 4.2 Inputs

- `--server https://...` (https only; `http://` is refused with exit 5 unless `--allow-insecure` is given, default off), `--site` (the site's content URL; empty for the default site on Tableau Server).
- Token name and secret from `TABLEAU_PAT_NAME` and `TABLEAU_PAT_SECRET`. No `--token` or `--secret` flag exists, because a flag shows up in shell history and process lists (general practice).
- `--timeout SECONDS` (default 20, per request; maximum 120), `--max-datasources N` (default 25), `--delay SECONDS` between requests (default 0.5).

### 4.3 Flow

1. Parse the workbook offline; list the `sqlproxy` datasources. If none, say so and exit 0 without any network call.
2. Print what will be contacted (host, site, the number of data sources) and ask nothing: the opt-in flag is the consent.
3. Sign in once (one request). One session per token (section 2.3): the command never runs two sign-ins in parallel.
4. One GraphQL query per published data source (a small page size, no unbounded loops; follow `pageInfo` only up to a hard page cap).
5. Sign out (best effort; a failure to sign out is a warning, not an error).
6. Write the table; print the counts.

### 4.4 Network politeness

Timeouts on every request (connect and read). At most **2 retries**, only on a connection error or an HTTP 5xx, with backoff (1 s, then 3 s). **Never retry** a 401, 403, 404 or 429: a 429 stops the run and reports it (this repo's rule: do not work around blocks). A per-run request cap (default 100). Identify the client with `User-Agent: py-tbparse/<version> (+https://github.com/DDSNA/py-tbparse)` and nothing about the user or the workbook. Nothing is requested at import time; the network code is imported lazily inside the command.

### 4.5 Allow list

The client may send exactly: the sign-in POST, the GraphQL POST to `/api/metadata/graphql`, and the sign-out POST. A test asserts that no other method or path can be built by the client class. Only the Python standard library is used (`urllib`), so no new dependency.

### 4.6 Failure modes and exit codes

Codes follow `ExitCode` and the precedence in `py_tbparse/errors.py` (3, 2, 4, 5, 6, 7, 1, 0; READ).

| Situation | Exit | Message gist |
| --- | --- | --- |
| Everything found, or no `sqlproxy` datasource in the workbook | 0 | counts |
| Run finished and some data sources have `not_found` or `no_permission` | 1 | a finding: lineage is incomplete |
| Missing `--server`, missing token variables, bad option | 2 | what to set (names of the variables only, never their values) |
| Unexpected error in the client | 3 | crash; the report never includes request headers or bodies |
| Workbook unreadable | 4 | as today |
| Sign-in refused (401), server says forbidden, output file exists, `http://` without the flag | 5 | refused; nothing written for the output |
| Server answer is not the shape expected (not JSON, a missing key, a schema change) | 6 | integrity: we could not trust the answer; nothing written |
| Some data sources answered, then a timeout, 429 or 5xx stopped the run | 7 | partial: the table has the rows it got and says which are missing |
| Metadata API not enabled (Tableau Server default) | 5 | refused, with the sentence "ask the server admin to enable the Metadata API" |

A token that expired or was revoked is a 401, reported as exit 5 with a short hint; the message never prints the token name or secret.

## 5. Security

- **Never stored, never logged, never in output:** the token secret, the token name, the session token returned by sign-in, the `Authorization`/`X-Tableau-Auth` header, and request or response bodies of the sign-in call. They are read from the environment into memory for the run only.
- Errors and `--verbose` output redact: a test feeds a fake server that echoes the secret in an error body and asserts the secret appears nowhere in stdout, stderr, the log or the output file.
- The output file holds lineage (database and table names), which can itself be sensitive; the docs say so in the same words the export uses ("treat it like the workbook itself").
- No credentials from the workbook are used (a `.twb` holds none; the connection registry already refuses `username`/`password`, READ in `AGENTS.md`).
- TLS verification stays on; there is no flag to turn it off. Redirects to another host are not followed.
- The GUI never gets this feature, so the local web page never has to hold a token.
- Agents and CI never receive a real token (question 7). Live check rows are run by the owner.

## 6. Tests

### 6.1 Without a real server (CI, always on)

- A **local fake server** (`http.server` on 127.0.0.1, port 0) in `tests/`, serving recorded **hand-written fixtures** shaped like the documented Metadata API answers (`tests/fixtures/live/*.json`). The fixtures are written from the documentation in section 2, so they prove that the client parses what the docs say, not what a real server sends. Each fixture file says so in a `_note` key.
- Cases: found; `not_found`; empty list (no permission); 401; 403; 404; 429 (no retry, exit 7 or 5 as in the table); 500 then 200 (one retry used); 500 three times (cap); timeout (a fake that sleeps; the test uses a short `--timeout`); not-JSON body (exit 6); a missing key (exit 6); Metadata API not enabled; redirect to another host (not followed).
- Allow-list test, secret-redaction test, `http://` refusal test, "no network at import" test (import the package with `socket.socket` patched to raise), and "no `--live`, no socket" test for every command that exists.
- Exit-code docs test: the new rows are added to the table that `tests/` already compares with `ExitCode` (READ: the roadmap lists such a test, #254).

### 6.2 Offline tests of the offline part

- A hand-made `sqlproxy` workbook fixture (none exists today; VERIFIED section 1.1), written to match what Tableau writes as far as the plan pages describe it. Labelled "hand-made, not from Tableau" in its name and in the docs.

### 6.3 What the tests do not prove

That a real Tableau Server or Cloud answers like the fixtures; that the query is accepted by every Tableau version; that permissions behave as documented; that PAT sign-in works on the owner's site.

### 6.4 Live check rows (owner runs by hand; no result claimed here)

New rows for `docs/tableau-check.md` if this is ever built: (1) sign-in with a PAT on a Cloud site and on a Server site; (2) a workbook with a published data source over a database table: the lineage table matches what the Catalog or "Data Lineage" tab shows; (3) a user without permission gets `no_permission`; (4) Metadata API disabled on Server gives exit 5 and the message; (5) the token appears nowhere in the saved log.

## 7. Recommendation

**Do not build `--live` now.** Reasons:
1. **The value is narrow.** Only workbooks that use published data sources benefit, and only the field-to-table lineage; the owner's two #263 rows are both "nice to have" and the first is already answered inside the workbook for embedded sources.
2. **NULL profiling cannot be built from metadata** (VERIFIED by reading Tableau's `Column` reference, section 2.2). Building it means querying data, a different product with a different risk.
3. **It cannot be verified here.** No server, no site, no token, no `sqlproxy` workbook in the corpus. A feature whose only tests are fixtures written from documentation is a guess that looks tested.
4. **It breaks the tool's strongest promise** (nothing leaves your machine; no network code, VERIFIED) and adds a credential to handle, which is the biggest new risk in the whole project.
5. **The cost is real**: a client, a fake server, redaction tests, five check rows and ongoing upkeep against two Tableau products and many versions.

What to do instead (cheap, docs and one test; no code path to a network):
- Write the sentence in section 1.1 into `docs/audit.md` and `docs/cli.md` (where `field-usage` says its `table` column is empty for some fields), so the #263 row has a stated reason.
- Add one offline improvement if the owner wants it: make `published-refs` or the export `README.md` say, for each `sqlproxy` datasource, "lineage stops here: published data source `<caption>` on `<repository-location>`", so the user knows where to look in Tableau's Catalog.
- Revisit only if the owner (a) has a site and a safe way to test, and (b) says users ask for it. Then build the narrow version in section 3.1, nothing more.

## 8. Docs list (if built; today only the first two are proposed)

- `docs/audit.md`, `docs/cli.md`: the "lineage stops at a published data source" sentence and the NULL-profiling statement.
- `docs/export.md` equivalent (the export page and the zip `README.md`): the same two sentences.
- `docs/ROADMAP.md` (coordinator): #273 row says "decided: not built; limits documented" or "built narrow `--live`", per the owner's answer.
- If built: `docs/cli.md` (the `lineage` command, flags, environment variables, exit-code rows), `docs/api.md` (stays internal, like `export`), a new `docs/live-lookup.md` for users (what is sent, what is never stored), `docs/tableau-check.md` (section 6.4 rows), `SECURITY` wording in `README.md` if the README has one, `AGENTS.md` (the lazy-import rule and the allow list).

## 9. Risks

- **Fixtures drift from reality** (section 6.3): mitigated only by the owner's live rows.
- **One session per token:** two runs, or a run and another tool, log each other out; document it and never parallelise.
- **Version spread:** the Metadata API differs across Server versions and is off by default; "not_enabled" must be a clear message, not a crash.
- **Empty result misread as "no lineage":** permission scoping (section 2.1) means empty may mean "not allowed"; the status column keeps these apart where the API lets us, and the docs say it cannot always.
- **Token leaks:** logs, tracebacks, shell history, CI logs; mitigated by environment-only input, redaction tests, and no agent holding a token.
- **Scope creep to profiling:** the NULL row will be asked for again; the answer is section 2.2.
- **Unverified premise:** the owner's note "limited by SQL Proxy connection" has not been checked in Tableau, and this spec has not seen a real `sqlproxy` workbook (issue #273 says "nothing here is verified in Tableau"; still true).

## 10. Not verified by this page

- Anything about a real Tableau Server or Cloud response; the exact sign-in request and response keys; the exact GraphQL query text (this page names fields from the `Column` reference only and gives no query).
- That a `sqlproxy` workbook looks as the plan page describes (no sample in the repo).
- The VizQL Data Service request shape and limits beyond the search summary.
- Tableau Server PAT rules (only the Cloud page was read).
- That `isNullable` and `remoteType` behave for published sources as their names suggest.
