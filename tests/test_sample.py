"""The bundled sample finds every planted root cause and victim, and flags no decoy."""

from __future__ import annotations

import json

from pipetriage import triage
from pipetriage.sample import DECISIONS, EXPECTED, VICTIMS, sample_files, write_sample


def test_every_planted_root_cause_is_found_with_its_category(sample):
    report = triage(sample, decisions=DECISIONS)
    got = [(r["node"], r["category"]) for r in report["root_causes"]]
    assert got == [(n, c) for n, c, _ in EXPECTED]


def test_victims_and_decoys(sample):
    report = triage(sample)
    roles = {n["id"]: n["role"] for n in report["nodes"]}
    assert sorted(n for n, r in roles.items() if r == "victim") == sorted(VICTIMS)
    for decoy in ("raw.fx_rates", "raw.products", "stg.orders", "raw.orders", "mart.dim_products",
                  "raw.inventory", "stg.products"):  # fmt: skip
        assert roles[decoy] == "healthy", decoy
    assert report["summary"]["anomalies"] == 21


def test_sample_decisions_settle_everything(sample):
    report = triage(sample, decisions=DECISIONS)
    s = report["summary"]
    assert s["pending"] == 0 and s["status"] == "ready" and s["rerun_tables"] == 17
    assert report["plan"]["held"] == []
    first = report["plan"]["rerun"][0]
    assert first["wave"] == 1 and first["node"] == "raw.customers"
    pay = next(r for r in report["plan"]["rerun"] if r["node"] == "mart.revenue_daily")
    assert (pay["start"], pay["end"], pay["days"]) == ("2026-12-04", "2026-12-07", 4)
    assert pay["roots"] == ["raw.customers", "raw.payments", "int.order_items_enriched"]


def test_write_sample(tmp_path):
    paths = write_sample(tmp_path / "x")
    assert sorted(p.name for p in paths) == ["decisions.json", "expected.json", "incident.json"]
    exp = json.loads((tmp_path / "x" / "expected.json").read_text())
    assert len(exp["root_causes"]) == 5 and len(exp["victims"]) == 12
    assert json.loads(sample_files()["decisions.json"])["decisions"] == DECISIONS
