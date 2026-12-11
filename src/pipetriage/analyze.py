"""Diagnose each root cause. The default analyzer is a fixed set of rules; a chat model can
enrich the wording, but never the category, the actions or their risk."""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

from .util import fmt_num, plural

PRIORITY = (
    "schema_drift",
    "task_failure",
    "freshness_breach",
    "null_spike",
    "volume_drop",
    "volume_spike",
    "upstream_failed",
)


class Analyzer(Protocol):
    name: str

    def diagnose(self, context: dict[str, Any]) -> dict[str, Any]: ...


def primary_anomaly(context: dict[str, Any]) -> dict[str, Any]:
    open_ = [a for a in context["anomalies"] if not a["explained_by"]]
    return sorted(open_, key=lambda a: PRIORITY.index(a["kind"]))[0]


def _failure(node: dict[str, Any], a: dict[str, Any]) -> tuple[str, str, str, float]:
    task, owner, ev = node["task"], node["owner"], a["evidence"]
    cause = ev["cause"]
    tries = plural(ev["attempts"], "attempt")
    if cause == "oom":
        return ("resource_exhaustion", f"{task} ran out of memory ({tries}).",
                f"Rerun {task} with more executor memory or more, smaller partitions; check for a skewed join key.", 0.85)  # fmt: skip
    if cause == "timeout":
        spent = ""
        if ev["duration_min"] is not None and ev["timeout_min"] is not None:
            spent = f" ({fmt_num(ev['duration_min'])} min against a {fmt_num(ev['timeout_min'])} min limit)"
        return ("timeout", f"{task} hit its time limit{spent}.",
                f"Raise the timeout for {task} above the observed run time or find what slowed it down (data volume, locks, a queue), then rerun.", 0.8)  # fmt: skip
    if cause == "permission":
        return ("permissions", f"{task} was refused access.",
                f"Restore the grant {task} needs (ask {owner} or the platform team), then rerun.", 0.85)  # fmt: skip
    if cause == "missing_column":
        return ("sql_error", f"{task} references a column that does not exist.",
                f"Fix the column reference in {task} or in the table it reads, then rerun.", 0.75)  # fmt: skip
    if cause == "syntax":
        return ("sql_error", f"{task} failed to compile its SQL.",
                f"Revert or fix the last change to {task}, then rerun.", 0.8)  # fmt: skip
    if cause == "connection":
        return ("source_connectivity", f"{task} could not reach its source.",
                f"Check the connection and credentials for the source of {task} with {owner}, then rerun.", 0.75)  # fmt: skip
    if cause == "data_quality":
        return ("data_quality_test", f"{task} failed a data test.",
                f"Inspect the failing rows in {node['id']} before rerunning; do not skip the test.", 0.7)  # fmt: skip
    return ("unknown_failure", f"{task} failed and the log did not match a known pattern.",
            f"Read the full log of {task}; rerun once if the failure looks transient.", 0.4)  # fmt: skip


class RuleAnalyzer:
    """Deterministic diagnosis from the anomaly that nothing upstream explains."""

    name = "rules"

    def diagnose(self, context: dict[str, Any]) -> dict[str, Any]:
        node = context["node"]
        nid, task, owner = node["id"], node["task"], node["owner"]
        a = primary_anomaly(context)
        kind, detail = a["kind"], a["detail"]
        if kind == "schema_drift":
            broken = context["broken_children"]
            if broken:
                fix = f"Update the SQL in {', '.join(broken)} to the new schema, or ask {owner} to restore the old columns, then backfill."
            else:
                fix = f"Check every consumer of {nid} against the new schema, or ask {owner} to restore the old columns."
            cat, summary, conf = "schema_change", f"Breaking schema change in {nid}: {detail}.", 0.9
        elif kind == "task_failure":
            cat, summary, fix, conf = _failure(node, a)
        elif kind == "freshness_breach" and not node["parents"]:
            cat, conf = "source_stall", 0.8
            summary = f"{nid} stopped receiving data: {detail}."
            fix = f"Check the {task} connector and the upstream delivery with {owner}, restart ingestion and load the missed partitions."
        elif kind == "freshness_breach":
            cat, conf = "stale_data", 0.6
            summary = f"{nid} is stale with no failing upstream: {detail}."
            fix = f"Check the schedule of {task}; it may be paused or stuck."
        elif kind == "null_spike":
            cat, conf = "data_quality", 0.8
            summary = f"Null spike in {nid}: {detail}."
            fix = f"Quarantine the affected partitions, ask {owner} to fix the feed, and add a not-null test on the affected columns."
        elif kind in ("volume_drop", "volume_spike"):
            cat, conf = "volume_anomaly", 0.6
            summary = f"Row count anomaly in {nid}: {detail}."
            fix = f"Compare the load with the source with {owner} before anything downstream is rebuilt."
        else:
            cat, conf = "incomplete_lineage", 0.5
            summary = f"{task} was skipped for an upstream failure, but no failing parent is in the bundle."
            fix = "Add the missing upstream tasks to the lineage export and triage again."
        return {
            "category": cat,
            "summary": summary,
            "suggestion": fix,
            "confidence": conf,
            "primary": a["id"],
            "analyzer": self.name,
        }


