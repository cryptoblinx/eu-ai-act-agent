"""The language model behind the agent. One call in, one text out: `Llm` is a plain function so tests and other
providers can swap it. The default is Claude through the official SDK, configured from the environment."""
from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
EFFORTS = ("low", "medium", "high", "xhigh", "max")

Llm = Callable[[str, str, int], str]   # (system prompt, user message, max_tokens) → the model's text


class InvalidOutput(ValueError):
    """The model returned something that does not pass validation."""


class ModelRefused(RuntimeError):
    """The model declined the request (stop_reason "refusal"), and so did its fallback if one was tried."""


def read_json(text: str) -> dict[str, Any]:
    """The first JSON object in the answer, with or without a ``` fence around it."""
    start = text.find("{")
    if start < 0:
        raise InvalidOutput("the answer contains no JSON")
    decoder, error = json.JSONDecoder(), None
    while start >= 0:
        try:
            data, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError as exc:
            if not _closes(text, start):
                # The object never closes: the answer was cut. Looking further would only find one of its inner
                # objects (a single source) and pass it off as the whole answer.
                raise InvalidOutput("the answer was cut before its JSON ended (it hit the output limit)") from exc
            error = error or exc
            # Prose with a stray brace before the object ("Here {x} is: {...}"): try the next brace after the failure.
            start = text.find("{", max(exc.pos, start + 1))
            continue
        if isinstance(data, dict):
            return data
        start = text.find("{", start + 1)
    raise InvalidOutput(f"broken JSON: {error}")


def _closes(text: str, start: int) -> bool:
    """Whether the brace at `start` is closed before the text ends, skipping braces inside strings."""
    depth, in_string, escaped = 0, False, False
    for char in text[start:]:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
            if depth == 0:
                return True
    return False


@dataclass(frozen=True)
class Claude:
    """`Llm` on the Claude API. Credentials come from the environment (ANTHROPIC_API_KEY, or an `ant auth login`
    profile); ANTHROPIC_BASE_URL points it at a gateway. Requests are streamed so long answers do not hit HTTP timeouts."""
    model: str = DEFAULT_MODEL
    effort: str | None = "high"
    fallbacks: bool = True      # if the model declines, the API retries the same request on its default fallback model

    @classmethod
    def from_env(cls, model_variable: str = "EU_AI_ACT_AGENT_MODEL") -> "Claude":
        model = os.environ.get(model_variable) or os.environ.get("EU_AI_ACT_AGENT_MODEL") or DEFAULT_MODEL
        effort = os.environ.get("EU_AI_ACT_AGENT_EFFORT", "high").strip().lower() or None
        if effort is not None and effort not in EFFORTS:
            raise ValueError(f"EU_AI_ACT_AGENT_EFFORT is {effort!r}; valid: {', '.join(EFFORTS)}, or empty")
        fallbacks = os.environ.get("EU_AI_ACT_AGENT_FALLBACKS", "default").strip().lower()
        if fallbacks not in ("default", "off"):
            raise ValueError(f"EU_AI_ACT_AGENT_FALLBACKS is {fallbacks!r}; valid: default, off")
        return cls(model, effort, fallbacks == "default")

    def __call__(self, system: str, user: str, max_tokens: int) -> str:
        import anthropic

        client = anthropic.Anthropic(max_retries=4)   # the exam runs cases in parallel: ride out short rate limits
        request: dict[str, Any] = {"model": self.model, "max_tokens": max_tokens, "system": system,
                                   "messages": [{"role": "user", "content": user}]}
        if self.effort:
            request["output_config"] = {"effort": self.effort}
        if self.fallbacks:
            stream = client.beta.messages.stream(**request, betas=[FALLBACK_BETA], fallbacks="default")
        else:
            stream = client.messages.stream(**request)
        with stream as events:
            message = events.get_final_message()
        if message.stop_reason == "refusal":
            category = getattr(getattr(message, "stop_details", None), "category", None)
            raise ModelRefused(f"the model declined this request (category: {category or 'not given'})")
        if message.stop_reason == "max_tokens":
            print(f"warning: the answer hit max_tokens={max_tokens} and may be cut (reasoning counts inside the limit)", file=sys.stderr)
        return "".join(block.text for block in message.content if block.type == "text").strip()
