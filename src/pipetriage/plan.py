"""Turn diagnoses into remediation and backfill actions, apply review decisions, and order the
reruns topologically."""

from __future__ import annotations

from typing import Any

from .errors import InputError
from .util import date_range, days_inclusive, is_date, plural

RISKS = ("low", "medium", "high")
APPROVE_RISKS = ("low", "medium", "high", "none")

FIX_ACTIONS = {
    "schema_change": "schema_fix",
    "resource_exhaustion": "rerun_with_more_resources",
    "timeout": "rerun_with_longer_timeout",
    "permissions": "restore_access",
    "sql_error": "fix_sql",
    "source_connectivity": "restore_source_connection",
    "data_quality_test": "investigate_failed_test",
    "unknown_failure": "investigate_failure",
    "source_stall": "restart_ingestion",
    "stale_data": "restart_schedule",
    "data_quality": "quarantine_and_fix_source",
    "volume_anomaly": "investigate_volume",
    "incomplete_lineage": "complete_lineage",
}

GO = ("approved", "modified", "auto_approved")

APPROVE = ("approve", "approved", "yes", "y", "ok")
REJECT = ("reject", "rejected", "no", "n")
MODIFY = ("modify", "modified", "change")


def needs_approval(risk: str, approve_risk: str) -> bool:
    return approve_risk != "none" and RISKS.index(risk) >= RISKS.index(approve_risk)


def _listing(items: list[str], limit: int = 3) -> str:
    text = ", ".join(items[:limit])
    return text + (f" and {len(items) - limit} more" if len(items) > limit else "")


def plan_actions(
    lineage: dict[str, Any],
    roots: list[dict[str, Any]],
    diagnoses: list[dict[str, Any]],
    broken: dict[str, list[str]],
    options: dict[str, Any],
) -> list[dict[str, Any]]:
    nodes = lineage["nodes"]
    run_date = lineage["incident"]["run_date"]
    actions: list[dict[str, Any]] = []

    def add(**kw: Any) -> None:
        kw["id"] = f"R{len(actions) + 1:02d}"
        kw["requires_approval"] = needs_approval(kw["risk"], options["approve_risk"])
        kw["status"] = "pending" if kw["requires_approval"] else "auto_approved"
        kw["decided_by"] = None if kw["requires_approval"] else "policy"
        kw["note"] = ""
        actions.append({k: kw[k] for k in ACTION_KEYS})

    for root, diag in zip(roots, diagnoses):
        nid = root["node"]
        node = nodes[nid]
        kind = FIX_ACTIONS[diag["category"]]
        if kind == "schema_fix":
            risk, reasons = "high", ["schema-breaking change"]
            target = broken.get(nid) or [nid]
        elif node["tier"] == 1:
            risk, reasons, target = "medium", [f"tier-1 table {nid}"], [nid]
        else:
            risk, reasons, target = "low", [], [nid]
        add(root=nid, kind=kind, target=target, risk=risk, reasons=reasons,
            summary=diag["suggestion"], scope=[], partitions=None)  # fmt: skip

        scope = [nid] + root["descendants"]
        reasons = []
        tier1 = [x for x in scope if nodes[x]["tier"] == 1]
        if tier1:
            reasons.append(f"tier-1 tables in scope: {_listing(tier1)}")
        if root["blast_radius"] >= options["wide_blast"]:
            reasons.append(f"wide blast radius: {plural(root['blast_radius'], 'downstream table')}")
        if reasons:
            risk = "high"
        elif any(nodes[x]["tier"] == 2 for x in scope):
            risk, reasons = "medium", ["tier-2 tables in scope"]
        else:
            risk = "low"
        since = (node["metrics"] or {}).get("bad_since") or run_date
        parts = {"start": since, "end": run_date, "days": days_inclusive(since, run_date)}
        summary = (
            f"Backfill {nid} and {plural(len(root['descendants']), 'downstream table')} for "
            f"{date_range(since, run_date)} ({plural(parts['days'], 'day')}) in topological order."
        )
        add(root=nid, kind="backfill", target=[nid], risk=risk, reasons=reasons,
            summary=summary, scope=scope, partitions=parts)  # fmt: skip
    return actions


ACTION_KEYS = (
    "id", "root", "kind", "target", "risk", "requires_approval", "status", "decided_by",
    "reasons", "summary", "scope", "partitions", "note",
)  # fmt: skip


