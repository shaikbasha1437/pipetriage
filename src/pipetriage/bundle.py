"""Read and check an incident bundle: the lineage DAG, task runs and table metrics."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import InputError
from .util import check_date, is_number, is_whole

STATUSES = {
    "success": "success",
    "succeeded": "success",
    "ok": "success",
    "passed": "success",
    "failed": "failed",
    "failure": "failed",
    "error": "failed",
    "timeout": "timeout",
    "timed_out": "timeout",
    "timedout": "timeout",
    "upstream_failed": "upstream_failed",
    "upstream_skipped": "upstream_failed",
    "skipped": "upstream_failed",
    "running": "running",
    "queued": "running",
}


def load_bundle(path: str | Path) -> Any:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror or exc}") from None
    return parse_bundle_text(text)


def parse_bundle_text(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as exc:
        raise InputError(f"not valid JSON: {exc}") from None


def _str(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _nonneg(value: Any, what: str) -> Any:
    if value is None:
        return None
    if not is_number(value) or value < 0:
        raise InputError(f"{what} must be a non-negative number")
    return value


def _rates(value: Any, what: str) -> dict[str, float]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise InputError(f"{what} must be an object of column: rate")
    out = {}
    for col, rate in value.items():
        if not is_number(rate) or not 0 <= rate <= 1:
            raise InputError(f"{what}.{col} must be a number from 0 to 1")
        out[col] = rate
    return out


def _schema(value: Any, what: str) -> Any:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise InputError(f"{what} must be an object of column: type")
    out = {}
    for col, typ in value.items():
        if not _str(typ):
            raise InputError(f"{what}.{col} must be a type string")
        out[col] = typ
    return out


def _edge(raw: Any, i: int) -> tuple[str, str]:
    if isinstance(raw, dict):
        a, b = raw.get("from"), raw.get("to")
    elif isinstance(raw, list) and len(raw) == 2:
        a, b = raw[0], raw[1]
    elif isinstance(raw, str) and "->" in raw:
        a, _, b = raw.partition("->")
        a, b = a.strip(), b.strip()
    else:
        a = b = None
    if not _str(a) or not _str(b):
        raise InputError(
            f'edges[{i}] must be {{"from": ..., "to": ...}}, [from, to] or "from -> to"'
        )
    return a.strip(), b.strip()


def topo_order(ids: list[str], parents: dict[str, list[str]]) -> list[str]:
    """Kahn's algorithm, always taking the smallest ready id, so the order is stable."""
    remaining = {n: len(parents[n]) for n in ids}
    children: dict[str, list[str]] = {n: [] for n in ids}
    for n in ids:
        for p in parents[n]:
            children[p].append(n)
    ready = sorted(n for n in ids if remaining[n] == 0)
    order: list[str] = []
    while ready:
        n = ready.pop(0)
        order.append(n)
        for c in children[n]:
            remaining[c] -= 1
            if remaining[c] == 0:
                ready.append(c)
        ready.sort()
    if len(order) != len(ids):
        stuck = sorted(n for n in ids if remaining[n] > 0)
        raise InputError(f"the lineage has a cycle through: {', '.join(stuck)}")
    return order


