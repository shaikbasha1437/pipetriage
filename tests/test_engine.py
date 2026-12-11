"""Bundle checks, detectors, lineage attribution and planning, called directly."""

from __future__ import annotations

import pytest

from conftest import tiny
from pipetriage.bundle import descendants, load_bundle, normalize_bundle, topo_order
from pipetriage.detect import classify_log, compare_types, detect, log_excerpt, schema_changes
from pipetriage.errors import InputError
from pipetriage.graph import options_with_defaults
from pipetriage.lineage import trace
from pipetriage.plan import apply_decisions, finalize, needs_approval, normalize_decisions
from pipetriage.util import date_range, days_inclusive, fmt_count, fmt_num, fmt_pct, is_date

OPTS = options_with_defaults()


def run(bundle):
    lineage = normalize_bundle(bundle)
    found = detect(lineage, OPTS)
    return lineage, found, trace(lineage, found["anomalies"])


def test_lineage_levels_order_and_descendants(sample):
    lineage = normalize_bundle(sample)
    assert lineage["edges"] == 25 and len(lineage["order"]) == 24
    assert lineage["order"][:3] == ["raw.customers", "raw.fx_rates", "raw.inventory"]
    nodes = lineage["nodes"]
    assert nodes["raw.orders"]["kind"] == "source" and nodes["stg.orders"]["kind"] == "model"
    assert nodes["report.exec_dashboard"]["level"] == 5
    assert descendants(lineage, "stg.inventory") == ["mart.inventory_daily"]
    assert descendants(lineage, "raw.web_events") == ["stg.sessions", "mart.web_funnel"]


def test_topo_order_reports_cycles():
    with pytest.raises(InputError, match="cycle through: a, b"):
        topo_order(["a", "b", "c"], {"a": ["b"], "b": ["a"], "c": []})


