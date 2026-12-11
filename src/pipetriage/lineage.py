"""Walk the lineage: which anomalies are explained by a parent, and which nodes are root causes."""

from __future__ import annotations

from typing import Any

from .bundle import descendants

# Which kinds of anomaly on a parent can explain an anomaly of each kind on its child.
EXPLAINED_BY: dict[str, tuple[str, ...]] = {
    "upstream_failed": ("task_failure", "upstream_failed"),
    "freshness_breach": ("task_failure", "upstream_failed", "freshness_breach"),
    "volume_drop": (
        "task_failure",
        "upstream_failed",
        "freshness_breach",
        "volume_drop",
        "schema_drift",
    ),
    "volume_spike": ("volume_spike",),
    "null_spike": ("null_spike", "schema_drift"),
    "schema_drift": (),
    "task_failure": (),
}

# A task that fails on a missing column is explained by a breaking schema change upstream.
MISSING_COLUMN_EXPLAINED_BY = ("schema_drift",)

ROLES = ("root_cause", "victim", "healthy")


def _causes(anomaly: dict[str, Any]) -> tuple[str, ...]:
    if anomaly["kind"] == "task_failure" and anomaly["evidence"]["cause"] == "missing_column":
        return MISSING_COLUMN_EXPLAINED_BY
    return EXPLAINED_BY[anomaly["kind"]]


def trace(lineage: dict[str, Any], anomalies: list[dict[str, Any]]) -> dict[str, Any]:
    """Mark each anomaly with the parents that explain it and give every node a role."""
    nodes = lineage["nodes"]
    by_node: dict[str, list[dict[str, Any]]] = {n: [] for n in lineage["order"]}
    out_anoms = []
    for a in anomalies:
        a = {**a}
        by_node[a["node"]].append(a)
        out_anoms.append(a)
    for nid in lineage["order"]:
        for a in by_node[nid]:
            kinds = _causes(a)
            a["explained_by"] = [
                p for p in nodes[nid]["parents"] if any(b["kind"] in kinds for b in by_node[p])
            ]
    role: dict[str, str] = {}
    roots_of: dict[str, list[str]] = {}
    for nid in lineage["order"]:
        anoms = by_node[nid]
        if not anoms:
            role[nid] = "healthy"
        elif any(not a["explained_by"] for a in anoms):
            role[nid] = "root_cause"
        else:
            role[nid] = "victim"
        found: set[str] = {nid} if role[nid] == "root_cause" else set()
        for a in anoms:
            for p in a["explained_by"]:
                found.update(roots_of[p])
        roots_of[nid] = [n for n in lineage["order"] if n in found]
    out_nodes = []
    for nid in lineage["order"]:
        n = nodes[nid]
        st = n["run"]["status"] if n["run"] else "no_run"
        out_nodes.append(
            {
                "id": nid,
                "task": n["task"],
                "kind": n["kind"],
                "owner": n["owner"],
                "tier": n["tier"],
                "level": n["level"],
                "parents": list(n["parents"]),
                "children": list(n["children"]),
                "status": st,
                "role": role[nid],
                "anomalies": [a["id"] for a in by_node[nid]],
                "caused_by": [r for r in roots_of[nid] if r != nid],
            }
        )
    roots = []
    for nid in lineage["order"]:
        if role[nid] != "root_cause":
            continue
        desc = descendants(lineage, nid)
        scope = [nid] + desc
        roots.append(
            {
                "node": nid,
                "anomalies": [a["id"] for a in by_node[nid]],
                "unexplained": [a["id"] for a in by_node[nid] if not a["explained_by"]],
                "descendants": desc,
                "impacted": [x["id"] for x in out_nodes if nid in x["caused_by"]],
                "blast_radius": len(desc),
                "tier1_in_scope": [x for x in scope if nodes[x]["tier"] == 1],
            }
        )
    return {"anomalies": out_anoms, "nodes": out_nodes, "roots": roots}
