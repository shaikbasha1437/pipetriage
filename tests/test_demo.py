"""The browser demo must produce exactly what the Python package produces."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from conftest import ROOT, tiny
from pipetriage import __version__
from pipetriage.detect import classify_log, compare_types, type_info
from pipetriage.errors import InputError
from pipetriage.graph import build_graph, initial_state, options_with_defaults
from pipetriage.report import render_markdown, render_text
from pipetriage.sample import DECISIONS, EXPECTED, sample_files
from pipetriage.util import fmt2, fmt_count, fmt_num, fmt_pct, is_date

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

SAMPLE = sample_files()
INCIDENT = SAMPLE["incident.json"]


def J(obj):
    return json.dumps(obj)


def with_runs(*runs, **over):
    return J(tiny(runs=list(runs), **over))


EDGE_BUNDLES = [
    with_runs({"node": "a", "status": "failed", "log": "permission denied for schema raw"},
              {"node": "b", "status": "skipped"}, {"node": "c", "status": "Upstream-Failed"}),
    with_runs({"node": "a", "status": "error", "log": ["line one", "ParseException: unexpected token ';'"]},
              {"node": "b", "status": "upstream_failed"}),
    with_runs({"node": "a", "status": "failed", "log": "Connection refused by the source"},
              {"node": "a", "status": "failed", "log": "Connection refused by the source"}),
    with_runs({"node": "a", "status": "failed", "log": "assertion failed: not_null test on id"}),
    with_runs({"node": "a", "status": "failed", "log": "x" * 200}),
    with_runs({"node": "a", "status": "failed"}),
    with_runs({"node": "b", "status": "failed", "log": "column foo does not exist"}),
    with_runs({"node": "b", "status": "timeout", "attempts": 2}),
    with_runs({"node": "c", "status": "upstream_failed"}, {"node": "ghost", "status": "ok"}),
    J(tiny(metrics=[{"node": "a", "rows": 10, "baseline_rows": 100, "freshness_hours": 9},
                    {"node": "b", "rows": 1000, "baseline_rows": 100}, {"node": "c", "rows": 0, "baseline_rows": 5},
                    {"node": "ghost", "rows": 1}])),
    J(tiny(metrics=[{"node": "a", "rows": 350, "baseline_rows": 100}, {"node": "b", "rows": 400, "baseline_rows": 100},
                    {"node": "c", "freshness_hours": 7.25}])),
    J(tiny(metrics=[{"node": "b", "null_rates": {"x": 0.06, "y": 0.5, "z": 0.2}, "baseline_null_rates": {"x": 0.01, "z": 0.199}},
                    {"node": "c", "null_rates": {"x": 0.3}}])),
    J(tiny(metrics=[{"node": "a", "schema": {"id": "INT", "amount": "numeric(12, 4)", "ts": "date", "flag": "boolean",
                                             "name": "varchar(10)", "blob": "variant", "cnt": "bigint"},
                     "baseline_schema": {"id": "bigint", "amount": "decimal(12,2)", "ts": "timestamp", "flag": "bool",
                                         "name": "string", "blob": "json", "cnt": "int", "gone": "text"},
                     "bad_since": "2026-12-01"},
                    {"node": "c", "null_rates": {"q": 0.2}}])),
    J(tiny(metrics=[{"node": "a", "schema": {"id": "bigint", "extra": "text", "v": "varchar(20)", "d": "double"},
                     "baseline_schema": {"id": "int", "v": "varchar(10)", "d": "float"}}])),
    J(tiny(metrics=[{"node": "a", "schema": {"user_key": "bigint"}, "baseline_schema": {"user_id": "bigint"}},
                    {"node": "b", "null_rates": {"user_key": 0.9}}])),
    J(tiny(nodes=[{"id": "a", "tier": 1, "sla_hours": 1}, {"id": "b", "tier": 1.0}, {"id": "c", "task": "t_c", "kind": "export", "owner": "x"}],
           metrics=[{"node": "a", "freshness_hours": 2}, {"node": "b", "freshness_hours": 50}])),
    J(tiny(nodes=[{"id": "a"}, {"id": "b"}, {"id": "c", "sla_hours": 1}], metrics=[{"node": "c", "freshness_hours": 2}])),
    J(tiny(edges=[{"from": "a", "to": "b"}, {"from": "a", "to": "b"}, "a -> c"],
           runs=[{"node": "a", "status": "failed", "log": "OOM"}, {"node": "b", "status": "upstream_failed"},
                 {"node": "c", "status": "running"}])),
    J(tiny()),
    J(tiny(edges=[])),
]  # fmt: skip

BAD_BUNDLES = [
    "[1, 2]",
    "{bad",
    J({"nodes": []}),
    J(tiny(incident={"run_date": "2026-02-30"})),
    J(tiny(incident=[1])),
    J(tiny(nodes=[{"id": " "}])),
    J(tiny(nodes=[{"id": "a"}, {"id": "a"}])),
    J(tiny(nodes=[{"id": "a", "tier": 4}])),
    J(tiny(nodes=[{"id": "a", "tier": None}])),
    J(tiny(nodes=[{"id": "a", "sla_hours": -1}])),
    J(tiny(edges={"a": "b"})),
    J(tiny(edges=[["a"]])),
    J(tiny(edges=["a -> zz"])),
    J(tiny(edges=["a -> b", "b -> a"])),
    J(tiny(edges=["a -> a"])),
    J(tiny(runs={"a": 1})),
    J(tiny(runs=[{"status": "failed"}])),
    J(tiny(runs=[{"node": "a", "status": "exploded"}])),
    J(tiny(runs=[{"node": "a"}])),
    J(tiny(runs=[{"node": "a", "status": "failed", "attempts": 0}])),
    J(tiny(runs=[{"node": "a", "status": "failed", "duration_min": "long"}])),
    J(tiny(metrics="x")),
    J(tiny(metrics=[{"rows": 1}])),
    J(tiny(metrics=[{"node": "a", "rows": True}])),
    J(tiny(metrics=[{"node": "a", "null_rates": [1]}])),
    J(tiny(metrics=[{"node": "a", "null_rates": {"x": 1.5}}])),
    J(tiny(metrics=[{"node": "a", "schema": "x"}])),
    J(tiny(metrics=[{"node": "a", "schema": {"x": 1}}])),
    J(tiny(metrics=[{"node": "a", "bad_since": "yesterday"}])),
    J(tiny(metrics=[{"node": "a", "bad_since": "2026-12-08"}])),
]

RUNS = (
    [{"bundle": INCIDENT}, {"bundle": INCIDENT, "decisions": DECISIONS},
     {"bundle": INCIDENT, "reviewer": {"R01": "reject", "R04": "approve"}},
     {"bundle": INCIDENT, "decisions": {"R02": "no", "R03": "reject", "R99": "yes"},
      "reviewer": [{"action": "R01", "decision": "approve", "note": " ok "},
                   {"action": "R10", "decision": "modify", "end": "2026-12-08"}, {"action": "R04", "decision": "y"}]},
     {"bundle": INCIDENT, "reviewer": {"decisions": {"R01": "approve", "R02": "approve", "R04": "approve", "R10": "reject"}}},
     {"bundle": INCIDENT, "decisions": {"R01": "approve", "R02": "approve", "R04": "approve", "R10": "approve"}},
     {"bundle": INCIDENT, "options": {"approve_risk": "medium", "wide_blast": 2}, "reviewer": {"R03": "reject"}},
     {"bundle": INCIDENT, "options": {"approve_risk": "low", "fail_on": "high"}},
     {"bundle": INCIDENT, "options": {"approve_risk": "none", "fail_on": "never"}},
     {"bundle": INCIDENT, "options": {"row_drop": 0.1, "null_delta": 0.01, "row_spike": 0.01}},
     {"bundle": INCIDENT, "decisions": {"R04": {"decision": "modify", "start": "2026-12-08"}}},
     {"bundle": INCIDENT, "decisions": {"R04": {"decision": "modify", "note": "same range"}, "R05": "reject"}},
     {"bundle": INCIDENT, "decisions": {"R04": "maybe"}},
     {"bundle": INCIDENT, "decisions": {"R04": {"decision": "modify", "start": "2026-13-01"}}},
     {"bundle": INCIDENT, "decisions": {"R04": {"decision": "modify", "start": "2026-12-07", "end": "2026-12-01"}}},
     {"bundle": INCIDENT, "decisions": [{"decision": "approve"}]},
     {"bundle": INCIDENT, "decisions": "approve"},
     {"bundle": INCIDENT, "decisions": {"decisions": None}},
     {"bundle": INCIDENT, "options": {"row_drop": 0}},
     {"bundle": INCIDENT, "options": {"row_spike": -1}},
     {"bundle": INCIDENT, "options": {"wide_blast": 1.5}},
     {"bundle": INCIDENT, "options": {"approve_risk": "huge"}},
     {"bundle": INCIDENT, "options": {"fail_on": "sometimes"}}]
    + [{"bundle": b} for b in EDGE_BUNDLES]
    + [{"bundle": b, "options": {"approve_risk": "low"}, "reviewer": {"R01": "approve", "R02": "reject"}}
       for b in EDGE_BUNDLES]
    + [{"bundle": b} for b in BAD_BUNDLES]
)  # fmt: skip

HELPERS = {
    "num": [0, 1, -1, 0.5, 0.125, 0.0005, 0.0015, 2.675, 1234567, 1234567.891, -0.004, 0.31, 99.995, 1e-07, 3.5],
    "dates": ["2026-12-07", "2024-02-29", "2026-02-29", "2026-00-10", "2026-12-32", "26-12-07", "2026-1-07", 7],
    "types": [["int", "bigint"], ["bigint", "int"], ["decimal(18,2)", "decimal(10,2)"], ["decimal", "decimal(38,0)"],
              ["varchar(10)", "string"], ["timestamp", "date"], ["TEXT", "varchar(5)"], ["json", "variant"],
              ["double precision", "float"], ["boolean", "bool"], ["numeric ( 9 , 3 )", "numeric(9,3)"]],
    "logs": [["timeout", ""], ["failed", "Connection timed out"], ["failed", "java.lang.OutOfMemoryError"],
             ["failed", "deadline exceeded"], ["failed", "AccessDenied"], ["failed", "no such column: x"],
             ["failed", "Syntax error near FROM"], ["failed", "duplicate key value"], ["failed", "boom"],
             ["failed", "Room for improvement"]],
}  # fmt: skip


def run_python(run):
    try:
        opts = options_with_defaults({**run.get("options", {}), "review": "interrupt"})
        from pipetriage.bundle import parse_bundle_text

        state = initial_state(parse_bundle_text(run["bundle"]), opts, run.get("decisions"))
        graph = build_graph(checkpointer=InMemorySaver())
        config = {"configurable": {"thread_id": "parity"}}
        trace, waiting, payload = [], [], None
        stream = graph.stream(state, config, stream_mode="updates")
        for _ in range(2):
            for chunk in stream:
                for node, value in chunk.items():
                    if node == "__interrupt__":
                        payload = value[0].value
                        waiting = [p["action"] for p in payload["pending"]]
                    else:
                        trace.append(node)
            if not graph.get_state(config).next:
                break
            stream = graph.stream(
                Command(resume={"decisions": run.get("reviewer") or {}}),
                config,
                stream_mode="updates",
            )
        report = graph.get_state(config).values["report"]
        return {"waiting": waiting, "payload": payload, "trace": trace, "report": report}
    except InputError as exc:
        return {"error": str(exc)}


@pytest.fixture(scope="module")
def js_results(tmp_path_factory):
    if NODE is None:
        pytest.skip("node is not installed")
    job = tmp_path_factory.mktemp("parity") / "job.json"
    job.write_text(json.dumps({"runs": RUNS, "helpers": HELPERS}), encoding="utf-8")
    proc = subprocess.run(
        [NODE, str(ROOT / "tests" / "parity_driver.js"), str(job)],
        capture_output=True, text=True, check=True, encoding="utf-8",
    )  # fmt: skip
    return json.loads(proc.stdout)


@needs_node
@pytest.mark.parametrize("n", range(len(RUNS)))
def test_demo_matches_python(js_results, n):
    py = run_python(RUNS[n])
    got = js_results["runs"][n]
    if "error" in py:
        if py["error"].startswith("not valid JSON"):
            assert got["error"].startswith("not valid JSON")
        else:
            assert got == py
        return
    assert "error" not in got, got
    assert got["waiting"] == py["waiting"]
    assert got["payload"] == py["payload"]
    assert got["trace"] == py["trace"]
    assert got["report"] == py["report"]
    assert got["text"] == render_text(py["report"])
    assert got["markdown"] == render_markdown(py["report"])
    assert json.loads(got["json"]) == py["report"]


@needs_node
def test_demo_helpers_and_sample_match(js_results):
    assert js_results["version"] == __version__
    assert js_results["sample"] == {k: SAMPLE[k] for k in ("incident.json", "decisions.json")}
    assert [(e["node"], e["category"], e["why"]) for e in js_results["expected"]] == EXPECTED
    h = js_results["helpers"]
    assert h["num"] == [
        [fmt_num(x), fmt_count(x), fmt_pct(x), fmt_pct(x, True), fmt2(x)] for x in HELPERS["num"]
    ]
    assert h["dates"] == [is_date(d) for d in HELPERS["dates"]]
    assert h["types"] == [[list(type_info(a)), compare_types(a, b)] for a, b in HELPERS["types"]]
    assert h["logs"] == [classify_log(s, log) for s, log in HELPERS["logs"]]


def test_parity_runs_cover_every_path():
    traces = {tuple(run_python(r).get("trace", ())) for r in RUNS}
    full = ("load_bundle", "detect_anomalies", "trace_lineage", "diagnose", "plan_remediation")
    assert full + ("human_review", "finalize_plan", "report") in traces
    assert full + ("finalize_plan", "report") in traces
    assert ("load_bundle", "detect_anomalies", "report") in traces
    errors = [r for r in map(run_python, RUNS) if "error" in r]
    assert len(errors) >= len(BAD_BUNDLES)
    paused = [r for r in map(run_python, RUNS) if r.get("waiting")]
    assert len(paused) > 5


def test_demo_page_references_its_scripts():
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    for name in ("data.js", "pipetriage.js", "demo.js", "styles.css"):
        assert name in html
        assert (ROOT / "docs" / name).exists()
    assert "<\\/" not in html


def test_data_js_is_current():
    import importlib.util

    spec = importlib.util.spec_from_file_location("bs", ROOT / "scripts" / "build_samples.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert (ROOT / "docs" / "data.js").read_text(encoding="utf-8") == mod.data_js()