def test_load_bundle_errors(tmp_path):
    with pytest.raises(InputError, match="cannot read"):
        load_bundle(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    with pytest.raises(InputError, match="not valid JSON"):
        load_bundle(bad)


def test_runs_and_metrics_are_normalised():
    b = tiny(
        runs=[
            {"node": "a", "status": "FAILED", "log": ["x", {"k": 1}]},
            {"node": "a", "status": "timed-out", "log": {"k": 2}, "attempts": 1},
        ]
    )
    lineage = normalize_bundle(b)
    run_ = lineage["nodes"]["a"]["run"]
    assert run_["status"] == "timeout" and run_["attempts"] == 2 and run_["log"] == '{"k": 2}'
    assert (
        normalize_bundle(tiny(incident={"run_date": "2026-12-07"}))["incident"]["id"] == "incident"
    )


@pytest.mark.parametrize(
    "status,log,cause",
    [
        ("timeout", "", "timeout"),
        ("failed", "Container killed: exit code 137", "oom"),
        ("failed", "could not connect to server", "connection"),
        ("failed", "Query timed out", "timeout"),
        ("failed", "ERROR: permission denied for table x", "permission"),
        ("failed", "invalid identifier 'A'", "missing_column"),
        ("failed", "SQL compilation error: syntax error line 1", "syntax"),
        ("failed", "dbt test failed: not_null_orders_id", "data_quality"),
        ("failed", "segfault", "unknown"),
    ],
)
def test_classify_log(status, log, cause):
    assert classify_log(status, log) == cause


def test_log_excerpt_picks_the_matching_line_and_truncates():
    assert log_excerpt("oom", "start\n  OOM killed  \nend") == "OOM killed"
    assert log_excerpt("unknown", "\n first \nsecond") == "first"
    assert log_excerpt("oom", "") == ""
    assert log_excerpt("unknown", "y" * 170).endswith("...")


def test_schema_changes_find_renames_narrowing_and_additions():
    before = {
        "id": "bigint",
        "signup_ts": "timestamp",
        "seg": "text",
        "amt": "decimal(18,2)",
        "v": "varchar(5)",
    }
    after = {
        "id": "int",
        "signup_at": "timestamp",
        "amt": "decimal(10,2)",
        "v": "varchar(50)",
        "new_col": "date",
    }
    got = {(c["change"], c["column"]) for c in schema_changes(before, after)}
    assert got == {
        ("renamed", "signup_ts"), ("dropped", "seg"), ("narrowed", "amt"), ("narrowed", "id"),
        ("widened", "v"), ("added", "new_col"),
    }  # fmt: skip
    assert compare_types("int", "varchar(5)") == "changed"
    assert compare_types("INT", " integer ") is None


def test_detectors_on_the_sample(sample):
    lineage, found, traced = run(sample)
    kinds = {}
    for a in found["anomalies"]:
        kinds.setdefault(a["node"], []).append(a["kind"])
    assert kinds["raw.customers"] == ["schema_drift"]
    assert kinds["raw.web_events"] == ["freshness_breach", "volume_drop"]
    assert "raw.fx_rates" not in kinds and "stg.orders" not in kinds and "raw.orders" not in kinds
    assert "mart.dim_products" not in kinds and "raw.products" not in kinds
    assert found["notes"] == [
        "raw.products: schema added color_family varchar(16) (not breaking)",
        "mart.dim_products: succeeded after 2 attempts",
    ]
    stg = next(a for a in traced["anomalies"] if a["node"] == "stg.customers")
    assert stg["evidence"]["cause"] == "missing_column" and stg["explained_by"] == ["raw.customers"]
    assert [a["id"] for a in found["anomalies"]][:2] == ["A01", "A02"]


def test_roles_and_blast_radius(sample):
    _, _, traced = run(sample)
    roles = {n["id"]: n["role"] for n in traced["nodes"]}
    assert [n for n, r in roles.items() if r == "root_cause"] == [
        "raw.customers", "raw.payments", "raw.web_events", "stg.inventory", "int.order_items_enriched",
    ]  # fmt: skip
    assert sum(r == "victim" for r in roles.values()) == 12
    fct = next(n for n in traced["nodes"] if n["id"] == "mart.fct_orders")
    assert fct["caused_by"] == ["raw.customers", "int.order_items_enriched"]
    oom = next(r for r in traced["roots"] if r["node"] == "int.order_items_enriched")
    assert oom["blast_radius"] == 6 and "mart.web_funnel" in oom["impacted"]
    assert oom["tier1_in_scope"][0] == "int.order_items_enriched"


def test_an_intrinsic_failure_downstream_of_a_failure_is_its_own_root():
    b = tiny(runs=[{"node": "a", "status": "failed", "log": "OOM"},
                   {"node": "b", "status": "failed", "log": "permission denied"}])  # fmt: skip
    _, _, traced = run(b)
    assert [r["node"] for r in traced["roots"]] == ["a", "b"]


def test_a_null_spike_is_not_explained_by_an_unrelated_parent_problem():
    b = tiny(
        metrics=[
            {"node": "a", "freshness_hours": 9},
            {"node": "b", "null_rates": {"x": 0.4}},
        ]
    )
    _, _, traced = run(b)
    assert [r["node"] for r in traced["roots"]] == ["a", "b"]


def test_volume_and_freshness_thresholds():
    b = tiny(metrics=[{"node": "a", "rows": 50, "baseline_rows": 100},
                      {"node": "b", "rows": 49, "baseline_rows": 100, "freshness_hours": 6},
                      {"node": "c", "rows": 201, "baseline_rows": 100, "freshness_hours": 6.5}])  # fmt: skip
    _, found, _ = run(b)
    assert [(a["node"], a["kind"]) for a in found["anomalies"]] == [
        ("b", "volume_drop"), ("c", "freshness_breach"), ("c", "volume_spike"),
    ]  # fmt: skip
    assert found["anomalies"][0]["detail"] == "49 rows vs a baseline of 100 (-51.0%)"


def test_upstream_failure_with_no_failing_parent_is_incomplete_lineage():
    from pipetriage.graph import triage

    report = triage(tiny(runs=[{"node": "b", "status": "upstream_failed"}]))
    assert report["root_causes"][0]["category"] == "incomplete_lineage"


def test_formatting_helpers():
    assert fmt_num(None) == fmt_count(None) == "n/a"
    assert fmt_num(2.5) == "2.5" and fmt_num(3.0) == "3" and fmt_num(0.123) == "0.12"
    assert (
        fmt_count(2400000) == "2,400,000"
        and fmt_count(-1234) == "-1,234"
        and fmt_count(1.5) == "1.5"
    )
    assert fmt_pct(-0.5, True) == "-50.0%" and fmt_pct(0.0) == "0.0%"
    assert is_date("2024-02-29") and not is_date("2023-02-29") and not is_date(None)
    assert days_inclusive("2026-12-30", "2027-01-02") == 4
    assert date_range("2026-12-07", "2026-12-07") == "2026-12-07"


def test_decisions_normalisation():
    d = normalize_decisions(
        {"decisions": {"R01": "Yes", "R02": {"decision": "modify", "end": "2026-12-08", "note": 3}}}
    )
    assert d["R01"] == {"decision": "approve", "start": None, "end": None, "note": ""}
    assert d["R02"]["end"] == "2026-12-08" and d["R02"]["note"] == ""
    assert normalize_decisions(None) == {}
    assert normalize_decisions([{"action": "R03", "decision": "n"}])["R03"]["decision"] == "reject"
    with pytest.raises(InputError, match="must be approve, reject or modify"):
        normalize_decisions({"R01": 1})
    with pytest.raises(InputError, match="object or a list"):
        normalize_decisions(5)


def test_apply_decisions_and_finalize_hold_backfills(sample):
    from pipetriage.graph import triage

    report = triage(sample, decisions={"R01": "reject", "R02": "approve", "R04": "reject"})
    held = {h["action"]: h["reason"] for h in report["plan"]["held"]}
    assert held["R01"] == "rejected"
    assert held["R02"] == "fix R01 was rejected"
    assert held["R04"] == "backfill rejected"
    assert held["R10"] == "backfill waiting for approval"
    assert report["summary"]["status"] == "awaiting_approval"
    report = triage(sample, decisions={"R02": "approve"})
    assert {h["action"]: h["reason"] for h in report["plan"]["held"]}["R02"] == (
        "fix R01 is waiting for approval"
    )
    warnings: list[str] = []
    actions, log = apply_decisions(
        report["actions"],
        {"R77": {"decision": "approve", "start": None, "end": None, "note": ""}},
        "x",
        warnings,
    )
    assert warnings == ['decision for unknown action "R77" ignored'] and log == []
    bad = {"R04": {"decision": "modify", "start": "2026-12-09", "end": None, "note": ""}}
    with pytest.raises(InputError, match="start is after end"):
        apply_decisions(report["actions"], bad, "x", [])
    assert finalize(normalize_bundle(sample), [])["waves"] == 0


def test_needs_approval():
    assert needs_approval("high", "high") and not needs_approval("medium", "high")
    assert needs_approval("low", "low") and not needs_approval("high", "none")


@pytest.mark.parametrize(
    "opts,msg",
    [
        ({"row_drop": 1.5}, "row_drop"),
        ({"null_delta": True}, "null_delta"),
        ({"row_spike": 0}, "row_spike"),
        ({"wide_blast": 0}, "wide_blast"),
        ({"approve_risk": "x"}, "approve_risk"),
        ({"fail_on": "x"}, "fail_on"),
        ({"review": "x"}, "review"),
    ],
)
def test_bad_options(opts, msg):
    with pytest.raises(InputError, match=msg):
        options_with_defaults(opts)
