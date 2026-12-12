# Data warehouse integration with Airflow 3.x

Companion to `SKILL.md`. Covers connections, SQL execution, incremental load patterns,
per-warehouse providers, dbt, and lineage.

## Principles

1. **Credentials live in Airflow Connections** (admins manage them; values from env vars or a
   secrets backend). DAG code references only the connection *id*.
2. **The warehouse does the work.** Wherever possible issue set-based SQL (`INSERT ... SELECT`,
   `MERGE`, `COPY`/`COPY INTO`/`LOAD DATA`) instead of row-by-row Python.
3. **Every load is scoped to the run's data interval and is idempotent** — a retried task must
   not duplicate rows. See SKILL.md "Idempotency".
4. **Sizing belongs to the operator/hook config** (warehouse name, pool, slot usage), not to
   sleep loops.

## Connection setup (per warehouse)

| Warehouse | Provider package | Connection id type | Typical hook |
|---|---|---|---|
| PostgreSQL | `apache-airflow-providers-postgres` | `postgres://...` | `PostgresHook` |
| Snowflake | `apache-airflow-providers-snowflake` | `snowflake://...` | `SnowflakeHook` |
| BigQuery | `apache-airflow-providers-google` | `google_cloud_platform` (service account) | `BigQueryHook` |
| Redshift | `apache-airflow-providers-amazon` | `redshift://...` | `RedshiftDataAPIServiceHook` / `RedshiftHook` |
| Databricks | `apache-airflow-providers-databricks` | `databricks://...` | `DatabricksHook` |
| Generic JDBC/ODBC | `apache-airflow-providers-common-sql` + driver | as configured | `DbApiHook` |

Install providers as extras and pin them together with the Airflow version; provider majors are
coupled to Airflow constraint files.

## Executing SQL: prefer one operator

For plain warehouse statements use
`SQLExecuteQueryOperator` (`apache-airflow-providers-common-sql`) instead of per-warehouse
operators when the query is static; use the warehouse-specific hook when you need results in
Python (row counts, query results) or warehouse-specific features (BigQuery jobs, Databricks
run submission).

```python
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

merge = SQLExecuteQueryOperator(
    task_id="merge_orders",
    conn_id="warehouse_prod",
    sql="sql/merge_orders.sql",          # templated file, not inline string
    parameters={"interval_start": "{{ data_interval_start }}",
                "interval_end": "{{ data_interval_end }}"},
)
```

- Keep SQL in `.sql` files (templated and reviewable); keep Python in tasks.
- Parameters/templating over string concatenation — never f-string user data into SQL.
- Split DDL vs DML vs validation into separate tasks so failures are diagnosable and retries
  are narrow.

## Incremental load patterns (idempotent by construction)

**Merge (upsert) — default choice for most warehouses:**

```sql
merge into analytics.orders as t
using staging.orders_{{ ds }} as s
  on t.order_id = s.order_id
when matched and s.updated_at >= t.updated_at then update set ...
when not matched then insert (...);
```

**Partition overwrite** — for date-partitioned tables (BigQuery, Snowflake micro-partitions,
Redshift dist/sort keys): replace only the interval's partition
(`INSERT OVERWRITE`/`COPY INTO` with `TRUNCATE` of the partition) — re-running is safe because
the partition is replaced wholesale.

**Delete + insert inside one transaction** — for warehouses without `MERGE`; delete the
interval's rows then insert, committed atomically.

**Full snapshot + swap** — for small dimension tables: build `target_next`, then atomic
`ALTER TABLE ... SWAP`; only for tables small enough that full rebuilds are cheap.

Anti-patterns: blind `INSERT` appends (duplicates on retry), `TRUNCATE` + full reload of large
fact tables on every run, "process everything newer than last run" (non-deterministic on
re-runs — always bound by the interval).

## Databricks / Spark workloads

Use `DatabricksRunNowOperator` / `DatabricksSubmitRunOperator` (or the `DatabricksTaskGroup`)
against a job cluster; Airflow submits and monitors, Spark does the work. Long-running jobs:
`deferrable=True` polling mode. Pass the run's interval as job parameters.

## dbt integration

Preferred: **Astronomer Cosmos** (`astronomer-cosmos`) — renders a dbt project as a real Airflow
task group with per-model tasks, retries, and lineage:

```python
from cosmos import DbtTaskGroup, ProjectConfig, ProfileConfig, ExecutionConfig
from cosmos.profiles import SnowflakeUserPasswordProfileMapping

dbt_sales = DbtTaskGroup(
    group_id="dbt_sales",
    project_config=ProjectConfig("/usr/local/airflow/dbt/sales"),
    profile_config=ProfileConfig(
        profile_name="sales",
        target_name="prod",
        profile_mapping=SnowflakeUserPasswordProfileMapping(
            conn_id="warehouse_prod",
            profile_args={"database": "ANALYTICS", "schema": "DBT_SALES"},
        ),
    ),
    execution_config=ExecutionConfig(dbt_executable_path="/usr/local/bin/dbt"),
)
```

- Connection id in the profile mapping — dbt never gets credentials from code.
- Cosmos vs `BashOperator("dbt run")`: Cosmos for observability per model; BashOperator is
  acceptable for small projects or when task-per-model fan-out is unwanted.
- dbt tests become tasks; keep tests in the DAG so bad data blocks downstream loads.
- Warehouse-native dbt runners (dbt Cloud jobs via `dbtCloudRunJobOperator`) when the team runs
  dbt Cloud; then Airflow only triggers and monitors.

## Lineage and data quality

- Enable **OpenLineage** (`apache-airflow-providers-openlinage`) for automatic task-level
  lineage to a lineage backend (Marquez, DataHub, OpenMetadata); warehouse providers emit
  dataset-level lineage.
- Encode **data quality gates as tasks** (row counts vs source, freshness checks, dbt tests,
  `Great Expectations`/`Soda` operators) between load and publish steps, so failures stop
  promotion rather than being reported after the fact.
- Register produced tables as **Assets** (`Asset("warehouse://analytics/orders")`) so downstream
  DAGs schedule on data availability instead of cron offsets.

## Airflow 2.x compatibility notes (only when the deployment pins 2.x)

- Imports: `from airflow.decorators import dag, task`; assets are `Dataset` (`schedule=[dataset]`,
  `outlets=[dataset]`), not `Asset`.
- `Dataset` → renamed to `Asset` in 3.x; `schedule` in 2.4+ already replaces
  `schedule_interval`.
- Some providers' deferrable support and Cosmos features assume recent 2.x; pin provider
  versions with the 2.x constraint file.
- 2.x is EOL (2026-04-22) — plan the 3.x migration rather than new 2.x investment.
