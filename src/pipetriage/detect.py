"""Anomaly detectors: task runs and logs, row counts, null rates, freshness and schema drift."""

from __future__ import annotations

import re
from typing import Any, Optional

from .util import fmt_count, fmt_num, fmt_pct, plural, r4

KINDS = (
    "task_failure",
    "upstream_failed",
    "schema_drift",
    "freshness_breach",
    "volume_drop",
    "volume_spike",
    "null_spike",
)

# Checked in order; the first pattern found in a failed task's log names the cause.
CAUSES = (
    ("oom", r"out ?of ?memory|outofmemoryerror|\boom\b|exit code 137|container killed|memory limit"),
    ("connection", r"connection (?:refused|reset|timed out)|could not connect|name resolution|unreachable"),
    ("timeout", r"timed? ?out\b|timeout|deadline exceeded|execution time limit"),
    ("permission", r"permission denied|access ?denied|not authorized|insufficient privileges|forbidden"),
    ("missing_column", r"invalid identifier|column \S+ (?:does not exist|not found)|cannot resolve|no such column|unknown column"),
    ("syntax", r"syntax error|parse ?exception|sql compilation error|unexpected token"),
    ("data_quality", r"assertion failed|test failed|constraint violat|duplicate key|not[_ ]null"),
)  # fmt: skip

TIER_SEVERITY = {1: "high", 2: "medium", 3: "low"}

INT_SIZES = {"tinyint": 1, "smallint": 2, "int": 4, "integer": 4, "bigint": 8, "long": 8}
FLOAT_SIZES = {
    "float": 4,
    "real": 4,
    "float32": 4,
    "double": 8,
    "double precision": 8,
    "float64": 8,
}
STRING_TYPES = ("varchar", "char", "string", "text", "nvarchar")
TIME_SIZES = {
    "date": 1,
    "timestamp": 2,
    "datetime": 2,
    "timestamp_ntz": 2,
    "timestamp_tz": 2,
    "timestamptz": 2,
}
_SIZED = re.compile(r"([a-z_ ]+?)\s*\(\s*([0-9]+)\s*(?:,\s*([0-9]+)\s*)?\)")


def classify_log(status: str, log: str) -> str:
    if status == "timeout":
        return "timeout"
    for cause, pattern in CAUSES:
        if re.search(pattern, log, re.I):
            return cause
    return "unknown"


def log_excerpt(cause: str, log: str) -> str:
    lines = [x.strip() for x in log.split("\n")]
    lines = [x for x in lines if x]
    pattern = dict(CAUSES).get(cause)
    pick = ""
    if pattern:
        for line in lines:
            if re.search(pattern, line, re.I):
                pick = line
                break
    if not pick and lines:
        pick = lines[0]
    return pick if len(pick) <= 160 else pick[:157] + "..."


def type_info(raw: str) -> tuple[str, int, int]:
    """(family, size, scale) of a column type, for telling narrowing from widening."""
    t = " ".join(raw.strip().lower().split())
    m = _SIZED.fullmatch(t)
    base, size, scale = (
        (m.group(1).strip(), int(m.group(2)), int(m.group(3) or 0)) if m else (t, -1, 0)
    )
    if base in INT_SIZES:
        return ("int", INT_SIZES[base], 0)
    if base in FLOAT_SIZES:
        return ("float", FLOAT_SIZES[base], 0)
    if base in ("decimal", "numeric", "number"):
        return ("decimal", 38 if size < 0 else size, scale)
    if base in STRING_TYPES:
        return ("string", 1 << 30 if size < 0 else size, 0)
    if base in TIME_SIZES:
        return ("time", TIME_SIZES[base], 0)
    if base in ("bool", "boolean"):
        return ("bool", 1, 0)
    return (t, 0, 0)


def compare_types(old: str, new: str) -> Optional[str]:
    """None when equal, otherwise "widened", "narrowed" or "changed"."""
    a, b = type_info(old), type_info(new)
    if a == b:
        return None
    if a[0] != b[0]:
        return "changed"
    if b[1] < a[1] or b[2] < a[2]:
        return "narrowed"
    return "widened"


def _tokens(name: str) -> set[str]:
    return {t for t in name.lower().split("_") if t}


def schema_changes(baseline: dict[str, str], current: dict[str, str]) -> list[dict[str, Any]]:
    dropped = sorted(c for c in baseline if c not in current)
    added = sorted(c for c in current if c not in baseline)
    changes: list[dict[str, Any]] = []
    for col in dropped:
        match = None
        for cand in added:
            if type_info(current[cand]) == type_info(baseline[col]) and _tokens(cand) & _tokens(
                col
            ):
                match = cand
                break
        if match is None:
            changes.append({"change": "dropped", "column": col, "from": baseline[col], "to": None})
        else:
            added.remove(match)
            changes.append({"change": "renamed", "column": col, "from": col, "to": match})
    for col in sorted(c for c in baseline if c in current):
        how = compare_types(baseline[col], current[col])
        if how is not None:
            changes.append(
                {"change": how, "column": col, "from": baseline[col], "to": current[col]}
            )
    for col in added:
        changes.append({"change": "added", "column": col, "from": None, "to": current[col]})
    return changes


