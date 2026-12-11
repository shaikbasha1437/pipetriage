"""Command line: pipetriage triage | demo | resume | inspect | sample | graph."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Optional, TextIO

from . import __version__
from .analyze import ChatModelAnalyzer, load_chat_model
from .bundle import load_bundle, normalize_bundle
from .detect import detect
from .errors import InputError
from .graph import mermaid, options_with_defaults, pause, resume, triage
from .lineage import trace
from .plan import normalize_decisions
from .report import RENDERERS
from .sample import DECISIONS, bundle, write_sample

EXIT_OK, EXIT_FAIL, EXIT_INPUT, EXIT_PAUSED = 0, 1, 2, 3


def _read_json(path: str, what: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise InputError(f"cannot read {what} {path}: {exc.strerror or exc}") from None
    except ValueError as exc:
        raise InputError(f"{what} {path} is not valid JSON: {exc}") from None


def _describe(item: dict[str, Any]) -> str:
    lines = [f"{item['action']} {item['kind']} {', '.join(item['target'])} [{item['risk']} risk]"]
    lines.append(f"    {item['summary']}")
    if item["reasons"]:
        lines.append(f"    why: {'; '.join(item['reasons'])}")
    if item["scope"]:
        lines.append(f"    scope: {', '.join(item['scope'])}")
    return "\n".join(lines)


def interactive_reviewer(stdin: TextIO, stderr: TextIO) -> Callable[[dict[str, Any]], Any]:
    def review(payload: dict[str, Any]) -> dict[str, str]:
        out: dict[str, str] = {}
        items = payload["pending"]
        stderr.write(f"\n{len(items)} action(s) need approval ({payload['question']}).\n")
        for item in items:
            stderr.write("\n" + _describe(item) + "\n")
            while True:
                stderr.write("  [a]pprove, [r]eject or [s]kip? ")
                stderr.flush()
                line = stdin.readline()
                if not line:
                    stderr.write("\n")
                    return out
                answer = line.strip().lower()[:1]
                if answer in ("a", "r", "s"):
                    break
            if answer != "s":
                out[item["action"]] = "approve" if answer == "a" else "reject"
        return out

    return review


def _options(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "row_drop": args.row_drop,
        "row_spike": args.row_spike,
        "null_delta": args.null_delta,
        "wide_blast": args.wide_blast,
        "approve_risk": args.approve_risk,
        "fail_on": args.fail_on,
    }


def _flags_answer(args: argparse.Namespace, pending: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    if args.approve_all:
        out.update({p: "approve" for p in pending})
    if args.reject_all:
        out.update({p: "reject" for p in pending})
    for flag, word in ((args.approve, "approve"), (args.reject, "reject")):
        for key in (flag or "").split(","):
            if key.strip():
                out[key.strip()] = word
    return out


def _emit(report: dict[str, Any], args: argparse.Namespace, stdout: TextIO) -> int:
    stdout.write(RENDERERS[args.format](report))
    for fmt in ("json", "markdown"):
        path = getattr(args, f"{fmt}_out", None)
        if path:
            Path(path).write_text(RENDERERS[fmt](report), encoding="utf-8")
    if getattr(args, "save_decisions", None):
        saved: dict[str, Any] = {}
        for entry in report["review"]:
            a = next(x for x in report["actions"] if x["id"] == entry["action"])
            if entry["decision"] == "modify":
                p = a["partitions"] or {}
                saved[entry["action"]] = {
                    "decision": "modify", "start": p.get("start"), "end": p.get("end"),
                    "note": entry["note"],
                }  # fmt: skip
            else:
                saved[entry["action"]] = entry["decision"]
        Path(args.save_decisions).write_text(
            json.dumps({"decisions": saved}, indent=2) + "\n", encoding="utf-8"
        )
    return EXIT_FAIL if report["summary"]["fail"] else EXIT_OK


def cmd_triage(args: argparse.Namespace, stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    data = load_bundle(args.bundle) if args.bundle != "-" else json.loads(stdin.read())
    decisions = _read_json(args.decisions, "decisions file") if args.decisions else None
    opts = _options(args)
    if args.review == "pause":
        if args.model:
            raise InputError("--review pause works with the built-in rules only")
        payload, out = pause(data, decisions=decisions, options=opts, thread_id=args.thread_id)
        if payload is None:
            return _emit(out, args, stdout)
        saved = {
            "tool": "pipetriage",
            "version": __version__,
            "thread_id": args.thread_id,
            "options": {k: v for k, v in options_with_defaults(opts).items() if k != "review"},
            "decisions": out["decisions"],
            "bundle": out["bundle"],
            "pending": payload["pending"],
        }
        Path(args.state).write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
        stdout.write(
            f"Paused at human_review: {len(payload['pending'])} action(s) need approval.\n"
        )
        for item in payload["pending"]:
            stdout.write(_describe(item) + "\n")
        stdout.write(
            f"\nSaved {args.state}. Resume with: pipetriage resume {args.state} "
            "--decisions answers.json (or --approve-all, --reject-all, --approve R01,R02)\n"
        )
        return EXIT_PAUSED
    analyzer = None
    if args.model:
        try:
            analyzer = ChatModelAnalyzer(load_chat_model(args.model), name=f"model:{args.model}")
        except ValueError as exc:
            raise InputError(str(exc)) from None
    reviewer = interactive_reviewer(stdin, stderr) if args.review == "interactive" else None
    report = triage(
        data,
        decisions=decisions,
        reviewer=reviewer,
        analyzer=analyzer,
        thread_id=args.thread_id,
        options=opts,
    )
    return _emit(report, args, stdout)


def cmd_resume(args: argparse.Namespace, stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    saved = _read_json(args.state, "saved review")
    if not isinstance(saved, dict) or saved.get("tool") != "pipetriage" or "bundle" not in saved:
        raise InputError(f"{args.state} is not a saved pipetriage review")
    pending = [p["action"] for p in saved.get("pending") or []]
    answer: dict[str, Any] = {}
    if args.decisions:
        answer.update(normalize_decisions(_read_json(args.decisions, "decisions file")))
    answer.update(_flags_answer(args, pending))
    if args.fail_on:
        saved = {**saved, "options": {**saved.get("options", {}), "fail_on": args.fail_on}}
    return _emit(resume(saved, answer), args, stdout)


def cmd_demo(args: argparse.Namespace, stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    if args.no_decisions or args.approve_all or args.reject_all:
        decisions = None
    else:
        decisions = DECISIONS
    reviewer = None
    if args.approve_all or args.reject_all:
        word = "approve" if args.approve_all else "reject"

        def reviewer(payload: dict[str, Any]) -> dict[str, str]:
            return {p["action"]: word for p in payload["pending"]}

    report = triage(bundle(), decisions=decisions, reviewer=reviewer, options=_options(args))
    return _emit(report, args, stdout)


def cmd_inspect(args: argparse.Namespace, stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    data = bundle() if args.bundle is None else load_bundle(args.bundle)
    lineage = normalize_bundle(data)
    opts = options_with_defaults(_options(args))
    found = detect(lineage, opts)
    traced = trace(lineage, found["anomalies"])
    if args.format == "json":
        stdout.write(
            json.dumps(
                {"incident": lineage["incident"], "nodes": traced["nodes"],
                 "anomalies": traced["anomalies"], "notes": found["notes"],
                 "warnings": lineage["warnings"]},
                indent=2,
            ) + "\n"
        )  # fmt: skip
        return EXIT_OK
    inc = lineage["incident"]
    levels: dict[int, list[str]] = {}
    for n in traced["nodes"]:
        levels.setdefault(n["level"], []).append(n["id"])
    out = [
        f"Incident {inc['id']}: {inc['title']} (run date {inc['run_date']})",
        f"{len(lineage['order'])} nodes, {lineage['edges']} edges, {len(levels)} levels",
    ]
    for lvl in sorted(levels):
        out.append(f"  level {lvl}: {', '.join(levels[lvl])}")
    kinds = {}
    for a in traced["anomalies"]:
        kinds.setdefault(a["node"], []).append(a["kind"])
    bad = [n for n in traced["nodes"] if n["role"] != "healthy"]
    if bad:
        out += ["", "Unhealthy"]
        width = max(len(n["id"]) for n in bad)
        for n in bad:
            line = f"  {n['id'].ljust(width)}  {n['role'].ljust(10)}  {', '.join(kinds[n['id']])}"
            if n["caused_by"]:
                line += f"  <- {', '.join(n['caused_by'])}"
            out.append(line)
    else:
        out += ["", "No anomalies."]
    stdout.write("\n".join(out) + "\n")
    return EXIT_OK


def cmd_sample(args: argparse.Namespace, stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    for p in write_sample(args.output):
        stderr.write(f"wrote {p}\n")
    return EXIT_OK


def cmd_graph(args: argparse.Namespace, stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    stdout.write(mermaid())
    return EXIT_OK


def _tuning(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--row-drop", type=float, help="flag row counts this fraction below baseline (default 0.5)"
    )
    p.add_argument(
        "--row-spike", type=float, help="flag row counts this fraction above baseline (default 1.0)"
    )
    p.add_argument(
        "--null-delta", type=float, help="flag a null rate this much above baseline (default 0.05)"
    )
    p.add_argument(
        "--wide-blast",
        type=int,
        help="downstream tables that make a backfill high risk (default 5)",
    )
    p.add_argument("--approve-risk", choices=["low", "medium", "high", "none"],
                   help="actions at or above this risk wait for approval (default high)")  # fmt: skip


def _outputs(p: argparse.ArgumentParser) -> None:
    p.add_argument("-f", "--format", choices=sorted(RENDERERS), default="text")
    p.add_argument("--json", dest="json_out", metavar="PATH", help="also write the JSON report")
    p.add_argument("--markdown", dest="markdown_out", metavar="PATH", help="also write Markdown")
    p.add_argument("--fail-on", choices=["any", "high", "never"],
                   help="exit 1 on any root cause (default), only on high-risk actions, or never")  # fmt: skip


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="pipetriage",
        description="Triage a failed data pipeline run: root causes, blast radius and a reviewed backfill plan.",
    )
    ap.add_argument("--version", action="version", version=f"pipetriage {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    t = sub.add_parser("triage", help="triage an incident bundle (JSON)")
    t.add_argument("bundle", help="incident bundle JSON, or - for stdin")
    t.add_argument("--decisions", metavar="PATH", help="approve/reject/modify actions up front")
    t.add_argument("--review", choices=["none", "interactive", "pause"], default="none",
                   help="ask on the terminal, or save the paused run for 'pipetriage resume'")  # fmt: skip
    t.add_argument(
        "--state", default="pipetriage-review.json", help="where --review pause saves the run"
    )
    t.add_argument("--save-decisions", metavar="PATH", help="write this run's decisions")
    t.add_argument("--model", metavar="PROVIDER:MODEL", help="let a chat model word the diagnoses")
    t.add_argument("--thread-id", default="pipetriage", help=argparse.SUPPRESS)
    _tuning(t)
    _outputs(t)
    t.set_defaults(func=cmd_triage)

    r = sub.add_parser("resume", help="answer a run saved with --review pause")
    r.add_argument("state", help="the file written by --review pause")
    r.add_argument("--decisions", metavar="PATH")
    r.add_argument("--approve-all", action="store_true")
    r.add_argument("--reject-all", action="store_true")
    r.add_argument("--approve", metavar="IDS", help="comma-separated action ids")
    r.add_argument("--reject", metavar="IDS", help="comma-separated action ids")
    r.add_argument("--save-decisions", metavar="PATH")
    _outputs(r)
    r.set_defaults(func=cmd_resume)

    d = sub.add_parser("demo", help="triage the bundled sample incident")
    g = d.add_mutually_exclusive_group()
    g.add_argument("--no-decisions", action="store_true", help="leave high-risk actions pending")
    g.add_argument("--approve-all", action="store_true")
    g.add_argument("--reject-all", action="store_true")
    _tuning(d)
    _outputs(d)
    d.set_defaults(func=cmd_demo)

    i = sub.add_parser("inspect", help="show the lineage levels and unhealthy nodes")
    i.add_argument("bundle", nargs="?", help="incident bundle (default: the bundled sample)")
    i.add_argument("-f", "--format", choices=["text", "json"], default="text")
    _tuning(i)
    i.set_defaults(func=cmd_inspect, fail_on=None)

    s = sub.add_parser("sample", help="write the sample incident, decisions and expected results")
    s.add_argument("-o", "--output", default="pipetriage-sample")
    s.set_defaults(func=cmd_sample)

    gr = sub.add_parser("graph", help="print the LangGraph workflow as Mermaid")
    gr.set_defaults(func=cmd_graph)
    return ap


def main(
    argv: Optional[list[str]] = None,
    stdin: Optional[TextIO] = None,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr
    try:
        args = parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        return args.func(args, stdin, stdout, stderr)
    except InputError as exc:
        stderr.write(f"pipetriage: error: {exc}\n")
        return EXIT_INPUT
    except ValueError as exc:  # JSON on stdin
        stderr.write(f"pipetriage: error: {exc}\n")
        return EXIT_INPUT