SYSTEM_PROMPT = (
    "You help on-call data engineers triage a failed data pipeline run. You get one root-cause "
    "table or task, its anomalies, and the downstream tables it affects, plus a rule-based "
    'diagnosis. Reply with only a JSON object: {"summary": one or two sentences on what went '
    'wrong, "suggestion": the concrete next step, "confidence": number from 0 to 1}. Do not '
    "invent facts that are not in the input."
)

_JSON = re.compile(r"\{.*\}", re.S)


class ChatModelAnalyzer:
    """Ask a LangChain chat model to rewrite the rule-based diagnosis for one root cause.

    The category, the actions and their risk always come from the rules. A reply that is not
    valid JSON, or an error from the model, keeps the rule-based wording.
    """

    def __init__(self, model: Any, name: str | None = None) -> None:
        self.model = model
        self.name = name or f"model:{type(model).__name__}"
        self.rules = RuleAnalyzer()

    def messages(self, context: dict[str, Any], rule: dict[str, Any]) -> list[tuple[str, str]]:
        payload = {
            "node": context["node"],
            "anomalies": context["anomalies"],
            "downstream": context["descendants"],
            "rule_diagnosis": rule,
        }
        return [("system", SYSTEM_PROMPT), ("human", json.dumps(payload, indent=2, sort_keys=True))]

    def diagnose(self, context: dict[str, Any]) -> dict[str, Any]:
        rule = self.rules.diagnose(context)
        fallback = {**rule, "analyzer": f"{self.name} (kept rules)"}
        try:
            reply = self.model.invoke(self.messages(context, rule))
        except Exception:  # the model or its network failed: keep the rules
            return fallback
        content = getattr(reply, "content", reply)
        if isinstance(content, list):
            content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
        m = _JSON.search(str(content))
        try:
            data = json.loads(m.group(0)) if m else None
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return fallback
        summary = str(data.get("summary") or "").strip()[:500]
        suggestion = str(data.get("suggestion") or "").strip()[:500]
        if not summary or not suggestion:
            return fallback
        try:
            conf = min(1.0, max(0.0, float(data.get("confidence", rule["confidence"]))))
        except (TypeError, ValueError):
            conf = rule["confidence"]
        return {
            **rule,
            "summary": summary,
            "suggestion": suggestion,
            "confidence": conf,
            "analyzer": self.name,
            "rule_summary": rule["summary"],
        }


def load_chat_model(spec: str) -> Any:
    """Build a chat model from "provider:model", for example "openai:gpt-4o-mini"."""
    provider, _, model = spec.partition(":")
    if not model:
        raise ValueError("--model takes provider:model, for example openai:gpt-4o-mini")
    if provider == "openai":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError:
            raise ValueError('the openai model needs: pip install "pipetriage[openai]"') from None
        return ChatOpenAI(model=model, temperature=0)
    try:
        from langchain.chat_models import init_chat_model
    except ImportError:
        raise ValueError(
            f"unknown provider {provider}; install langchain to use init_chat_model providers"
        ) from None
    return init_chat_model(model, model_provider=provider, temperature=0)
