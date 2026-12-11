"""A made-up warehouse incident with planted root causes, cascading failures and decoys.

Every table, team, log line and number in here is invented for the demo.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RUN_DATE = "2026-12-07"

# (id, task, owner, tier, sla_hours)
NODES = [
    ("raw.orders", "ingest_orders", "team-ingest", 1, 4),
    ("raw.payments", "ingest_payments", "team-ingest", 1, 4),
    ("raw.customers", "ingest_customers", "team-crm-sync", 2, 24),
    ("raw.products", "ingest_products", "team-catalog", 2, 24),
    ("raw.fx_rates", "ingest_fx_rates", "team-finance-data", 2, 24),
    ("raw.web_events", "ingest_web_events", "team-web", 3, 6),
    ("raw.inventory", "ingest_inventory", "team-supply", 2, 24),
    ("stg.orders", "stg_orders", "team-analytics-eng", 1, 6),
    ("stg.payments", "stg_payments", "team-analytics-eng", 1, 6),
    ("stg.customers", "stg_customers", "team-analytics-eng", 2, 24),
    ("stg.products", "stg_products", "team-analytics-eng", 2, 24),
    ("stg.sessions", "stg_sessions", "team-web", 3, 12),
    ("stg.inventory", "stg_inventory", "team-supply", 2, 24),
    ("int.order_items_enriched", "int_order_items_enriched", "team-analytics-eng", 1, 8),
    ("mart.fct_orders", "fct_orders", "team-analytics-eng", 1, 8),
    ("mart.fct_payments", "fct_payments", "team-finance-data", 1, 8),
    ("mart.dim_customers", "dim_customers", "team-analytics-eng", 2, 24),
    ("mart.dim_products", "dim_products", "team-catalog", 2, 24),
    ("mart.revenue_daily", "revenue_daily", "team-finance-data", 1, 10),
    ("mart.customer_ltv", "customer_ltv", "team-growth", 2, 24),
    ("mart.web_funnel", "web_funnel", "team-growth", 3, 24),
    ("mart.inventory_daily", "inventory_daily", "team-supply", 2, 24),
    ("report.exec_dashboard", "exec_dashboard", "team-bi", 1, 12),
    ("export.finance_feed", "finance_feed", "team-finance-data", 1, 12),
]

EDGES = [
    ("raw.orders", "stg.orders"),
    ("raw.payments", "stg.payments"),
    ("raw.fx_rates", "stg.payments"),
    ("raw.customers", "stg.customers"),
    ("raw.products", "stg.products"),
    ("raw.web_events", "stg.sessions"),
    ("raw.inventory", "stg.inventory"),
    ("stg.orders", "int.order_items_enriched"),
    ("stg.products", "int.order_items_enriched"),
    ("int.order_items_enriched", "mart.fct_orders"),
    ("stg.customers", "mart.fct_orders"),
    ("stg.payments", "mart.fct_payments"),
    ("stg.customers", "mart.dim_customers"),
    ("stg.products", "mart.dim_products"),
    ("mart.fct_orders", "mart.revenue_daily"),
    ("mart.fct_payments", "mart.revenue_daily"),
    ("mart.fct_orders", "mart.customer_ltv"),
    ("mart.dim_customers", "mart.customer_ltv"),
    ("stg.sessions", "mart.web_funnel"),
    ("mart.fct_orders", "mart.web_funnel"),
    ("stg.inventory", "mart.inventory_daily"),
    ("mart.dim_products", "mart.inventory_daily"),
    ("mart.revenue_daily", "report.exec_dashboard"),
    ("mart.customer_ltv", "report.exec_dashboard"),
    ("mart.revenue_daily", "export.finance_feed"),
]

OK = {"status": "success", "attempts": 1}

RUNS: list[dict[str, Any]] = [
    {"node": "raw.orders", **OK, "duration_min": 11},
    {"node": "raw.payments", **OK, "duration_min": 9},
    {"node": "raw.customers", **OK, "duration_min": 4},
    {"node": "raw.products", **OK, "duration_min": 2},
    {"node": "raw.fx_rates", **OK, "duration_min": 1},
    {"node": "raw.web_events", **OK, "duration_min": 1,
     "log": "INFO listing landing zone for new files\nWARN source returned 0 new files since 2026-12-06T00:00\nINFO loaded 0 rows"},
    {"node": "raw.inventory", **OK, "duration_min": 3},
    {"node": "stg.orders", **OK, "duration_min": 6},
    {"node": "stg.payments", **OK, "duration_min": 5},
    {"node": "stg.customers", "status": "failed", "attempts": 1, "duration_min": 1,
     "log": "Running model stg_customers\nDatabase Error in model stg_customers\n000904 (42000): SQL compilation error: error line 4 at position 8\ninvalid identifier 'SIGNUP_TS'"},
    {"node": "stg.products", **OK, "duration_min": 2},
    {"node": "stg.sessions", **OK, "duration_min": 1},
    {"node": "stg.inventory", "status": "timeout", "attempts": 2, "duration_min": 120, "timeout_min": 90,
     "log": "Starting merge into stg_inventory\nTask exceeded execution time limit of 90 minutes; sending SIGTERM"},
    {"node": "int.order_items_enriched", "status": "failed", "attempts": 3, "duration_min": 47,
     "log": "Submitting Spark job int_order_items_enriched\nStage 14 failed 4 times; most recent failure: java.lang.OutOfMemoryError: Java heap space\nContainer killed by the resource manager for exceeding memory limits; exit code 137"},
    {"node": "mart.fct_orders", "status": "upstream_failed"},
    {"node": "mart.fct_payments", **OK, "duration_min": 7},
    {"node": "mart.dim_customers", "status": "upstream_failed"},
    {"node": "mart.dim_products", "status": "success", "attempts": 2, "duration_min": 3,
     "log": "WARN attempt 1 timed out waiting for a warehouse slot, retrying\nINFO attempt 2 finished"},
    {"node": "mart.revenue_daily", "status": "upstream_failed"},
    {"node": "mart.customer_ltv", "status": "upstream_failed"},
    {"node": "mart.web_funnel", "status": "upstream_failed"},
    {"node": "mart.inventory_daily", "status": "upstream_failed"},
    {"node": "report.exec_dashboard", "status": "upstream_failed"},
    {"node": "export.finance_feed", "status": "upstream_failed"},
]  # fmt: skip

CUSTOMERS_BEFORE = {
    "customer_id": "bigint",
    "email_hash": "varchar(64)",
    "signup_ts": "timestamp",
    "segment": "varchar(32)",
    "lifetime_value": "decimal(18,2)",
    "country_code": "char(2)",
}
CUSTOMERS_NOW = {
    "customer_id": "bigint",
    "email_hash": "varchar(64)",
    "signup_at": "timestamp",
    "lifetime_value": "decimal(10,2)",
    "country_code": "char(2)",
}
PRODUCTS_BEFORE = {"product_id": "bigint", "sku": "varchar(32)", "unit_price": "decimal(12,2)"}
PRODUCTS_NOW = {**PRODUCTS_BEFORE, "color_family": "varchar(16)"}

METRICS: list[dict[str, Any]] = [
    {"node": "raw.orders", "rows": 182400, "baseline_rows": 180000, "freshness_hours": 3.5,
     "null_rates": {"customer_id": 0.0}, "baseline_null_rates": {"customer_id": 0.0}},
    {"node": "raw.payments", "rows": 171900, "baseline_rows": 172000, "freshness_hours": 2,
     "null_rates": {"amount": 0.0, "currency_code": 0.31}, "baseline_null_rates": {"amount": 0.0, "currency_code": 0.001},
     "bad_since": "2026-12-05"},
    {"node": "raw.customers", "rows": 40210, "baseline_rows": 40100, "freshness_hours": 5,
     "schema": CUSTOMERS_NOW, "baseline_schema": CUSTOMERS_BEFORE, "bad_since": "2026-12-06"},
    {"node": "raw.products", "rows": 9120, "baseline_rows": 9100, "freshness_hours": 6,
     "schema": PRODUCTS_NOW, "baseline_schema": PRODUCTS_BEFORE},
    {"node": "raw.fx_rates", "rows": 136, "baseline_rows": 170, "freshness_hours": 20},
    {"node": "raw.web_events", "rows": 0, "baseline_rows": 2400000, "freshness_hours": 31, "bad_since": "2026-12-06"},
    {"node": "raw.inventory", "rows": 51200, "baseline_rows": 50800, "freshness_hours": 7},
    {"node": "stg.orders", "rows": 182350, "baseline_rows": 179900, "freshness_hours": 3,
     "null_rates": {"discount_code": 0.03}, "baseline_null_rates": {"discount_code": 0.01}},
    {"node": "stg.payments", "rows": 171880, "baseline_rows": 171950, "freshness_hours": 2,
     "null_rates": {"currency_code": 0.31}, "baseline_null_rates": {"currency_code": 0.001}},
    {"node": "stg.products", "rows": 9120, "baseline_rows": 9100, "freshness_hours": 6},
    {"node": "stg.sessions", "rows": 0, "baseline_rows": 410000, "freshness_hours": 31},
    {"node": "mart.fct_orders", "freshness_hours": 30},
    {"node": "mart.fct_payments", "rows": 171880, "baseline_rows": 171950, "freshness_hours": 2,
     "null_rates": {"amount_usd": 0.31}, "baseline_null_rates": {"amount_usd": 0.0}},
    {"node": "mart.dim_products", "rows": 9120, "baseline_rows": 9100, "freshness_hours": 5},
    {"node": "mart.web_funnel", "freshness_hours": 30},
]  # fmt: skip


def bundle() -> dict[str, Any]:
    return {
        "incident": {
            "id": "INC-2026-12-07-ETL",
            "title": "Nightly warehouse run: revenue and finance exports missing",
            "run_date": RUN_DATE,
        },
        "nodes": [
            {"id": i, "task": t, "owner": o, "tier": tier, "sla_hours": sla}
            for i, t, o, tier, sla in NODES
        ],
        "edges": [{"from": a, "to": b} for a, b in EDGES],
        "runs": json.loads(json.dumps(RUNS)),
        "metrics": json.loads(json.dumps(METRICS)),
    }


# A reviewer's answers for the four actions the default policy (approve_risk=high) holds back.
DECISIONS: dict[str, Any] = {
    "R01": "approve",
    "R02": "approve",
    "R04": {
        "decision": "modify",
        "start": "2026-12-04",
        "note": "start one day earlier to cover late-arriving payments",
    },
    "R10": "approve",
}

# (root cause, category, why it is planted)
EXPECTED = [
    ("raw.customers", "schema_change",
     "the source dropped segment, renamed signup_ts to signup_at and narrowed lifetime_value; stg_customers then fails on the old column name"),
    ("raw.payments", "data_quality",
     "the currency_code null rate jumped from 0.1% to 31.0% at the source, and the nulls flow into stg.payments and mart.fct_payments"),
    ("raw.web_events", "source_stall",
     "no new files for 31 hours against a 6-hour SLA, so the day's partition is empty"),
    ("stg.inventory", "timeout", "the merge ran 120 minutes against a 90-minute limit"),
    ("int.order_items_enriched", "resource_exhaustion",
     "the Spark stage ran out of memory (exit code 137) on all 3 attempts"),
]  # fmt: skip

VICTIMS = [
    "stg.payments",
    "stg.customers",
    "stg.sessions",
    "mart.fct_orders",
    "mart.fct_payments",
    "mart.dim_customers",
    "mart.revenue_daily",
    "mart.customer_ltv",
    "mart.web_funnel",
    "mart.inventory_daily",
    "report.exec_dashboard",
    "export.finance_feed",
]

DECOYS = [
    "raw.fx_rates loaded 20% fewer rows than its baseline (a weekend), inside the 50% tolerance.",
    "raw.products added a nullable column color_family; an added column is not a breaking change.",
    "stg.orders: the discount_code null rate went from 1.0% to 3.0%, under the 5-point threshold.",
    "raw.orders is 3.5 hours old against a 4-hour SLA.",
    "mart.dim_products succeeded on its second attempt; its log says the first attempt timed out.",
    "raw.inventory and stg.products are healthy and upstream of failing tables.",
]


def sample_files() -> dict[str, str]:
    expected = {
        "root_causes": [{"node": n, "category": c, "why": w} for n, c, w in EXPECTED],
        "victims": VICTIMS,
        "decoys": DECOYS,
    }
    return {
        "incident.json": json.dumps(bundle(), indent=2) + "\n",
        "decisions.json": json.dumps({"decisions": DECISIONS}, indent=2) + "\n",
        "expected.json": json.dumps(expected, indent=2) + "\n",
    }


def write_sample(directory: str | Path) -> list[Path]:
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for name, text in sample_files().items():
        p = d / name
        p.write_text(text, encoding="utf-8")
        out.append(p)
    return out
