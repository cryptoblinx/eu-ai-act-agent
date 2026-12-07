"""The model client: settings from the environment, the request it sends, refusals. The SDK is replaced by a fake."""
from __future__ import annotations

import sys
import types

import pytest

from eu_ai_act_agent import model as md


class Block:
    def __init__(self, type_, text=""):
        self.type, self.text = type_, text


class Message:
    def __init__(self, stop_reason="end_turn", content=None, category=None):
        self.stop_reason = stop_reason
        self.content = content or [Block("thinking"), Block("text", " The answer. ")]
        self.stop_details = types.SimpleNamespace(category=category) if category else None


class Stream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def get_final_message(self):
        return self.message


@pytest.fixture
def sdk(monkeypatch):
    """A fake `anthropic` module that records the requests of both endpoints."""
    calls = {"beta": [], "plain": [], "message": Message()}

    class Endpoint:
        def __init__(self, name):
            self.name = name

        def stream(self, **request):
            calls[self.name].append(request)
            return Stream(calls["message"])

    class Client:
        def __init__(self, max_retries=2):
            self.messages = Endpoint("plain")
            self.beta = types.SimpleNamespace(messages=Endpoint("beta"))

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=Client))
    return calls


def test_read_json_takes_the_first_object_with_or_without_a_fence():
    assert md.read_json('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(md.InvalidOutput, match="no JSON"):
        md.read_json("no braces here")
    with pytest.raises(md.InvalidOutput, match="broken JSON"):
        md.read_json("{not json}")
    assert md.read_json('Here {x} is the answer: {"a": {"b": 2}} and a trailing } brace') == {"a": {"b": 2}}


def test_an_answer_cut_mid_json_is_reported_as_cut_and_never_as_one_of_its_inner_objects():
    cut = '{"answer": "The provider.", "sources": [{"path": "law/x", "section": "Article 50"}, {"path": "law/y", "sec'

    with pytest.raises(md.InvalidOutput, match="was cut"):
        md.read_json(cut)
    with pytest.raises(md.InvalidOutput, match="was cut"):
        md.read_json('```json {"answer": "half an ans')


def test_defaults_come_from_the_environment(monkeypatch):
    for name in ("EU_AI_ACT_AGENT_MODEL", "EU_AI_ACT_AGENT_GRADER_MODEL", "EU_AI_ACT_AGENT_EFFORT", "EU_AI_ACT_AGENT_FALLBACKS"):
        monkeypatch.delenv(name, raising=False)

    assert md.Claude.from_env() == md.Claude("claude-opus-5-5", "high", True)

    monkeypatch.setenv("EU_AI_ACT_AGENT_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("EU_AI_ACT_AGENT_EFFORT", "")
    monkeypatch.setenv("EU_AI_ACT_AGENT_FALLBACKS", "off")
    assert md.Claude.from_env() == md.Claude("claude-sonnet-5-5", None, False)
    assert md.Claude.from_env("EU_AI_ACT_AGENT_GRADER_MODEL").model == "claude-sonnet-5-5"   # the grader falls back to the main model

    monkeypatch.setenv("EU_AI_ACT_AGENT_GRADER_MODEL", "claude-haiku-5-5")
    assert md.Claude.from_env("EU_AI_ACT_AGENT_GRADER_MODEL").model == "claude-haiku-5-5"


@pytest.mark.parametrize("name, value", [("EU_AI_ACT_AGENT_EFFORT", "extreme"), ("EU_AI_ACT_AGENT_FALLBACKS", "maybe")])
def test_a_bad_setting_is_refused(monkeypatch, name, value):
    monkeypatch.setenv(name, value)

    with pytest.raises(ValueError, match=name):
        md.Claude.from_env()


def test_the_request_streams_with_effort_and_asks_for_the_default_fallback(sdk):
    text = md.Claude()("system prompt", "user message", 8000)

    assert text == "The answer."
    assert sdk["plain"] == [] and len(sdk["beta"]) == 1
    request = sdk["beta"][0]
    assert request["model"] == "claude-opus-5-5" and request["max_tokens"] == 8000 and request["system"] == "system prompt"
    assert request["messages"] == [{"role": "user", "content": "user message"}]
    assert request["output_config"] == {"effort": "high"}
    assert request["fallbacks"] == "default" and request["betas"] == [md.FALLBACK_BETA]
    assert "thinking" not in request and "temperature" not in request


def test_with_fallbacks_off_it_uses_the_plain_endpoint_and_sends_no_beta(sdk):
    md.Claude(effort=None, fallbacks=False)("s", "u", 100)

    assert sdk["beta"] == [] and set(sdk["plain"][0]) == {"model", "max_tokens", "system", "messages"}


def test_a_refusal_is_raised_with_its_category(sdk):
    sdk["message"] = Message(stop_reason="refusal", content=[], category="cyber")

    with pytest.raises(md.ModelRefused, match="cyber"):
        md.Claude()("s", "u", 100)


def test_hitting_max_tokens_warns_and_still_returns_the_text(sdk, capsys):
    sdk["message"] = Message(stop_reason="max_tokens")

    assert md.Claude()("s", "u", 100) == "The answer."
    assert "max_tokens=100" in capsys.readouterr().err
