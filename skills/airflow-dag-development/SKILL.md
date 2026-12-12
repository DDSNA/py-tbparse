---
name: airflow-dag-development
description: Develop Apache Airflow 3.x DAGs following current best practices, with data warehouse integration (Snowflake, BigQuery, Postgres, Redshift, Databricks, dbt). Use when authoring, reviewing, refactoring, or testing Airflow DAG code.
---

# Airflow DAG development (Airflow 3.x)

Target: **Apache Airflow 3.x** (latest stable line, 3.4 as of late 2026). Airflow 2.x reached
end of life on 2026-04-22 — do not author for 2.x unless the target deployment pins it, and if
so, follow the 2.x notes in `references/warehouse-integration.md`.

## Quick migration notes (2.x → 3.x)

- Import the authoring surface from one SDK: `from airflow.sdk import dag, task, Asset, Variable`,
  not `from airflow.decorators import dag, task` (2.x) and not `from airflow import DAG`.
- `schedule=` replaces `schedule_interval=`; it accepts cron strings, `timedelta`, `timetables`,
  or `Asset` objects for asset-driven scheduling.
- `execution_date` is gone; use `logical_date` / `data_interval_start` / `data_interval_end`.
- Tasks talk to the scheduler through the Execution API; task code must not assume it shares a
  filesystem or DB session with the scheduler.
- DAG versioning, the React UI, and `airflow dags test` are first-class.

## Core workflow

1. **Clarify the contract.** What triggers the DAG (schedule, assets, manual, API)? What is the
   unit of work per run (one logical date, one partition, one file)? What is the recovery story
   (retry, re-run whole run, backfill)?
2. **Design for idempotency and incrementality first** (see rules below) — retrofitting these is
   the most expensive change in Airflow code.
3. **Write the DAG with the TaskFlow API**, one task per logical step, warehouse access through
   connections and hooks (see `references/warehouse-integration.md`).
4. **Test like CI does**: parse check, `airflow dags test`, unit-test callables as plain functions.
5. **Review checklist** (below) before declaring done.

## Hard rules

### Top-level code is scheduler code

The scheduler parses DAG files on every heartbeat. At module top level: imports, decorators,
static defaults only. Never query a database, call an API, read a file, or call `Variable.get` /
`Connection.get` outside `@task` bodies or `template` fields. This is the #1 cause of slow
schedulers.

### Idempotency

A re-run of the same DAG run with the same inputs must produce the same result. Concretely:

- Scope every read and write by the run's interval: use `data_interval_start`/`data_interval_end`
  (or `ds`) in object keys, file names, SQL `WHERE` clauses — never "latest available data".
- Load warehouse rows with `MERGE`/`INSERT OVERWRITE`/`DELETE+INSERT` on a business key + interval,
  not blind appends.
- Never mutate state in a way that a retried task cannot repeat (e.g. append + retry = duplicates).

### Orchestrate, don't execute

Airflow coordinates; the work happens in the target system. Push computation into the warehouse
(`INSERT ... SELECT`, dbt models, stored procedures) or into Spark/containers. Do not pull large
data through XCom or through the scheduler to transform it in Python — XCom is for metadata
(row counts, paths, IDs), with a small size limit.

### Configuration and secrets

- Credentials live in Airflow **Connections**, referenced by connection id; values come from env
  vars or a secrets backend — never in code, never in Variables for secrets.
- Environment differences (dev/stage/prod tables, URLs) enter through `params`, environment
  variables, or connection ids — not `if env == "prod"` branches scattered in tasks.

## Canonical TaskFlow skeleton

