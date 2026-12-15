"""Shared fixtures: a fake model, a fake search and a small set of chunks. No test touches the network or a real model."""
from __future__ import annotations

import json

import pytest

from eu_ai_act_agent.reviewer import Context

META_ES = {"name": "Reglamento (UE) 2024/1689, consolidado", "url": "https://eur-lex.europa.eu/x", "level": "law", "lang": "es",
           "version_date": "2026-07-27", "consolidated": True}
CHUNKS = [
    {"path": "law/regulation/es/reglamento", "section": "Artículo 50. Obligaciones de transparencia", "text": "1. Los proveedores garantizarán…", "meta": META_ES},
    {"path": "law/regulation/es/reglamento", "section": "Artículo 4. Alfabetización en materia de IA", "text": "Los proveedores y responsables…", "meta": META_ES},
    {"path": "official-guidance/guidelines-definition/en/ai-system-definition", "section": "2.1 Elements", "text": "The definition…",
     "meta": {"name": "Guidelines on the AI system definition", "url": "https://ec.europa.eu/y", "level": "official-guidance",
              "lang": "en", "version_date": "2025-07-29"}},
]
EXTRA = [{"path": "law/omnibus/es/omnibus", "section": "Artículo 1. Modificaciones / punto 3: En el artículo 4…", "text": "Se sustituye…",
          "meta": {"name": "Reglamento (UE) 2026/1744", "url": "https://eur-lex.europa.eu/z", "level": "law", "lang": "es",
                   "version_date": "2026-07-24"}}]


def cite(chunk):
    return {"path": chunk["path"], "section": chunk["section"]}


GOOD = {"answer": "El deber del art. 50(1) es del proveedor.", "conclusions": [], "overlaps": [], "sources": [cite(CHUNKS[0])],
        "covered": True, "lang": "es"}


class FakeLlm:
    """Returns the prepared answers in order and records every call."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, system, user, max_tokens):
        self.calls.append({"system": system, "user": json.loads(user), "max_tokens": max_tokens})
        answer = self.answers.pop(0)
        return answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)


class FakeSearch:
    """The first search returns `first`; every later one returns `extra`."""

    def __init__(self, first=CHUNKS, extra=EXTRA):
        self.first, self.extra, self.calls = first, extra, []

    def __call__(self, question, limit):
        self.calls.append((question, limit))
        return list(self.first if len(self.calls) == 1 else self.extra)


@pytest.fixture(autouse=True)
def no_ollama(monkeypatch):
    """Search by meaning is off unless a test turns it on with a fake: no test asks a real Ollama for anything."""
    monkeypatch.setenv("EU_AI_ACT_AGENT_EMBEDDINGS", "off")


@pytest.fixture(scope="session")
def ctx():
    risks = {"acme": [{"topic": "Scope of AI labelling", "date": "2026-10-10", "decision": "Accepted by the board.", "source": "minutes"},
                      {"topic": "GDPR of US contacts", "date": "2026-11-15", "decision": "Accepted.", "source": "minutes"}]}
    return Context(Context.load().playbook, risks)