BREAKING = ("dropped", "renamed", "narrowed", "changed")


def describe_change(c: dict[str, Any]) -> str:
    if c["change"] == "dropped":
        return f"dropped {c['column']}"
    if c["change"] == "renamed":
        return f"renamed {c['from']} to {c['to']}"
    if c["change"] == "added":
        return f"added {c['column']} {c['to']}"
    return f"{c['change']} {c['column']} from {c['from']} to {c['to']}"


def detect(lineage: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
    """Return every anomaly, in lineage order, plus notes about harmless changes."""
    anomalies: list[dict[str, Any]] = []
    notes: list[str] = []

    def add(node: dict[str, Any], kind: str, severity: str, detail: str, evidence: dict) -> None:
        anomalies.append(
            {
                "id": "",
                "node": node["id"],
                "kind": kind,
                "severity": severity,
                "detail": detail,
                "evidence": evidence,
                "explained_by": [],
            }
        )

    for nid in lineage["order"]:
        node = lineage["nodes"][nid]
        sev = TIER_SEVERITY[node["tier"]]
        run = node["run"]
        m = node["metrics"]
        if run is not None:
            st = run["status"]
            if st in ("failed", "timeout"):
                cause = classify_log(st, run["log"])
                excerpt = log_excerpt(cause, run["log"])
                d, t = run["duration_min"], run["timeout_min"]
                tries = plural(run["attempts"], "attempt")
                if cause == "timeout" and d is not None and t is not None:
                    detail = f"{node['task']} timed out after {fmt_num(d)} min (limit {fmt_num(t)} min), {tries}"
                else:
                    detail = f"{node['task']} failed ({cause}) after {tries}"
                    if excerpt:
                        detail += f": {excerpt}"
                add(node, "task_failure", sev, detail, {
                    "status": st, "cause": cause, "attempts": run["attempts"],
                    "duration_min": d, "timeout_min": t, "log_excerpt": excerpt,
                })  # fmt: skip
            elif st == "upstream_failed":
                add(node, "upstream_failed", sev,
                    f"{node['task']} did not run: an upstream task failed", {"status": st})  # fmt: skip
            elif st == "success" and run["attempts"] > 1:
                notes.append(f"{nid}: succeeded after {run['attempts']} attempts")
        if m is None:
            continue
        if m["schema"] is not None and m["baseline_schema"] is not None:
            changes = schema_changes(m["baseline_schema"], m["schema"])
            breaking = [c for c in changes if c["change"] in BREAKING]
            if breaking:
                add(node, "schema_drift", "high", "; ".join(describe_change(c) for c in breaking),
                    {"changes": changes, "breaking": True})  # fmt: skip
            elif changes:
                text = "; ".join(describe_change(c) for c in changes)
                notes.append(f"{nid}: schema {text} (not breaking)")
        h, sla = m["freshness_hours"], node["sla_hours"]
        if h is not None and sla is not None and h > sla:
            add(node, "freshness_breach", sev, f"data is {fmt_num(h)} h old; the SLA is {fmt_num(sla)} h",
                {"freshness_hours": h, "sla_hours": sla})  # fmt: skip
        rows, base = m["rows"], m["baseline_rows"]
        if rows is not None and base is not None and base > 0:
            change = rows / base - 1
            kind = None
            if rows < base * (1 - options["row_drop"]):
                kind = "volume_drop"
            elif rows > base * (1 + options["row_spike"]):
                kind = "volume_spike"
            if kind:
                add(node, kind, sev,
                    f"{fmt_count(rows)} rows vs a baseline of {fmt_count(base)} ({fmt_pct(change, True)})",
                    {"rows": rows, "baseline_rows": base, "change": r4(change)})  # fmt: skip
        cols = []
        for col in sorted(m["null_rates"]):
            rate = m["null_rates"][col]
            was = m["baseline_null_rates"].get(col, 0)
            if r4(rate - was) >= options["null_delta"]:
                cols.append({"column": col, "rate": rate, "baseline": was, "delta": r4(rate - was)})
        if cols:
            detail = "; ".join(
                f"{c['column']} null rate {fmt_pct(c['rate'])} vs {fmt_pct(c['baseline'])} baseline"
                for c in cols
            )
            add(node, "null_spike", sev, detail, {"columns": cols})
    for n, a in enumerate(anomalies, 1):
        a["id"] = f"A{n:02d}"
    return {"anomalies": anomalies, "notes": notes}
