from __future__ import annotations

import io
import json

import pytest

from conftest import tiny
from pipetriage.cli import main


def run(*argv, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    code = main(list(argv), stdin=io.StringIO(stdin), stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


@pytest.fixture()
def sample_dir(tmp_path):
    code, _, err = run("sample", "-o", str(tmp_path / "s"))
    assert code == 0 and "incident.json" in err
    return tmp_path / "s"


def test_demo_text_and_exit_code():
    code, out, _ = run("demo")
    assert code == 1
    assert out.splitlines()[-1] == (
        "FAIL: 5 root causes, 12 downstream victims, 10 actions (0 waiting for approval)"
    )
    assert "Rerun plan: 17 tables in 5 waves" in out


def test_demo_variants():
    code, out, _ = run("demo", "--no-decisions", "--fail-on", "never")
    assert code == 0 and "(4 waiting for approval)" in out
    code, out, _ = run("demo", "--reject-all", "-f", "json")
    report = json.loads(out)
    assert report["summary"]["rejected"] == 4 and code == 1
    code, out, _ = run("demo", "--approve-all", "-f", "markdown")
    assert out.startswith("## pipetriage: INC-2026-12-07-ETL") and "### Rerun plan" in out


def test_triage_with_decisions_and_outputs(sample_dir, tmp_path):
    js, md, saved = tmp_path / "r.json", tmp_path / "r.md", tmp_path / "d.json"
    code, out, _ = run(
        "triage", str(sample_dir / "incident.json"), "--decisions", str(sample_dir / "decisions.json"),
        "--json", str(js), "--markdown", str(md), "--save-decisions", str(saved),
    )  # fmt: skip
    assert code == 1 and "R04 backfill raw.payments [high risk] modified by decisions file" in out
    assert json.loads(js.read_text())["summary"]["rerun_tables"] == 17
    assert "| R01 |" in md.read_text()
    d = json.loads(saved.read_text())["decisions"]
    assert d["R01"] == "approve" and d["R04"]["start"] == "2026-12-04"


def test_triage_from_stdin_and_healthy_exit_zero():
    code, out, _ = run("triage", "-", stdin=json.dumps(tiny()))
    assert code == 0 and "PASS: no anomalies found" in out


def test_interactive_review(sample_dir):
    code, out, err = run("triage", str(sample_dir / "incident.json"), "--review", "interactive",
                         stdin="x\na\nr\ns\n")  # fmt: skip
    assert "4 action(s) need approval" in err and "[a]pprove" in err
    assert "R01 schema_fix stg.customers [high risk] approved by reviewer" in out
    assert "R02 backfill raw.customers [high risk] rejected by reviewer" in out
    assert "(2 waiting for approval)" in out
    code, out, err = run(
        "triage", str(sample_dir / "incident.json"), "--review", "interactive", stdin=""
    )
    assert "(4 waiting for approval)" in out


def test_pause_then_resume(sample_dir, tmp_path):
    state = tmp_path / "review.json"
    code, out, _ = run(
        "triage", str(sample_dir / "incident.json"), "--review", "pause", "--state", str(state)
    )
    assert code == 3 and "Paused at human_review: 4 action(s)" in out and "scope:" in out
    saved = json.loads(state.read_text())
    assert [p["action"] for p in saved["pending"]] == ["R01", "R02", "R04", "R10"]
    code, out, _ = run(
        "resume", str(state), "--approve", "R01,R02", "--reject", "R10", "-f", "json"
    )
    rep = json.loads(out)
    assert rep["summary"]["pending"] == 1 and rep["summary"]["rejected"] == 1
    code, out, _ = run(
        "resume",
        str(state),
        "--decisions",
        str(sample_dir / "decisions.json"),
        "--fail-on",
        "never",
    )
    assert code == 0 and "(0 waiting for approval)" in out
    code, out, _ = run("resume", str(state), "--approve-all")
    assert "(0 waiting for approval)" in out
    code, out, _ = run("resume", str(state), "--reject-all")
    assert "rejected by reviewer" in out


def test_pause_without_anything_to_approve(sample_dir):
    code, out, _ = run(
        "triage", str(sample_dir / "incident.json"), "--review", "pause", "--approve-risk", "none"
    )
    assert code == 1 and "Rerun plan" in out


def test_inspect(sample_dir):
    code, out, _ = run("inspect")
    assert code == 0 and "24 nodes, 25 edges, 6 levels" in out
    assert (
        "mart.web_funnel" in out
        and "<- raw.customers, raw.web_events, int.order_items_enriched" in out
    )
    code, out, _ = run("inspect", str(sample_dir / "incident.json"), "-f", "json")
    assert len(json.loads(out)["nodes"]) == 24


def test_inspect_healthy(tmp_path):
    p = tmp_path / "ok.json"
    p.write_text(json.dumps(tiny()), encoding="utf-8")
    code, out, _ = run("inspect", str(p))
    assert "No anomalies." in out


def test_graph_and_version(capsys):
    code, out, _ = run("graph")
    assert code == 0 and "human_review" in out
    assert run("--version")[0] == 0
    assert "pipetriage 0.1.0" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv,msg",
    [
        (["triage", "nope.json"], "cannot read"),
        (["triage", "-"], "Expecting value"),
        (["resume", "nope.json"], "cannot read saved review"),
        (["triage", "-", "--wide-blast", "0"], "wide_blast"),
        (["triage", "-", "--model", "gpt"], "provider:model"),
        (["triage", "-", "--review", "pause", "--model", "openai:x"], "built-in rules only"),
    ],
)
def test_input_errors_exit_2(argv, msg):
    stdin = json.dumps(tiny()) if argv[-1] != "-" or "--" in " ".join(argv[2:]) else ""
    if argv == ["triage", "-"]:
        stdin = ""
    code, _, err = run(*argv, stdin=stdin)
    assert code == 2 and msg in err


def test_bad_files(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    code, _, err = run("triage", "-", "--decisions", str(bad), stdin=json.dumps(tiny()))
    assert code == 2 and "decisions file" in err and "not valid JSON" in err
    other = tmp_path / "other.json"
    other.write_text("{}", encoding="utf-8")
    code, _, err = run("resume", str(other))
    assert code == 2 and "not a saved pipetriage review" in err


def test_usage_error_returns_2():
    assert run("frobnicate")[0] == 2


def test_model_flag_builds_an_analyzer(monkeypatch, sample_dir):
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    import pipetriage.cli as cli

    monkeypatch.setattr(cli, "load_chat_model", lambda spec: FakeListChatModel(responses=["x"] * 9))
    code, out, _ = run(
        "triage", str(sample_dir / "incident.json"), "--model", "fake:m", "-f", "json"
    )
    assert json.loads(out)["options"]["analyzer"] == "model:fake:m"
