from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from conftest import tiny
from pipetriage import build_graph, mermaid, triage
from pipetriage.graph import initial_state, options_with_defaults, pause, resume
from pipetriage.sample import DECISIONS


def _state(sample, **opts):
    return initial_state(sample, options_with_defaults({"review": "interrupt", **opts}))


def test_interrupt_and_resume_with_a_checkpointer(sample):
    graph = build_graph(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "t1"}}
    first = graph.invoke(_state(sample), config)
    assert "__interrupt__" in first and "report" not in first
    payload = first["__interrupt__"][0].value
    assert [p["action"] for p in payload["pending"]] == ["R01", "R02", "R04", "R10"]
    assert payload["pending"][0]["kind"] == "schema_fix"
    assert graph.get_state(config).next == ("human_review",)
    done = graph.invoke(Command(resume={"decisions": DECISIONS}), config)
    s = done["report"]["summary"]
    assert s["pending"] == 0 and s["rerun_tables"] == 17 and s["waves"] == 5
    assert [r["by"] for r in done["report"]["review"]] == ["reviewer"] * 4
    r04 = next(a for a in done["report"]["actions"] if a["id"] == "R04")
    assert r04["status"] == "modified" and r04["partitions"]["start"] == "2026-12-04"


def test_reject_resume_holds_the_backfill(sample):
    graph = build_graph(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "t2"}}
    graph.invoke(_state(sample), config)
    done = graph.invoke(Command(resume={"decisions": {"R10": "reject"}}), config)
    held = done["report"]["plan"]["held"]
    assert {
        "action": "R10",
        "root": "int.order_items_enriched",
        "reason": "backfill rejected",
    } in held
    assert "int.order_items_enriched" not in [r["node"] for r in done["report"]["plan"]["rerun"]]


def test_streamed_node_order(sample):
    graph = build_graph(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "t3"}}
    nodes = [next(iter(c)) for c in graph.stream(_state(sample), config, stream_mode="updates")]
    assert nodes == [
        "load_bundle", "detect_anomalies", "trace_lineage", "diagnose", "plan_remediation",
        "__interrupt__",
    ]  # fmt: skip
    nodes = [
        next(iter(c))
        for c in graph.stream(Command(resume={"decisions": {}}), config, stream_mode="updates")
    ]
    assert nodes == ["human_review", "finalize_plan", "report"]


def test_healthy_bundle_skips_straight_to_report():
    report = triage(tiny())
    assert report["summary"]["status"] == "healthy" and not report["summary"]["fail"]
    assert report["summary"]["healthy"] == 3 and report["plan"]["rerun"] == []


def test_no_approval_needed_skips_review(sample):
    graph = build_graph()
    out = graph.invoke(initial_state(sample, options_with_defaults({"approve_risk": "none"})))
    assert out["report"]["summary"]["approval_required"] == 0
    assert out["report"]["summary"]["rerun_tables"] == 17


def test_triage_with_reviewer_and_path(tmp_path, sample):
    import json

    p = tmp_path / "incident.json"
    p.write_text(json.dumps(sample), encoding="utf-8")
    seen = []

    def reviewer(payload):
        seen.append(payload["question"])
        return None

    report = triage(str(p), reviewer=reviewer, options={"fail_on": "never"})
    assert seen and report["summary"]["pending"] == 4 and not report["summary"]["fail"]
    assert report["summary"]["status"] == "awaiting_approval"


def test_pause_and_resume_round_trip(sample):
    payload, state = pause(sample)
    assert [p["action"] for p in payload["pending"]] == ["R01", "R02", "R04", "R10"]
    saved = {
        "bundle": state["bundle"],
        "options": {"fail_on": "high"},
        "decisions": state["decisions"],
    }
    report = resume(saved, {"R01": "approve", "R02": "approve", "R04": "approve", "R10": "approve"})
    assert report["summary"]["pending"] == 0 and report["summary"]["fail"]
    none, report = pause(sample, options={"approve_risk": "none"})
    assert none is None and report["summary"]["status"] == "ready"
    assert (
        resume({"bundle": sample, "options": {"approve_risk": "none"}}, {})["summary"]["pending"]
        == 0
    )


def test_fail_on_high(sample):
    assert triage(sample, options={"fail_on": "high"})["summary"]["fail"]
    report = triage(sample, options={"fail_on": "high", "wide_blast": 99, "approve_risk": "none"})
    assert report["summary"]["fail"]  # tier-1 backfills are still high risk


def test_mermaid_has_every_node():
    text = mermaid()
    for node in ("load_bundle", "detect_anomalies", "trace_lineage", "diagnose", "plan_remediation",
                 "human_review", "finalize_plan", "report"):  # fmt: skip
        assert node in text
