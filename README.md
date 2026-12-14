# pipetriage

[![PyPI](https://img.shields.io/pypi/v/pipetriage)](https://pypi.org/project/pipetriage/)
[![CI](https://github.com/shaikbasha1437/pipetriage/actions/workflows/ci.yml/badge.svg)](https://github.com/shaikbasha1437/pipetriage/actions/workflows/ci.yml)
[![Demo](https://img.shields.io/badge/demo-in%20your%20browser-6aa8ff)](https://shaikbasha1437.github.io/pipetriage/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/shaikbasha1437/pipetriage/blob/main/LICENSE)

A data pipeline triage agent built on [LangGraph](https://github.com/langchain-ai/langgraph). When a nightly ETL/ELT run goes red and half the DAG is failing, pipetriage reads an incident bundle (the lineage, the task runs with their logs, and table metrics against a baseline) and answers the on-call questions in order: what actually broke, what is only failing because something upstream broke, how far the damage reaches, and what to rerun in which order. Fixes and backfills that touch tier-1 tables, break a schema or reach many tables stop at a human review gate (LangGraph's `interrupt()`) until a person approves, rejects or changes them.

The analysis is deterministic rules by default, so it runs offline in tests, CI and the demo with no API key. A chat model can optionally reword the diagnoses, but never decides the categories, the actions or their risk.

**[Try the demo](https://shaikbasha1437.github.io/pipetriage/)**: a JavaScript port of the same engine, with the lineage graph, the blast radius of each root cause and the review gate, running entirely in your browser.

## Quick start

```sh
pip install pipetriage
pipetriage demo                      # triage the bundled sample incident
pipetriage sample                    # or write it to pipetriage-sample/ and run it yourself
pipetriage triage pipetriage-sample/incident.json --decisions pipetriage-sample/decisions.json
```

pipetriage needs Python 3.11 or newer, because LangGraph 1.x does.

To install from the repository instead: `pip install git+https://github.com/shaikbasha1437/pipetriage.git`.

The sample is a made-up nightly warehouse run (orders, payments, customers, web events, inventory) with five root causes planted on purpose, twelve tables that fail or degrade because of them, and a few healthy decoys. Its `decisions.json` holds a reviewer's answers for the four actions the default policy holds back. `pipetriage demo` prints:

<!-- sample-output:start -->
```text
pipetriage 0.1.0
Incident INC-2026-12-07-ETL: Nightly warehouse run: revenue and finance exports missing (run date 2026-12-07)
Lineage: 24 nodes, 25 edges; 5 root causes, 12 victims, 7 healthy
Anomalies: 21 (3 task_failure, 8 upstream_failed, 1 schema_drift, 4 freshness_breach, 2 volume_drop, 3 null_spike)

Root causes
  raw.customers [schema_change] tier 2, owner team-crm-sync, confidence 0.90
    Breaking schema change in raw.customers: dropped segment; renamed signup_ts to signup_at; narrowed lifetime_value from decimal(18,2) to decimal(10,2).
    fix: Update the SQL in stg.customers to the new schema, or ask team-crm-sync to restore the old columns, then backfill.
    blast radius: 8 downstream tables; 8 failing or degraded now
  raw.payments [data_quality] tier 1, owner team-ingest, confidence 0.80
    Null spike in raw.payments: currency_code null rate 31.0% vs 0.1% baseline.
    fix: Quarantine the affected partitions, ask team-ingest to fix the feed, and add a not-null test on the affected columns.
    blast radius: 5 downstream tables; 2 failing or degraded now
  raw.web_events [source_stall] tier 3, owner team-web, confidence 0.80
    raw.web_events stopped receiving data: data is 31 h old; the SLA is 6 h.
    fix: Check the ingest_web_events connector and the upstream delivery with team-web, restart ingestion and load the missed partitions.
    blast radius: 2 downstream tables; 2 failing or degraded now
  stg.inventory [timeout] tier 2, owner team-supply, confidence 0.80
    stg_inventory hit its time limit (120 min against a 90 min limit).
    fix: Raise the timeout for stg_inventory above the observed run time or find what slowed it down (data volume, locks, a queue), then rerun.
    blast radius: 1 downstream table; 1 failing or degraded now
  int.order_items_enriched [resource_exhaustion] tier 1, owner team-analytics-eng, confidence 0.85
    int_order_items_enriched ran out of memory (3 attempts).
    fix: Rerun int_order_items_enriched with more executor memory or more, smaller partitions; check for a skewed join key.
    blast radius: 6 downstream tables; 6 failing or degraded now

Actions
  R01 schema_fix stg.customers [high risk] approved by decisions file
      Update the SQL in stg.customers to the new schema, or ask team-crm-sync to restore the old columns, then backfill.
      why: schema-breaking change
  R02 backfill raw.customers [high risk] approved by decisions file
      Backfill raw.customers and 8 downstream tables for 2026-12-06..2026-12-07 (2 days) in topological order.
      why: tier-1 tables in scope: mart.fct_orders, mart.revenue_daily, export.finance_feed and 1 more; wide blast radius: 8 downstream tables
  R03 quarantine_and_fix_source raw.payments [medium risk] auto-approved
      Quarantine the affected partitions, ask team-ingest to fix the feed, and add a not-null test on the affected columns.
      why: tier-1 table raw.payments
  R04 backfill raw.payments [high risk] modified by decisions file
      Backfill raw.payments and 5 downstream tables for 2026-12-05..2026-12-07 (3 days) in topological order.
      partitions: 2026-12-04..2026-12-07
      why: tier-1 tables in scope: raw.payments, stg.payments, mart.fct_payments and 3 more; wide blast radius: 5 downstream tables
      note: start one day earlier to cover late-arriving payments
  R05 restart_ingestion raw.web_events [low risk] auto-approved
      Check the ingest_web_events connector and the upstream delivery with team-web, restart ingestion and load the missed partitions.
  R06 backfill raw.web_events [low risk] auto-approved
      Backfill raw.web_events and 2 downstream tables for 2026-12-06..2026-12-07 (2 days) in topological order.
  R07 rerun_with_longer_timeout stg.inventory [low risk] auto-approved
      Raise the timeout for stg_inventory above the observed run time or find what slowed it down (data volume, locks, a queue), then rerun.
  R08 backfill stg.inventory [medium risk] auto-approved
      Backfill stg.inventory and 1 downstream table for 2026-12-07 (1 day) in topological order.
      why: tier-2 tables in scope
  R09 rerun_with_more_resources int.order_items_enriched [medium risk] auto-approved
      Rerun int_order_items_enriched with more executor memory or more, smaller partitions; check for a skewed join key.
      why: tier-1 table int.order_items_enriched
  R10 backfill int.order_items_enriched [high risk] approved by decisions file
      Backfill int.order_items_enriched and 6 downstream tables for 2026-12-07 (1 day) in topological order.
      why: tier-1 tables in scope: int.order_items_enriched, mart.fct_orders, mart.revenue_daily and 2 more; wide blast radius: 6 downstream tables

Rerun plan: 17 tables in 5 waves
  wave 1: raw.customers (2026-12-06..2026-12-07), raw.payments (2026-12-04..2026-12-07), raw.web_events (2026-12-06..2026-12-07), stg.inventory (2026-12-07), int.order_items_enriched (2026-12-07)
  wave 2: stg.customers (2026-12-06..2026-12-07), stg.payments (2026-12-04..2026-12-07), mart.inventory_daily (2026-12-07), stg.sessions (2026-12-06..2026-12-07)
  wave 3: mart.dim_customers (2026-12-06..2026-12-07), mart.fct_payments (2026-12-04..2026-12-07), mart.fct_orders (2026-12-06..2026-12-07)
  wave 4: mart.customer_ltv (2026-12-06..2026-12-07), mart.revenue_daily (2026-12-04..2026-12-07), mart.web_funnel (2026-12-06..2026-12-07)
  wave 5: export.finance_feed (2026-12-04..2026-12-07), report.exec_dashboard (2026-12-04..2026-12-07)

Notes
  - raw.products: schema added color_family varchar(16) (not breaking)
  - mart.dim_products: succeeded after 2 attempts

FAIL: 5 root causes, 12 downstream victims, 10 actions (0 waiting for approval)
```
<!-- sample-output:end -->

The exit status is 1 because there are root causes. All five planted root causes are found with the right category, all twelve victims are attributed to them, and none of the decoys is flagged. Without the decisions file (`pipetriage demo --no-decisions`) the four high-risk actions stay pending and their backfills are listed under "Held".

## How it tells root causes from victims

Every anomaly on a table is checked against its direct parents. It is *explained* when a parent has an anomaly that can cause it:

| Anomaly on the table | Explained by a parent with |
| --- | --- |
| `upstream_failed` (the task was skipped) | `task_failure` or `upstream_failed` |
| `freshness_breach` | `task_failure`, `upstream_failed` or `freshness_breach` |
| `volume_drop` | `task_failure`, `upstream_failed`, `freshness_breach`, `volume_drop` or `schema_drift` |
| `volume_spike` | `volume_spike` |
| `null_spike` | `null_spike` or `schema_drift` |
| `task_failure` on a missing column | `schema_drift` (a dropped or renamed column upstream) |
| any other `task_failure`, `schema_drift` | nothing: these are always the table's own problem |

A table with at least one unexplained anomaly is a **root cause**; a table whose anomalies are all explained is a **victim**, and it is attributed to the root causes reached by following the explanations upstream. So a Spark job that runs out of memory is a root cause even when a parent also failed, while the dashboards that were skipped because of it are victims. A null spike is not blamed on an unrelated stale parent.

Each root cause gets a **blast radius** (every table downstream of it) and a list of the tables failing or degraded *now* because of it.

## The graph

`pipetriage graph` prints the workflow as Mermaid, straight from LangGraph's `get_graph().draw_mermaid()`:

<!-- graph:start -->
```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	load_bundle(load_bundle)
	detect_anomalies(detect_anomalies)
	trace_lineage(trace_lineage)
	diagnose(diagnose)
	plan_remediation(plan_remediation)
	human_review(human_review)
	finalize_plan(finalize_plan)
	report(report)
	__end__([<p>__end__</p>]):::last
	__start__ --> load_bundle;
	detect_anomalies -.-> report;
	detect_anomalies -.-> trace_lineage;
	diagnose --> plan_remediation;
	finalize_plan --> report;
	human_review --> finalize_plan;
	load_bundle --> detect_anomalies;
	plan_remediation -.-> finalize_plan;
	plan_remediation -.-> human_review;
	trace_lineage --> diagnose;
	report --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
<!-- graph:end -->

| Node | What it does |
| --- | --- |
| `load_bundle` | Checks the bundle and builds the lineage DAG: unknown nodes and cycles are errors, levels and a stable topological order are computed. |
| `detect_anomalies` | Runs the detectors below on every table. A run with no anomalies goes straight to `report`. |
| `trace_lineage` | Marks which parents explain each anomaly, gives every table a role, and computes blast radius and the tier-1 tables in scope. |
| `diagnose` | One diagnosis per root cause from its unexplained anomaly: category, summary, suggested fix, confidence. |
| `plan_remediation` | A fix action and a backfill action per root cause, each with a risk level and the reasons for it. |
| `human_review` | Runs only when an action needs approval or decisions were supplied. Applies the decisions file, then calls `interrupt()` for what is left when a reviewer is attached. |
| `finalize_plan` | Builds the rerun plan from the approved actions: one entry per table with its partition range, grouped into waves in topological order. |
| `report` | Counts, status and everything the text, Markdown and JSON reports need. |

## Detectors

| Anomaly | When |
| --- | --- |
| `task_failure` | the run status is failed or timeout. The log is classified, first match wins: `oom` (out of memory, exit code 137, container killed), `connection`, `timeout`, `permission`, `missing_column` (invalid identifier, column does not exist, cannot resolve), `syntax`, `data_quality` (failed tests, constraint violations), otherwise `unknown`. Logs of successful runs are never classified, so a retried task that says "timed out" in attempt 1 is fine. |
| `upstream_failed` | the run status is upstream_failed or skipped |
| `schema_drift` | a column was dropped, renamed (a dropped and an added column with the same type sharing a name token, such as `signup_ts` / `signup_at`), narrowed (`bigint` to `int`, `decimal(18,2)` to `decimal(10,2)`, `varchar(255)` to `varchar(50)`, `timestamp` to `date`) or changed to another type family. Added and widened columns are listed as notes, not anomalies. |
| `freshness_breach` | `freshness_hours` is above the node's `sla_hours` |
| `volume_drop` / `volume_spike` | rows are more than `--row-drop` (default 0.5) below, or more than `--row-spike` (default 1.0) above, the baseline |
| `null_spike` | a column's null rate is at least `--null-delta` (default 0.05, five points) above its baseline |

## Risk and review

| Action | Risk |
| --- | --- |
| `schema_fix` (update the SQL that breaks on the new schema, or restore the columns) | always high |
| the other fixes (`rerun_with_more_resources`, `rerun_with_longer_timeout`, `restart_ingestion`, `quarantine_and_fix_source`, `restore_access`, `fix_sql`, ...) | medium on a tier-1 table, otherwise low |
| `backfill` of the root cause and everything downstream of it | high when a tier-1 table is in scope or the blast radius reaches `--wide-blast` (default 5) tables, medium with tier-2 tables, otherwise low |

Actions at or above `--approve-risk` (default `high`; `none` approves everything) wait for a person. A backfill only goes into the rerun plan when it and its root cause's fix are both approved. Backfill ranges run from the root's `bad_since` date (or the run date) to the run date; when two root causes share a downstream table, it is rerun once over the union of their ranges.

| How | Option |
| --- | --- |
| Answer up front, for CI or a scheduled job | `--decisions decisions.json` |
| Ask on the terminal: the graph pauses at `human_review` | `--review interactive` |
| Pause, save the run, and answer later (another process, another person) | `--review pause` then `pipetriage resume pipetriage-review.json --decisions answers.json` (or `--approve-all`, `--reject-all`, `--approve R01,R02 --reject R10`) |
| Keep this run's answers | `--save-decisions decisions.json` |

A decisions file maps action ids (shown in the report and the review prompt) to `approve`, `reject` or `modify`. `modify` approves the action with changes, for a backfill a different partition range:

```json
{"decisions": {
  "R01": "approve",
  "R04": {"decision": "modify", "start": "2026-12-04", "note": "start one day earlier"},
  "R10": "reject"
}}
```

`--review pause` exits with status 3 and writes the bundle, options and pending actions to a JSON file. `resume` rebuilds the graph, runs it to the same review gate (the engine is deterministic) and hands the answers to the waiting `human_review` node with `Command(resume=...)`.

## The incident bundle

One JSON object. Only `incident.run_date` and `nodes` are required.

```json
{
  "incident": {"id": "INC-1", "title": "Nightly run", "run_date": "2026-12-07"},
  "nodes": [
    {"id": "raw.orders", "task": "ingest_orders", "owner": "team-ingest", "tier": 1, "sla_hours": 4},
    {"id": "stg.orders", "task": "stg_orders", "owner": "team-analytics", "tier": 1, "sla_hours": 6}
  ],
  "edges": [{"from": "raw.orders", "to": "stg.orders"}],
  "runs": [
    {"node": "stg.orders", "status": "failed", "attempts": 2, "duration_min": 14, "timeout_min": 60,
     "log": "SQL compilation error: invalid identifier 'ORDER_TS'"}
  ],
  "metrics": [
    {"node": "raw.orders", "rows": 182400, "baseline_rows": 180000, "freshness_hours": 3.5,
     "null_rates": {"customer_id": 0.0}, "baseline_null_rates": {"customer_id": 0.0},
     "schema": {"order_id": "bigint", "order_at": "timestamp"},
     "baseline_schema": {"order_id": "bigint", "order_ts": "timestamp"},
     "bad_since": "2026-12-06"}
  ]
}
```

- `tier` is 1, 2 or 3 (default 3). Edges can also be `["from", "to"]` or `"from -> to"`.
- Run statuses: `success`, `failed`, `timeout`, `upstream_failed` (or `skipped`), `running`, plus common spellings. With several runs of one node the last one counts. `log` can be a string or a list of lines.
- Every metric is optional. Rates are fractions from 0 to 1. `bad_since` is the first bad partition and starts the backfill range.

Build the bundle from whatever you have: the orchestrator's run and lineage export (Airflow, Dagster, dbt's `run_results.json` and `manifest.json`, ...) and your warehouse's row-count, null-rate and information-schema queries. pipetriage reads plain JSON and does not connect to any of them; it is not affiliated with any orchestrator or warehouse vendor.

## Commands and exit codes

| Command | Does |
| --- | --- |
| `pipetriage triage BUNDLE` | the full graph (`-` reads stdin) |
| `pipetriage resume STATE` | answer a run saved with `--review pause` |
| `pipetriage demo` | the bundled sample with its decisions (`--no-decisions`, `--approve-all`, `--reject-all`) |
| `pipetriage inspect [BUNDLE]` | lineage levels and the unhealthy tables with their roles, without planning |
| `pipetriage sample [-o DIR]` | writes `incident.json`, `decisions.json` and `expected.json` |
| `pipetriage graph` | the LangGraph workflow as Mermaid |

Reports: `-f text` (default), `-f markdown` (ready for `$GITHUB_STEP_SUMMARY`), `-f json` (everything: anomalies with evidence, roles, root causes, actions, review log, plan), plus `--json PATH` and `--markdown PATH` to write extra copies.

| Exit | Meaning |
| --- | --- |
| 0 | nothing to fail on |
| 1 | at least one root cause (`--fail-on any`, the default), or a high-risk action (`--fail-on high`). `--fail-on never` always exits 0. |
| 2 | bad input or options |
| 3 | paused with `--review pause` |

[examples/github-actions.yml](https://github.com/shaikbasha1437/pipetriage/blob/main/examples/github-actions.yml) triages an exported bundle after a failed run and posts the Markdown report to the job summary.

## Python API

```python
from pipetriage import triage
from pipetriage.report import render_markdown

report = triage(
    "incident.json",                       # a path or the parsed dict
    decisions={"R01": "approve"},
    reviewer=lambda payload: {p["action"]: "reject" for p in payload["pending"]},
    options={"approve_risk": "medium", "wide_blast": 3},
)
print(report["summary"])
print(render_markdown(report))
```

`reviewer` is called with the interrupt payload (the pending actions with their scope, reasons and partitions) and returns decisions. To drive the graph yourself, compile it with any LangGraph checkpointer and resume with `Command`:

```python
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pipetriage import build_graph
from pipetriage.graph import initial_state, options_with_defaults

graph = build_graph(checkpointer=InMemorySaver())
config = {"configurable": {"thread_id": "inc-1"}}
paused = graph.invoke(initial_state(bundle, options_with_defaults({"review": "interrupt"})), config)
pending = paused["__interrupt__"][0].value["pending"]
done = graph.invoke(Command(resume={"decisions": {"R01": "approve"}}), config)
report = done["report"]
```

Wrap the answer as `{"decisions": {...}}`, because LangGraph reads a bare dict passed to `resume` as a map of interrupt ids.

## Using a real model

```sh
pip install "pipetriage[openai]"
# set OPENAI_API_KEY in your environment first; the provider's own client reads it, pipetriage never does
pipetriage triage incident.json --model openai:gpt-4o-mini
```

Other providers work through LangChain's `init_chat_model` when `langchain` and the provider package are installed (`--model anthropic:<model>` and so on). For each root cause the model gets the table, its anomalies, the downstream tables and the rule-based diagnosis, and must answer with JSON (`summary`, `suggestion`, `confidence`). Its wording replaces the rules' wording; the category, the actions, their risk and the review gate stay rule-based. A reply that is not valid JSON, or an error from the model, keeps the rules' text. Keep in mind that log excerpts and table names are sent to the provider. The tests and the demo never call a model: the model path is tested with LangChain's fake chat model.

## The bundled sample

`pipetriage sample` writes the incident (24 tables and tasks, 25 lineage edges) from [src/pipetriage/sample.py](https://github.com/shaikbasha1437/pipetriage/blob/main/src/pipetriage/sample.py). Every table, team, log line and number in it is invented. Planted root causes:

1. `raw.customers` (schema_change): the source dropped segment, renamed signup_ts to signup_at and narrowed lifetime_value; stg_customers then fails on the old column name.
2. `raw.payments` (data_quality): the currency_code null rate jumped from 0.1% to 31.0% at the source, and the nulls flow into stg.payments and mart.fct_payments.
3. `raw.web_events` (source_stall): no new files for 31 hours against a 6-hour SLA, so the day's partition is empty.
4. `stg.inventory` (timeout): the merge ran 120 minutes against a 90-minute limit.
5. `int.order_items_enriched` (resource_exhaustion): the Spark stage ran out of memory (exit code 137) on all 3 attempts.

Victims that must be attributed to them: `stg.payments`, `stg.customers`, `stg.sessions`, `mart.fct_orders`, `mart.fct_payments`, `mart.dim_customers`, `mart.revenue_daily`, `mart.customer_ltv`, `mart.web_funnel`, `mart.inventory_daily`, `report.exec_dashboard`, `export.finance_feed`.

Decoys that must not be flagged:

- raw.fx_rates loaded 20% fewer rows than its baseline (a weekend), inside the 50% tolerance.
- raw.products added a nullable column color_family; an added column is not a breaking change.
- stg.orders: the discount_code null rate went from 1.0% to 3.0%, under the 5-point threshold.
- raw.orders is 3.5 hours old against a 4-hour SLA.
- mart.dim_products succeeded on its second attempt; its log says the first attempt timed out.
- raw.inventory and stg.products are healthy and upstream of failing tables.

## Development

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
ruff check src tests scripts && ruff format --check src tests scripts
python -m pytest --cov                  # includes the browser demo parity tests (needs node)
python scripts/build_samples.py         # after changing sample.py: regenerate docs/data.js
python scripts/build_readme.py          # refresh the generated blocks in this README
```

`tests/test_demo.py` runs `docs/pipetriage.js` under Node on the sample and on dozens of edge-case bundles, decisions and options, and requires the same trace, interrupt payload, report, text and Markdown as the Python graph.

## License

MIT
