"""The triage agent as a LangGraph StateGraph."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import __version__
from .analyze import Analyzer, RuleAnalyzer
from .bundle import load_bundle, normalize_bundle
from .detect import KINDS, detect
from .errors import InputError
from .lineage import trace
from .plan import APPROVE_RISKS, GO, apply_decisions, finalize, normalize_decisions, plan_actions
from .util import is_number, is_whole

DEFAULT_OPTIONS: dict[str, Any] = {
    "row_drop": 0.5,
    "row_spike": 1.0,
    "null_delta": 0.05,
    "wide_blast": 5,
    "approve_risk": "high",
    "fail_on": "any",
    "review": "none",
    "analyzer": "rules",
}
FAIL_ON = ("any", "high", "never")


class TriageState(TypedDict, total=False):
    bundle: Any
    options: dict[str, Any]
    decisions: dict[str, dict[str, Any]]
    lineage: dict[str, Any]
    warnings: list[str]
    notes: list[str]
    anomalies: list[dict[str, Any]]
    nodes: list[dict[str, Any]]
    roots: list[dict[str, Any]]
    diagnoses: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    review: list[dict[str, Any]]
    plan: dict[str, Any]
    report: dict[str, Any]


def options_with_defaults(options: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    out = dict(DEFAULT_OPTIONS)
    for key, value in (options or {}).items():
        if value is not None:
            out[key] = value
    for key in ("row_drop", "null_delta"):
        v = out[key]
        if not is_number(v) or not 0 < v <= 1:
            raise InputError(f"{key} must be a number above 0 and at most 1")
    if not is_number(out["row_spike"]) or out["row_spike"] <= 0:
        raise InputError("row_spike must be a positive number")
    if not is_whole(out["wide_blast"]) or out["wide_blast"] < 1:
        raise InputError("wide_blast must be a whole number of at least 1")
    out["wide_blast"] = int(out["wide_blast"])
    if out["approve_risk"] not in APPROVE_RISKS:
        raise InputError("approve_risk must be low, medium, high or none")
    if out["fail_on"] not in FAIL_ON:
        raise InputError("fail_on must be any, high or never")
    if out["review"] not in ("none", "interrupt"):
        raise InputError("review must be none or interrupt")
    return out


# ---- nodes -------------------------------------------------------------------------------


def node_load_bundle(state: TriageState) -> dict[str, Any]:
    lineage = normalize_bundle(state["bundle"])
    return {"lineage": lineage, "warnings": list(lineage["warnings"])}


def node_detect_anomalies(state: TriageState) -> dict[str, Any]:
    return detect(state["lineage"], state["options"])


def node_trace_lineage(state: TriageState) -> dict[str, Any]:
    return trace(state["lineage"], state["anomalies"])


def diagnosis_context(state: TriageState, root: dict[str, Any]) -> dict[str, Any]:
    nid = root["node"]
    node = next(n for n in state["nodes"] if n["id"] == nid)
    anomalies = [a for a in state["anomalies"] if a["node"] == nid]
    broken = [
        a["node"]
        for a in state["anomalies"]
        if a["kind"] == "task_failure"
        and a["evidence"]["cause"] == "missing_column"
        and nid in a["explained_by"]
    ]
    return {
        "node": node,
        "anomalies": anomalies,
        "broken_children": broken,
        "descendants": root["descendants"],
        "impacted": root["impacted"],
    }


def make_diagnose(analyzer: Analyzer) -> Callable[[TriageState], dict[str, Any]]:
    def node_diagnose(state: TriageState) -> dict[str, Any]:
        return {
            "diagnoses": [analyzer.diagnose(diagnosis_context(state, r)) for r in state["roots"]]
        }

    return node_diagnose


def node_plan_remediation(state: TriageState) -> dict[str, Any]:
    broken = {r["node"]: diagnosis_context(state, r)["broken_children"] for r in state["roots"]}
    actions = plan_actions(
        state["lineage"], state["roots"], state["diagnoses"], broken, state["options"]
    )
    return {"actions": actions}


def review_payload(state: TriageState, waiting: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "question": "Approve, reject or modify each high-impact action",
        "incident": state["lineage"]["incident"],
        "approve_risk": state["options"]["approve_risk"],
        "pending": [
            {
                "action": a["id"],
                "kind": a["kind"],
                "root": a["root"],
                "target": a["target"],
                "risk": a["risk"],
                "reasons": a["reasons"],
                "summary": a["summary"],
                "scope": a["scope"],
                "partitions": a["partitions"],
            }
            for a in waiting
        ],
    }


def node_human_review(state: TriageState) -> dict[str, Any]:
    warnings = list(state["warnings"])
    actions, log = apply_decisions(
        state["actions"], state.get("decisions") or {}, "decisions file", warnings
    )
    waiting = [a for a in actions if a["status"] == "pending"]
    if waiting and state["options"]["review"] == "interrupt":
        answer = interrupt(review_payload({**state, "actions": actions}, waiting))
        actions, more = apply_decisions(actions, normalize_decisions(answer), "reviewer", warnings)
        log += more
    return {"actions": actions, "review": log, "warnings": warnings}


def node_finalize_plan(state: TriageState) -> dict[str, Any]:
    return {"plan": finalize(state["lineage"], state["actions"])}


def node_report(state: TriageState) -> dict[str, Any]:
    return {"report": build_report(state)}


def route_after_detect(state: TriageState) -> str:
    return "trace_lineage" if state["anomalies"] else "report"


def route_after_plan(state: TriageState) -> str:
    if state.get("decisions") or any(a["status"] == "pending" for a in state["actions"]):
        return "human_review"
    return "finalize_plan"


def build_graph(analyzer: Optional[Analyzer] = None, checkpointer: Any = None) -> Any:
    """Compile the triage graph. Pass a checkpointer to pause for human review."""
    g = StateGraph(TriageState)
    g.add_node("load_bundle", node_load_bundle)
    g.add_node("detect_anomalies", node_detect_anomalies)
    g.add_node("trace_lineage", node_trace_lineage)
    g.add_node("diagnose", make_diagnose(analyzer or RuleAnalyzer()))
    g.add_node("plan_remediation", node_plan_remediation)
    g.add_node("human_review", node_human_review)
    g.add_node("finalize_plan", node_finalize_plan)
    g.add_node("report", node_report)
    g.add_edge(START, "load_bundle")
    g.add_edge("load_bundle", "detect_anomalies")
    g.add_conditional_edges("detect_anomalies", route_after_detect, ["trace_lineage", "report"])
    g.add_edge("trace_lineage", "diagnose")
    g.add_edge("diagnose", "plan_remediation")
    g.add_conditional_edges("plan_remediation", route_after_plan, ["human_review", "finalize_plan"])
    g.add_edge("human_review", "finalize_plan")
    g.add_edge("finalize_plan", "report")
    g.add_edge("report", END)
    return g.compile(checkpointer=checkpointer)


def mermaid() -> str:
    return build_graph().get_graph().draw_mermaid()


# ---- report ------------------------------------------------------------------------------


def build_report(state: TriageState) -> dict[str, Any]:
    opts = state["options"]
    lineage = state["lineage"]
    anomalies = state.get("anomalies") or []
    nodes = state.get("nodes") or trace(lineage, [])["nodes"]
    roots = state.get("roots") or []
    diagnoses = state.get("diagnoses") or []
    actions = state.get("actions") or []
    plan = state.get("plan") or {"fixes": [], "rerun": [], "waves": 0, "held": []}
    by_kind = {k: 0 for k in KINDS}
    for a in anomalies:
        by_kind[a["kind"]] += 1
    roles = {"root_cause": 0, "victim": 0, "healthy": 0}
    for n in nodes:
        roles[n["role"]] += 1
    pending = sum(1 for a in actions if a["status"] == "pending")
    if not anomalies:
        status = "healthy"
    elif pending:
        status = "awaiting_approval"
    else:
        status = "ready"
    if opts["fail_on"] == "any":
        fail = bool(roots)
    elif opts["fail_on"] == "high":
        fail = any(a["risk"] == "high" for a in actions)
    else:
        fail = False
    lnodes = lineage["nodes"]
    root_out = []
    for r, d in zip(roots, diagnoses):
        n = lnodes[r["node"]]
        root_out.append(
            {
                "node": r["node"],
                "task": n["task"],
                "owner": n["owner"],
                "tier": n["tier"],
                **{
                    k: d[k] for k in ("category", "summary", "suggestion", "confidence", "analyzer")
                },
                "primary": d["primary"],
                "anomalies": r["anomalies"],
                "unexplained": r["unexplained"],
                "blast_radius": r["blast_radius"],
                "descendants": r["descendants"],
                "impacted": r["impacted"],
                "tier1_in_scope": r["tier1_in_scope"],
            }
        )
    summary = {
        "nodes": len(lineage["order"]),
        "edges": lineage["edges"],
        "anomalies": len(anomalies),
        "by_kind": by_kind,
        "root_causes": roles["root_cause"],
        "victims": roles["victim"],
        "healthy": roles["healthy"],
        "actions": len(actions),
        "approval_required": sum(1 for a in actions if a["requires_approval"]),
        "pending": pending,
        "approved": sum(1 for a in actions if a["status"] in GO),
        "rejected": sum(1 for a in actions if a["status"] == "rejected"),
        "rerun_tables": len(plan["rerun"]),
        "waves": plan["waves"],
        "status": status,
        "fail": fail,
    }
    return {
        "tool": "pipetriage",
        "version": __version__,
        "incident": lineage["incident"],
        "summary": summary,
        "options": {k: opts[k] for k in DEFAULT_OPTIONS if k != "review"},
        "root_causes": root_out,
        "actions": actions,
        "review": state.get("review") or [],
        "plan": plan,
        "anomalies": anomalies,
        "nodes": nodes,
        "notes": state.get("notes") or [],
        "warnings": state.get("warnings") or [],
    }


# ---- running it --------------------------------------------------------------------------

Reviewer = Callable[[dict[str, Any]], Any]


def _bundle(value: Any) -> Any:
    if isinstance(value, (str, Path)):
        return load_bundle(value)
    return value


def initial_state(bundle: Any, options: dict[str, Any], decisions: Any = None) -> TriageState:
    return {
        "bundle": _bundle(bundle),
        "options": options,
        "decisions": normalize_decisions(decisions),
    }


def triage(
    bundle: Any,
    *,
    decisions: Any = None,
    reviewer: Optional[Reviewer] = None,
    analyzer: Optional[Analyzer] = None,
    checkpointer: Any = None,
    thread_id: str = "pipetriage",
    options: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Run the whole graph and return the report.

    bundle is a path or the parsed incident bundle. decisions settles actions up front;
    reviewer is called with the interrupt payload for anything still waiting and returns
    {action id: "approve" | "reject" | {"decision": "modify", ...}}. Without a reviewer,
    actions that need approval stay pending and their backfills are held.
    """
    an = analyzer or RuleAnalyzer()
    opts = options_with_defaults(
        {
            **(options or {}),
            "analyzer": getattr(an, "name", type(an).__name__),
            "review": "interrupt" if reviewer else "none",
        }
    )
    state = initial_state(bundle, opts, decisions)
    graph = build_graph(an, checkpointer or (InMemorySaver() if reviewer else None))
    config = {"configurable": {"thread_id": thread_id}}
    result = graph.invoke(state, config)
    while "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        answer = reviewer(payload) if reviewer else {}
        # Wrapped, because LangGraph reads a bare dict as a map of interrupt ids.
        result = graph.invoke(Command(resume={"decisions": answer or {}}), config)
    return result["report"]


