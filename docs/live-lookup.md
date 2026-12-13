# Live lineage (`lineage --live`)

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse). Issue [#273](https://github.com/DDSNA/py-tbparse/issues/273). The design and the owner's answers are in [specs/live-lookup.md](specs/live-lookup.md).

**Status: built, never run against a real Tableau Server or Tableau Cloud site.** Every test talks to a fake server on 127.0.0.1 that answers from hand-written fixtures written from Tableau's public documentation. That proves the client code parses those shapes and handles the failures listed below. It does **not** prove that a real server answers like the fixtures, that the query is accepted by every Tableau version, that permissions behave as documented, or that sign-in with a personal access token works on your site. The owner's check rows are in [tableau-check.md](tableau-check.md#live-lineage-only-the-owner-needs-a-tableau-site-and-a-throwaway-token); none has been run.

## What it is for

A workbook that uses a **published data source** holds the fields it sees and the name of the source, not the database behind it. For such a workbook py-tbparse can say which fields it sees, but not which database table a field comes from; only the server knows. `py-tbparse lineage WORKBOOK --live` asks the server's Metadata API, read-only, and fills that in. This is what py-tbparse says offline too: the limit is in the workbook file, not in the parser.

It is one command. The export, the GUI, `audit`, `diff` and every other command stay offline and never open a connection. There is no GUI button.

## Use

```bash
export TABLEAU_PAT_NAME='my-token'          # a Tableau personal access token
export TABLEAU_PAT_SECRET='...'             # (put it in your shell, never on the command line)
py-tbparse lineage sales.twb --live --server https://tableau.example.com --site mysite -o lineage.csv -f csv
py-tbparse lineage sales.twb                # offline: lists the published data sources and fields, every row not_queried
```

| Option | Meaning |
| --- | --- |
| `--live` | Ask the server. Without it nothing is sent anywhere. There is no setting or variable that turns it on. |
| `--server URL` | `https://` address of Tableau Server or Tableau Cloud. A URL with a user name, password, query or fragment is refused. |
| `--site NAME` | The site's content URL (empty for the default site of Tableau Server). |
| `--timeout S` | Seconds per request (default 20, at most 120). |
| `--delay S` | Seconds between requests (default 0.5). |
| `--max-datasources N` | Refuse a workbook with more published data sources (default 25). |
| `--max-requests N` | Stop after this many requests (default 100). |
| `--api-version V` | REST API version used for sign-in (default 3.21). |
| `-f table\|csv\|json`, `-o FILE` | As the other commands. `-o` never replaces a file. |

The output has one row per workbook field and upstream column: `datasource`, `field`, `upstream_database`, `upstream_table` (with the schema in front when the server gives one), `upstream_column`, `source` (`server` for a row the server answered, `workbook` for one it did not) and `status`:

- `found`: the server named the upstream column.
- `no_upstream`: the server knows the field but records no upstream column (a calculation, for example).
- `not_found` on a field: the server's data source has no field of that name. On a whole data source: the server returned no data source of that name, **or this user may not see it**: the API does not always tell these apart (an empty answer is not proof that no lineage exists).
- `no_permission`: the server said so in a way the client recognises. This was written from documentation and is a guess about real answers.
- `ambiguous`: the server returned more than one data source with that name; nothing is picked.
- `not_queried`: nothing was sent for it (offline, or the run stopped before it).

The first line of a table or CSV (and the `server` and `generated_at` keys of JSON) says that the lineage came from a server, which host (never the token name) and when. The data source is looked up by its caption in the workbook (else the id of its repository location). A workbook caption that differs from the server's name will not match.

## Exit codes

0 every published data source was found, or the workbook has none (then nothing is sent). 1 a data source is `not_found`, `no_permission` or `ambiguous`. 2 usage (no `--server`, token variables not set, a live option without `--live`). 3 a crash, or the network stopped before any answer. 4 the workbook cannot be read. 5 refused: `-o` exists, an `http://` server, sign-in refused (401, 403, 404), the Metadata API is off ("ask the server admin to enable the Metadata API") or refused, a 429 before any answer. 6 the answer was not JSON or not the shape expected: nothing is written. 7 the run stopped after some data sources answered (a 429, a timeout, a 5xx that survived the retries, the request cap, the page cap): the table is written and the rest say `not_queried`. Precedence as in [cli.md](cli.md#exit-codes). An empty or missing field in the answer for one field is not an error.

## What is sent, and what is never done

- The client can send exactly three requests: the sign-in POST, one GraphQL POST per data source (plus one per page of 200 fields, at most 20 pages) to `/api/metadata/graphql`, and the sign-out POST. Any other method or path raises an error before anything is sent (a test checks this). It reads metadata only: the query names no data values, and the Metadata API has no NULL counts, so there is no NULL profiling. `isNullable` is not shown, because it does not mean a column has NULLs.
- Retries: at most 2, only for a connection error, a timeout or a 5xx, after 1 s and 3 s. A 401, 403, 404 or 429 is never retried; a 429 stops the run.
- One request at a time. A token has one session, so signing in again ends another session of the same token: do not run two lineage commands, or another tool, with one token at once.
- `User-Agent: py-tbparse/VERSION (+https://github.com/DDSNA/py-tbparse)` and nothing about you or the workbook. No redirect is followed (a redirect is refused). TLS verification stays on and cannot be turned off. The standard proxy environment variables apply as for any Python program; py-tbparse has no proxy setting.
- `http://` is refused for every host. For tests only, `http://127.0.0.1` is allowed when the environment variable `PY_TBPARSE_LIVE_TEST_ALLOW_HTTP_LOOPBACK=1` is set; it allows no other host.

## The token

It comes **only** from `TABLEAU_PAT_NAME` and `TABLEAU_PAT_SECRET`. There is no flag, no config file and no GUI field. It is held in memory for the run. The token name, the secret and the session token are never printed, logged or written; the sign-in call's body and the response bodies are not put in any message; an error message from the server is never copied; and every message is scrubbed of the token values before it is printed. An unexpected error prints the exception type, the scrubbed message and only file, line and function of each frame, with no source lines, no local values and no chained cause. The tests feed a fake server that echoes the token name, the secret and the session token in its error bodies and check that none reaches stdout, stderr, the log or the output file.

The output holds database and table names, which can be sensitive: treat it like the workbook itself.

Only the owner runs the live check rows; no agent holds a token and CI never has one.

## Not built

Any NULL, blank, distinct or row-count profiling; a GUI button; the export, `audit` or `diff` calling a server; a stored token, a keyring or a token flag; writing to the server; following redirects; turning off TLS verification; a `--verbose` log of requests.

## Not verified

Everything about a real server: the sign-in request and response keys and the REST API version (written from memory of the documentation), the GraphQL query (`publishedDatasourcesConnection`, `fieldsConnection`, `ColumnField`, `columns { table { database } }`, written from the Metadata API reference, not run), the permission-error shape, how a server where the Metadata API is off answers (assumed 404), and that a published source's fields appear under the same names as in the workbook.
