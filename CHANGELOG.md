# Changelog

## 0.1.0 (2026-12-14)

First version.

- LangGraph StateGraph: load_bundle, detect_anomalies, trace_lineage, diagnose, plan_remediation, human_review, finalize_plan, report, with conditional routing for healthy runs and for runs with nothing to approve.
- Detectors for task failures (log classification: out of memory, connection, timeout, permission, missing column, syntax, data test), skipped tasks, breaking schema drift (dropped, renamed, narrowed, retyped columns), freshness against SLA, row-count drops and spikes, and null-rate spikes.
- Root cause versus victim attribution over the lineage DAG, blast radius, and tier-1 tables in scope.
- Fix and backfill actions with risk levels; high-risk actions pause at interrupt() for approve, reject or modify (a new partition range), resumed with Command(resume=...).
- Topological rerun plan in waves, with merged partition ranges and held actions.
- CLI: triage, resume (for --review pause), demo, inspect, sample, graph; text, Markdown and JSON reports; exit codes 0, 1, 2, 3.
- Optional chat-model wording of diagnoses through the [openai] extra or LangChain's init_chat_model.
- A made-up sample incident with five planted root causes, twelve victims and healthy decoys.
- In-browser demo on GitHub Pages: a JavaScript port checked against the Python graph by parity tests.