def normalize_bundle(bundle: Any) -> dict[str, Any]:
    """Check the bundle and return the lineage with runs and metrics attached to each node."""
    if not isinstance(bundle, dict):
        raise InputError("the bundle must be a JSON object")
    warnings: list[str] = []
    inc = bundle.get("incident") or {}
    if not isinstance(inc, dict):
        raise InputError("incident must be an object")
    incident = {
        "id": str(inc.get("id") or "incident"),
        "title": str(inc.get("title") or "untitled incident"),
        "run_date": check_date(inc.get("run_date"), "incident.run_date"),
    }
    raw_nodes = bundle.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise InputError('the bundle needs a non-empty "nodes" list')
    nodes: dict[str, dict[str, Any]] = {}
    for i, raw in enumerate(raw_nodes):
        if not isinstance(raw, dict) or not _str(raw.get("id")):
            raise InputError(f'nodes[{i}] needs an "id" string')
        nid = raw["id"].strip()
        if nid in nodes:
            raise InputError(f'duplicate node id "{nid}"')
        tier = raw.get("tier", 3)
        if not is_whole(tier) or int(tier) not in (1, 2, 3):
            raise InputError(f'node "{nid}": tier must be 1, 2 or 3')
        nodes[nid] = {
            "id": nid,
            "task": raw["task"].strip() if _str(raw.get("task")) else nid,
            "kind": raw["kind"].strip() if _str(raw.get("kind")) else "",
            "owner": raw["owner"].strip() if _str(raw.get("owner")) else "unowned",
            "tier": int(tier),
            "sla_hours": _nonneg(raw.get("sla_hours"), f'node "{nid}": sla_hours'),
            "parents": [],
            "children": [],
            "run": None,
            "metrics": None,
        }
    raw_edges = bundle.get("edges") or []
    if not isinstance(raw_edges, list):
        raise InputError("edges must be a list")
    for i, raw in enumerate(raw_edges):
        a, b = _edge(raw, i)
        for x in (a, b):
            if x not in nodes:
                raise InputError(f'edge {a} -> {b} names an unknown node "{x}"')
        if a not in nodes[b]["parents"]:
            nodes[b]["parents"].append(a)
            nodes[a]["children"].append(b)
    ids = list(nodes)
    order = topo_order(ids, {n: nodes[n]["parents"] for n in ids})
    pos = {n: i for i, n in enumerate(order)}
    for n in order:
        node = nodes[n]
        node["parents"].sort(key=lambda x: pos[x])
        node["children"].sort(key=lambda x: pos[x])
        node["level"] = 1 + max((nodes[p]["level"] for p in node["parents"]), default=-1)
        if not node["kind"]:
            node["kind"] = "source" if not node["parents"] else "model"

    runs = bundle.get("runs") or []
    if not isinstance(runs, list):
        raise InputError("runs must be a list")
    counts: dict[str, int] = {}
    for i, raw in enumerate(runs):
        if not isinstance(raw, dict) or not _str(raw.get("node")):
            raise InputError(f'runs[{i}] needs a "node" string')
        nid = raw["node"].strip()
        if nid not in nodes:
            warnings.append(f'runs[{i}]: unknown node "{nid}" ignored')
            continue
        status = raw.get("status") if isinstance(raw.get("status"), str) else ""
        key = status.strip().lower().replace("-", "_").replace(" ", "_")
        if key not in STATUSES:
            raise InputError(
                f'runs[{i}]: unknown status "{status}"; use success, failed, '
                "timeout, upstream_failed, skipped or running"
            )
        attempts = raw.get("attempts")
        if attempts is not None and (not is_whole(attempts) or attempts < 1):
            raise InputError(f"runs[{i}].attempts must be a whole number of at least 1")
        log = raw.get("log") or ""
        if isinstance(log, list):
            log = "\n".join(x if isinstance(x, str) else json.dumps(x) for x in log)
        elif not isinstance(log, str):
            log = json.dumps(log)
        counts[nid] = counts.get(nid, 0) + 1
        nodes[nid]["run"] = {
            "status": STATUSES[key],
            "attempts": max(int(attempts) if attempts is not None else 1, counts[nid]),
            "duration_min": _nonneg(raw.get("duration_min"), f"runs[{i}].duration_min"),
            "timeout_min": _nonneg(raw.get("timeout_min"), f"runs[{i}].timeout_min"),
            "log": log,
        }

    metrics = bundle.get("metrics") or []
    if not isinstance(metrics, list):
        raise InputError("metrics must be a list")
    for i, raw in enumerate(metrics):
        if not isinstance(raw, dict) or not _str(raw.get("node")):
            raise InputError(f'metrics[{i}] needs a "node" string')
        nid = raw["node"].strip()
        if nid not in nodes:
            warnings.append(f'metrics[{i}]: unknown node "{nid}" ignored')
            continue
        w = f"metrics[{i}]"
        since = raw.get("bad_since")
        if since is not None:
            check_date(since, f"{w}.bad_since")
            if since > incident["run_date"]:
                raise InputError(f"{w}.bad_since is after the incident run date")
        nodes[nid]["metrics"] = {
            "rows": _nonneg(raw.get("rows"), f"{w}.rows"),
            "baseline_rows": _nonneg(raw.get("baseline_rows"), f"{w}.baseline_rows"),
            "freshness_hours": _nonneg(raw.get("freshness_hours"), f"{w}.freshness_hours"),
            "null_rates": _rates(raw.get("null_rates"), f"{w}.null_rates"),
            "baseline_null_rates": _rates(
                raw.get("baseline_null_rates"), f"{w}.baseline_null_rates"
            ),
            "schema": _schema(raw.get("schema"), f"{w}.schema"),
            "baseline_schema": _schema(raw.get("baseline_schema"), f"{w}.baseline_schema"),
            "bad_since": since,
        }
    return {
        "incident": incident,
        "order": order,
        "nodes": {n: nodes[n] for n in order},
        "edges": sum(len(nodes[n]["parents"]) for n in order),
        "warnings": warnings,
    }


def descendants(lineage: dict[str, Any], nid: str) -> list[str]:
    nodes = lineage["nodes"]
    seen: set[str] = set()
    stack = list(nodes[nid]["children"])
    while stack:
        n = stack.pop()
        if n not in seen:
            seen.add(n)
            stack.extend(nodes[n]["children"])
    return [n for n in lineage["order"] if n in seen]
