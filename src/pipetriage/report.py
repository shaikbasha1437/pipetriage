"""Render a triage report as text, Markdown or JSON."""

from __future__ import annotations

import json
from typing import Any

from .detect import KINDS
from .util import date_range, fmt2, plural


def _kinds(by_kind: dict[str, int]) -> str:
    parts = [f"{by_kind[k]} {k}" for k in KINDS if by_kind.get(k)]
    return f" ({', '.join(parts)})" if parts else ""


def _status(a: dict[str, Any]) -> str:
    text = a["status"].replace("_", "-")
    if a["decided_by"] in ("decisions file", "reviewer"):
        text += f" by {a['decided_by']}"
    return text


def status_line(report: dict[str, Any]) -> str:
    s = report["summary"]
    head = "FAIL" if s["fail"] else "PASS"
    if s["status"] == "healthy":
        return f"{head}: no anomalies found"
    return (
        f"{head}: {plural(s['root_causes'], 'root cause')}, "
        f"{plural(s['victims'], 'downstream victim')}, {plural(s['actions'], 'action')} "
        f"({s['pending']} waiting for approval)"
    )


def waves(plan: dict[str, Any]) -> list[tuple[int, list[dict[str, Any]]]]:
    out: list[tuple[int, list[dict[str, Any]]]] = []
    for r in plan["rerun"]:
        if not out or out[-1][0] != r["wave"]:
            out.append((r["wave"], []))
        out[-1][1].append(r)
    return out


def render_text(report: dict[str, Any]) -> str:
    s = report["summary"]
    inc = report["incident"]
    lines = [
        f"pipetriage {report['version']}",
        f"Incident {inc['id']}: {inc['title']} (run date {inc['run_date']})",
        f"Lineage: {s['nodes']} nodes, {s['edges']} edges; {plural(s['root_causes'], 'root cause')}, "
        f"{plural(s['victims'], 'victim')}, {s['healthy']} healthy",
        f"Anomalies: {s['anomalies']}{_kinds(s['by_kind'])}",
    ]
    if report["root_causes"]:
        lines += ["", "Root causes"]
        for r in report["root_causes"]:
            lines.append(
                f"  {r['node']} [{r['category']}] tier {r['tier']}, owner {r['owner']}, "
                f"confidence {fmt2(r['confidence'])}"
            )
            lines.append(f"    {r['summary']}")
            lines.append(f"    fix: {r['suggestion']}")
            lines.append(
                f"    blast radius: {plural(r['blast_radius'], 'downstream table')}; "
                f"{len(r['impacted'])} failing or degraded now"
            )
    if report["actions"]:
        lines += ["", "Actions"]
        for a in report["actions"]:
            lines.append(
                f"  {a['id']} {a['kind']} {', '.join(a['target'])} [{a['risk']} risk] {_status(a)}"
            )
            lines.append(f"      {a['summary']}")
            if a["partitions"] and a["status"] == "modified":
                p = a["partitions"]
                lines.append(f"      partitions: {date_range(p['start'], p['end'])}")
            if a["reasons"]:
                lines.append(f"      why: {'; '.join(a['reasons'])}")
            if a["note"]:
                lines.append(f"      note: {a['note']}")
    plan = report["plan"]
    if plan["rerun"]:
        lines += [
            "",
            f"Rerun plan: {plural(len(plan['rerun']), 'table')} in {plural(plan['waves'], 'wave')}",
        ]
        for w, rows in waves(plan):
            items = ", ".join(f"{r['node']} ({date_range(r['start'], r['end'])})" for r in rows)
            lines.append(f"  wave {w}: {items}")
    if plan["held"]:
        lines += ["", "Held"]
        for h in plan["held"]:
            lines.append(f"  {h['action']} ({h['root']}): {h['reason']}")
    for title, items in (("Notes", report["notes"]), ("Warnings", report["warnings"])):
        if items:
            lines += ["", title] + [f"  - {x}" for x in items]
    lines += ["", status_line(report)]
    return "\n".join(lines) + "\n"


def _md(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    inc = report["incident"]
    out = [
        f"## pipetriage: {_md(inc['id'])}",
        "",
        f"**{_md(inc['title'])}**, run date {inc['run_date']}, status **{s['status']}**",
        "",
        f"{s['nodes']} nodes, {s['edges']} edges, {s['anomalies']} anomalies: "
        f"{plural(s['root_causes'], 'root cause')}, {plural(s['victims'], 'victim')}, "
        f"{s['healthy']} healthy.",
    ]
    if report["root_causes"]:
        out += [
            "",
            "### Root causes",
            "",
            "| Root cause | Category | Tier | Owner | Blast radius | Diagnosis |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for r in report["root_causes"]:
            out.append(
                f"| `{_md(r['node'])}` | {r['category']} | {r['tier']} | {_md(r['owner'])} | "
                f"{r['blast_radius']} | {_md(r['summary'])} |"
            )
    if report["actions"]:
        out += [
            "",
            "### Actions",
            "",
            "| Id | Action | Target | Risk | Status | Summary |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for a in report["actions"]:
            out.append(
                f"| {a['id']} | {a['kind']} | {_md(', '.join(a['target']))} | {a['risk']} | "
                f"{_status(a)} | {_md(a['summary'])} |"
            )
    plan = report["plan"]
    if plan["rerun"]:
        out += [
            "",
            "### Rerun plan",
            "",
            "| Wave | Table | Tier | Partitions | Root causes |",
            "| --- | --- | --- | --- | --- |",
        ]
        for r in plan["rerun"]:
            out.append(
                f"| {r['wave']} | `{_md(r['node'])}` | {r['tier']} | "
                f"{date_range(r['start'], r['end'])} | {_md(', '.join(r['roots']))} |"
            )
    if plan["held"]:
        out += ["", "### Held", ""]
        out += [f"- {h['action']} ({_md(h['root'])}): {h['reason']}" for h in plan["held"]]
    for title, items in (("Notes", report["notes"]), ("Warnings", report["warnings"])):
        if items:
            out += ["", f"### {title}", ""] + [f"- {_md(x)}" for x in items]
    out += ["", f"**{status_line(report)}**"]
    return "\n".join(out) + "\n"


def render_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


RENDERERS = {"text": render_text, "markdown": render_markdown, "json": render_json}