```python
"""Daily incremental load: source DB -> object storage -> warehouse."""
from __future__ import annotations

from datetime import datetime, timedelta

from airflow.sdk import dag, task

WAREHOUSE_CONN = "warehouse_prod"
SOURCE_CONN = "source_app_db"


@dag(
    dag_id="sales_daily_load",
    schedule="0 2 * * *",
    start_date=datetime(2026, 1, 1),   # first interval you actually want data for
    catchup=False,                     # True only if the pipeline is designed for backfill
    max_active_runs=1,                 # prevents overlapping warehouse merges
    default_args={
        "retries": 2,
        "retry_delay": timedelta(minutes=5),
        "owner": "data-platform",
    },
    tags=["sales", "warehouse", "daily"],
    doc_md=__doc__,
)
def sales_daily_load():
    @task
    def extract(**context) -> str:
        """Pull one interval's rows from the source into object storage; return the path."""
        # Heavy/optional imports go INSIDE the task, not at module top level.
        from airflow.providers.postgres.hooks.postgres import PostgresHook

        interval_start = context["data_interval_start"].isoformat()
        interval_end = context["data_interval_end"].isoformat()
        # ... parameterized query on the interval, write partitioned output ...
        return path  # metadata only, not data

    @task
    def load(path: str, **context) -> int:
        """Load the extracted partition into the warehouse (idempotent merge)."""
        from airflow.providers.snowflake.hooks.snowflake import SnowflakeHook

        hook = SnowflakeHook(snowflake_conn_id=WAREHOUSE_CONN)
        # MERGE on (business_key) for the interval -> safe on retry
        return rows_loaded

    @task
    def validate(path: str, rows: int) -> None:
        if rows == 0:
            raise ValueError(f"no rows loaded from {path}")

    path = extract()
    rows = load(path)
    validate(path, rows)


sales_daily_load()
```

## Best practices

- **TaskFlow API** (`@dag`/`@task`) over classic operators for Python work; classic
  `*Operator` classes are still right when one exists (SQL, sensors, transfer operators).
- **Schedule with assets when dependencies are data-driven**: producer DAGs emit
  `Asset("uri")` via outlets; consumer DAGs use `schedule=Asset(...)` — no cron guessing.
- **`catchup=False` by default**; enable catchup only for pipelines designed to backfill
  interval-by-interval.
- **Retries + `retry_delay` on every task**; set SLAs/alerts at the DAG level; prefer task
  retries over workflow-level "restart everything".
- **Dynamic task mapping** (`.expand()`) for per-partition/per-file fan-out instead of
  dynamically generating many nearly-identical DAGs.
- **Deferrable operators/sensors** (`deferrable=True`) for long waits (sensors on files, jobs,
  data arrival) — frees worker slots.
- **Task groups** to structure DAGs with more than ~10 tasks; keep the graph readable.
- **One DAG = one unit of scheduling and recovery.** Don't fuse unrelated pipelines; don't
  split tightly-coupled steps across DAGs joined by sensors where one DAG would do.
- **DAG ids**: lowercase snake_case, stable, team-prefixed (`sales_daily_load`), and never
  renamed without a migration plan.
- **Timeouts**: `execution_timeout` on tasks that can hang; `dagrun_timeout` on the DAG.
- **Avoid cross-DAG dependencies** (`TriggerDagRunOperator`, `ExternalTaskSensor`) unless the
  ownership boundary genuinely requires them; prefer assets or one DAG.

## Testing

- **Parse/import check in CI**: `airflow dags import --subdir dags/` (or import the module in
  pytest) so a bad top-level line can't reach prod.
- **Unit-test task callables as plain functions** — TaskFlow bodies are just functions; mock
  hooks, pass explicit arguments.
- **`airflow dags test <dag_id> <date>`** runs the whole DAG locally for one logical date —
  the pre-deploy smoke test.
- **Test idempotency explicitly**: run the same logical date twice against a scratch schema and
  assert the warehouse contents did not change.

## Review checklist

- [ ] No DB/API calls, `Variable.get`, or file I/O at module top level
- [ ] Every read/write scoped by `data_interval_*`; no "latest data" reads
- [ ] Warehouse writes are idempotent (MERGE / overwrite-by-partition)
- [ ] Secrets only via Connections; per-env values via params, not branches
- [ ] `retries`, `retry_delay`, and `execution_timeout` set
- [ ] `catchup` is a deliberate choice; `max_active_runs` considered
- [ ] XCom payloads are metadata, not data
- [ ] Import-check + `dags test` pass; callables unit-tested

## Warehouse integration

See `references/warehouse-integration.md` for provider packages, `SQLExecuteQueryOperator`
usage, incremental load patterns, dbt (Cosmos) integration, and lineage.