def _decision(key: str, value: Any) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    if isinstance(value, dict):
        extra = value
        value = value.get("decision")
    word = value.strip().lower() if isinstance(value, str) else ""
    if word in APPROVE:
        out = {"decision": "approve"}
    elif word in REJECT:
        out = {"decision": "reject"}
    elif word in MODIFY:
        out = {"decision": "modify"}
    else:
        raise InputError(f'decision for "{key}" must be approve, reject or modify')
    for field in ("start", "end"):
        v = extra.get(field)
        if v is not None and not is_date(v):
            raise InputError(f'decision for "{key}": {field} must be a date like 2026-12-07')
        out[field] = v
    note = extra.get("note")
    out["note"] = note.strip() if isinstance(note, str) else ""
    if out["start"] and out["end"] and out["start"] > out["end"]:
        raise InputError(f'decision for "{key}": start is after end')
    return out


def normalize_decisions(raw: Any) -> dict[str, dict[str, Any]]:
    """Accept {"decisions": {...}}, {id: decision} or [{"action": id, "decision": ...}]."""
    if raw is None:
        return {}
    if isinstance(raw, dict) and "decisions" in raw:
        raw = raw["decisions"]
    out: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            out[str(key)] = _decision(str(key), value)
        return out
    if isinstance(raw, list):
        for i, item in enumerate(raw):
            if not isinstance(item, dict) or not isinstance(item.get("action"), str):
                raise InputError(f'decisions[{i}] needs an "action" id')
            out[item["action"]] = _decision(item["action"], item)
        return out
    raise InputError("decisions must be an object or a list")


def apply_decisions(
    actions: list[dict[str, Any]],
    decisions: dict[str, dict[str, Any]],
    by: str,
    warnings: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    index = {a["id"]: i for i, a in enumerate(actions)}
    out = [{**a} for a in actions]
    log: list[dict[str, Any]] = []
    for key, d in decisions.items():
        if key not in index:
            warnings.append(f'decision for unknown action "{key}" ignored')
            continue
        a = out[index[key]]
        a["status"] = {"approve": "approved", "reject": "rejected", "modify": "modified"}[
            d["decision"]
        ]
        a["decided_by"] = by
        a["note"] = d["note"]
        if d["decision"] == "modify" and a["partitions"] and (d["start"] or d["end"]):
            start = d["start"] or a["partitions"]["start"]
            end = d["end"] or a["partitions"]["end"]
            if start > end:
                raise InputError(f'decision for "{key}": start is after end')
            a["partitions"] = {"start": start, "end": end, "days": days_inclusive(start, end)}
        log.append({"action": key, "decision": d["decision"], "by": by, "note": d["note"]})
    return out, log


def finalize(lineage: dict[str, Any], actions: list[dict[str, Any]]) -> dict[str, Any]:
    nodes = lineage["nodes"]
    pos = {n: i for i, n in enumerate(lineage["order"])}
    fixes = {a["root"]: a for a in actions if a["kind"] != "backfill"}
    held: list[dict[str, Any]] = []
    ranges: dict[str, dict[str, Any]] = {}
    for a in actions:
        if a["kind"] != "backfill":
            if a["status"] not in GO:
                why = "rejected" if a["status"] == "rejected" else "waiting for approval"
                held.append({"action": a["id"], "root": a["root"], "reason": why})
            continue
        fix = fixes[a["root"]]
        if a["status"] == "rejected":
            held.append({"action": a["id"], "root": a["root"], "reason": "backfill rejected"})
            continue
        if a["status"] not in GO:
            held.append(
                {"action": a["id"], "root": a["root"], "reason": "backfill waiting for approval"}
            )
            continue
        if fix["status"] not in GO:
            how = "was rejected" if fix["status"] == "rejected" else "is waiting for approval"
            held.append({"action": a["id"], "root": a["root"], "reason": f"fix {fix['id']} {how}"})
            continue
        p = a["partitions"]
        for n in a["scope"]:
            r = ranges.setdefault(n, {"start": p["start"], "end": p["end"], "roots": []})
            r["start"] = min(r["start"], p["start"])
            r["end"] = max(r["end"], p["end"])
            r["roots"].append(a["root"])
    wave: dict[str, int] = {}
    for n in lineage["order"]:
        if n in ranges:
            wave[n] = 1 + max((wave[p] for p in nodes[n]["parents"] if p in wave), default=0)
    rerun = []
    for n in sorted(ranges, key=lambda x: (wave[x], pos[x])):
        r = ranges[n]
        rerun.append(
            {
                "node": n,
                "task": nodes[n]["task"],
                "wave": wave[n],
                "tier": nodes[n]["tier"],
                "start": r["start"],
                "end": r["end"],
                "days": days_inclusive(r["start"], r["end"]),
                "roots": sorted(set(r["roots"]), key=lambda x: pos[x]),
            }
        )
    return {
        "fixes": [a["id"] for a in actions if a["kind"] != "backfill" and a["status"] in GO],
        "rerun": rerun,
        "waves": max(wave.values(), default=0),
        "held": held,
    }