def pause(
    bundle: Any,
    *,
    decisions: Any = None,
    options: Optional[dict[str, Any]] = None,
    thread_id: str = "pipetriage",
) -> tuple[Optional[dict[str, Any]], dict[str, Any]]:
    """Run until the review gate. Returns (interrupt payload or None, report or state values)."""
    opts = options_with_defaults({**(options or {}), "review": "interrupt"})
    state = initial_state(bundle, opts, decisions)
    graph = build_graph(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": thread_id}}
    result = graph.invoke(state, config)
    if "__interrupt__" in result:
        return result["__interrupt__"][0].value, state
    return None, result["report"]


def resume(saved: dict[str, Any], answer: Any) -> dict[str, Any]:
    """Re-run a paused triage from its saved inputs and feed the answer to the interrupt.

    The engine is deterministic, so the graph stops at the same review gate; Command(resume=...)
    then hands the reviewer's decisions to the waiting human_review node.
    """
    opts = options_with_defaults({**saved.get("options", {}), "review": "interrupt"})
    state = initial_state(saved["bundle"], opts, saved.get("decisions"))
    graph = build_graph(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": saved.get("thread_id") or "pipetriage"}}
    result = graph.invoke(state, config)
    if "__interrupt__" in result:
        result = graph.invoke(Command(resume={"decisions": answer or {}}), config)
    return result["report"]
