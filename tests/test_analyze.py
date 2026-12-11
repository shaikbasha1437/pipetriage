"""The optional chat-model analyzer, tested with fake models only (no network, no keys)."""

from __future__ import annotations

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from pipetriage import ChatModelAnalyzer, triage
from pipetriage.analyze import load_chat_model


class Boom:
    def invoke(self, messages):
        raise RuntimeError("network down")


class Parts:
    def invoke(self, messages):
        return type("R", (), {"content": [{"text": '{"summary": "S", '}, '"suggestion": "T"}']})()


def test_model_wording_is_used_but_categories_and_actions_stay(sample):
    reply = '{"summary": "Model summary.", "suggestion": "Model step.", "confidence": 1.7}'
    model = FakeListChatModel(responses=[reply] * 5)
    report = triage(sample, analyzer=ChatModelAnalyzer(model, name="fake"))
    rules = triage(sample)
    r0 = report["root_causes"][0]
    assert (
        r0["summary"] == "Model summary." and r0["confidence"] == 1.0 and r0["analyzer"] == "fake"
    )
    assert [r["category"] for r in report["root_causes"]] == [
        r["category"] for r in rules["root_causes"]
    ]
    assert [(a["kind"], a["risk"]) for a in report["actions"]] == [
        (a["kind"], a["risk"]) for a in rules["actions"]
    ]
    assert report["options"]["analyzer"] == "fake"


@pytest.mark.parametrize(
    "model",
    [
        FakeListChatModel(responses=["not json"] * 5),
        FakeListChatModel(responses=["{bad json}"] * 5),
        FakeListChatModel(responses=['{"summary": ""}'] * 5),
        FakeListChatModel(responses=['["a list"]'] * 5),
        Boom(),
    ],
)
def test_bad_replies_keep_the_rules(sample, model):
    report = triage(sample, analyzer=ChatModelAnalyzer(model))
    rules = triage(sample)
    assert [r["summary"] for r in report["root_causes"]] == [
        r["summary"] for r in rules["root_causes"]
    ]
    assert report["root_causes"][0]["analyzer"].endswith("(kept rules)")


def test_list_content_and_bad_confidence(sample):
    an = ChatModelAnalyzer(Parts())
    report = triage(sample, analyzer=an)
    assert report["root_causes"][0]["summary"] == "S"
    assert report["root_causes"][0]["confidence"] == 0.9
    model = FakeListChatModel(
        responses=['{"summary": "a", "suggestion": "b", "confidence": "high"}'] * 5
    )
    assert triage(sample, analyzer=ChatModelAnalyzer(model))["root_causes"][1]["confidence"] == 0.8


def test_load_chat_model_errors(monkeypatch):
    with pytest.raises(ValueError, match="provider:model"):
        load_chat_model("gpt")
    import builtins

    real = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name in ("langchain_openai", "langchain.chat_models"):
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ValueError, match="pipetriage\\[openai\\]"):
        load_chat_model("openai:gpt-4o-mini")
    with pytest.raises(ValueError, match="unknown provider"):
        load_chat_model("other:model")


def test_load_openai_model_without_calling_it(monkeypatch):
    pytest.importorskip("langchain_openai")
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder-for-construction-only")
    model = load_chat_model("openai:gpt-4o-mini")
    assert type(model).__name__ == "ChatOpenAI"
