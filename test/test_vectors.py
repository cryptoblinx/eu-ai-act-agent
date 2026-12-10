"""Search by meaning: the vectors next to the index, the call to Ollama and the choice between the two searches.
The embedding call is always a fake, so no test needs Ollama or the network."""
from __future__ import annotations

import io
import json
import urllib.error

import pytest
from test_index import note

from eu_ai_act_agent import vectors
from eu_ai_act_agent.index import Library
from eu_ai_act_agent.vectors import Ollama, Vectors

MODEL = "fake-model"
AXES = ("transcri", "officer", "transparen")


class FakeEmbed:
    """One axis per topic: a text that mentions the topic in English or Spanish points along it."""

    def __init__(self):
        self.calls = []

    def __call__(self, texts):
        self.calls.append(list(texts))
        return [[1.0 if axis in text.lower() or (axis == "officer" and "responsable de ia" in text.lower()) else 0.0
                 for axis in AXES] + [0.01] for text in texts]


def library(tmp_path):
    lib = Library(tmp_path / "library.db")
    lib.replace(note("guidance/art-50/en", "en", [
        ("3.1.1 Systems that interact", "Transcription tools do not interact directly with natural persons."),
        ("4.3 Exceptions", "Standard adjustments to colour and contrast.")], name="Guidelines"))
    lib.replace(note("guidance/faq/en", "en", [("Is an AI officer necessary?", "No governance structure is mandated.")], name="FAQ"))
    return lib


def test_sync_embeds_every_chunk_with_its_source_name_and_section(tmp_path):
    lib, embed = library(tmp_path), FakeEmbed()

    counts = Vectors(tmp_path / "vectors.db").sync(lib, embed, MODEL)

    sent = [text for call in embed.calls for text in call]
    assert counts == {"sources": 2, "chunks": 3, "removed": 0}
    assert "Guidelines\n3.1.1 Systems that interact\nTranscription tools" in sent[0]


def test_a_second_sync_embeds_nothing(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "vectors.db")
    store.sync(lib, FakeEmbed(), MODEL)
    again = FakeEmbed()

    assert store.sync(lib, again, MODEL) == {"sources": 0, "chunks": 0, "removed": 0}
    assert again.calls == []


def test_only_the_source_that_changed_is_embedded_again(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "vectors.db")
    store.sync(lib, FakeEmbed(), MODEL)
    lib.replace(note("guidance/faq/en", "en", [("Is an AI officer necessary?", "No. Nothing is mandated.")], name="FAQ", digest="h2"))
    again = FakeEmbed()

    counts = store.sync(lib, again, MODEL)

    assert counts == {"sources": 1, "chunks": 1, "removed": 0}
    assert [text for call in again.calls for text in call] == ["FAQ\nIs an AI officer necessary?\nNo. Nothing is mandated."]


def test_a_source_removed_from_the_library_loses_its_vectors(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "vectors.db")
    store.sync(lib, FakeEmbed(), MODEL)
    lib.remove("guidance/faq/en")

    assert store.sync(lib, FakeEmbed(), MODEL)["removed"] == 1
    assert store.covers(lib, MODEL)


def test_another_model_embeds_everything_again(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "vectors.db")
    store.sync(lib, FakeEmbed(), MODEL)

    assert not store.covers(lib, "other-model")
    assert store.sync(lib, FakeEmbed(), "other-model")["chunks"] == 3
    assert store.covers(lib, "other-model") and not store.covers(lib, MODEL)


def test_a_failed_embedding_leaves_the_vectors_as_they_were(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "vectors.db")
    store.sync(lib, FakeEmbed(), MODEL)
    lib.replace(note("guidance/faq/en", "en", [("Is an AI officer necessary?", "Changed.")], name="FAQ", digest="h2"))

    def broken(texts):
        raise OSError("connection refused")

    with pytest.raises(OSError):
        store.sync(lib, broken, MODEL)
    assert not store.covers(lib, MODEL)                       # the changed source has no vectors of its own version


def test_covers_is_false_without_a_file_and_does_not_create_one(tmp_path):
    store = Vectors(tmp_path / "vectors.db")

    assert not store.covers(library(tmp_path), MODEL)
    assert not store.path.exists()


def test_ranking_puts_the_chunk_closest_in_meaning_first(tmp_path):
    lib, store, embed = library(tmp_path), Vectors(tmp_path / "vectors.db"), FakeEmbed()
    store.sync(lib, embed, MODEL)

    ranked = store.ranking(embed, MODEL)("Una IA que transcribe consultas")

    sections = {row["id"]: row["section"] for path in lib.loaded() for row in lib.chunks(path)}
    assert sections[ranked[0]] == "3.1.1 Systems that interact" and len(ranked) == 3


def test_a_long_library_is_embedded_in_batches(tmp_path):
    lib, embed = Library(tmp_path / "library.db"), FakeEmbed()
    lib.replace(note("law/long", "en", [(f"Article {n}", "transparency") for n in range(1, 41)]))

    Vectors(tmp_path / "vectors.db").sync(lib, embed, MODEL)

    assert [len(call) for call in embed.calls] == [16, 16, 8]


# The call to Ollama, with the HTTP layer replaced.

class FakeHttp:
    def __init__(self, replies):
        self.replies, self.requests = replies, []

    def __call__(self, request, timeout=None):
        self.requests.append((request.full_url, json.loads(request.data) if request.data else None))
        reply = self.replies[request.full_url.rsplit("/", 1)[-1]]
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())


def test_ollama_sends_the_texts_to_the_embed_endpoint_of_the_local_server():
    http = FakeHttp({"embed": {"embeddings": [[0.1, 0.2], [0.3, 0.4]]}})

    vecs = Ollama("http://127.0.0.1:11434", "bge-m3", http)(["one", "two"])

    assert vecs == [[0.1, 0.2], [0.3, 0.4]]
    assert http.requests == [("http://127.0.0.1:11434/api/embed", {"model": "bge-m3", "input": ["one", "two"], "truncate": True})]


def test_ollama_is_ready_when_the_server_answers_and_has_the_model():
    http = FakeHttp({"tags": {"models": [{"name": "bge-m3:latest"}, {"name": "other:7b"}]}})

    assert Ollama("http://127.0.0.1:11434", "bge-m3", http).problem() is None
    assert Ollama("http://127.0.0.1:11434", "other:7b", http).problem() is None


def test_ollama_says_what_is_missing():
    down = FakeHttp({"tags": urllib.error.URLError("refused")})
    without = FakeHttp({"tags": {"models": [{"name": "llama:latest"}]}})

    assert "does not answer" in Ollama("http://127.0.0.1:11434", "bge-m3", down).problem()
    assert "ollama pull bge-m3" in Ollama("http://127.0.0.1:11434", "bge-m3", without).problem()


def test_a_wrong_number_of_vectors_is_an_error():
    http = FakeHttp({"embed": {"embeddings": [[0.1]]}})

    with pytest.raises(ValueError, match="1 vectors for 2 texts"):
        Ollama("http://127.0.0.1:11434", "bge-m3", http)(["one", "two"])


# The settings, and which search a command ends up using.

def test_settings_default_to_auto_with_the_multilingual_model_on_this_machine():
    assert vectors.Settings.from_env({}) == vectors.Settings("auto", "bge-m3", "http://127.0.0.1:11434")


def test_an_unknown_mode_or_a_url_that_is_not_http_is_refused():
    with pytest.raises(ValueError, match="auto, on or off"):
        vectors.Settings.from_env({"EU_AI_ACT_AGENT_EMBEDDINGS": "maybe"})
    with pytest.raises(ValueError, match="http"):
        vectors.Settings.from_env({"EU_AI_ACT_AGENT_OLLAMA_URL": "file:///etc/passwd"})


def test_off_never_asks_ollama(tmp_path):
    def never(*a, **k):
        raise AssertionError("Ollama was asked")

    by_meaning, line = vectors.choose(vectors.Settings("off", MODEL, "http://x"), library(tmp_path), Vectors(tmp_path / "v.db"),
                                      lambda s: never)

    assert by_meaning is None and line == "search: keywords only (search by meaning is off)"


class Ready(FakeEmbed):
    def problem(self):
        return None


class Down(FakeEmbed):
    def problem(self):
        return "Ollama does not answer at http://x"


def test_auto_uses_meaning_when_ollama_is_ready_and_every_source_has_vectors(tmp_path):
    lib, store, ollama = library(tmp_path), Vectors(tmp_path / "v.db"), Ready()
    store.sync(lib, ollama, MODEL)

    by_meaning, line = vectors.choose(vectors.Settings("auto", MODEL, "http://x"), lib, store, lambda s: ollama)

    assert by_meaning("transcription")[0] and line == f"search: keywords and meaning ({MODEL})"


def test_auto_falls_back_to_keywords_and_says_why(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "v.db")
    settings = vectors.Settings("auto", MODEL, "http://x")

    assert vectors.choose(settings, lib, store, lambda s: Ready()) == (
        None, "search: keywords only (the library has no vectors for fake-model: run `eu-ai-act-agent library refresh`)")
    store.sync(lib, Ready(), MODEL)
    assert vectors.choose(settings, lib, store, lambda s: Down()) == (None, "search: keywords only (Ollama does not answer at http://x)")


def test_auto_without_a_vectors_file_does_not_ask_ollama(tmp_path):
    def never(settings):
        raise AssertionError("Ollama was asked")

    by_meaning, _ = vectors.choose(vectors.Settings("auto", MODEL, "http://x"), library(tmp_path), Vectors(tmp_path / "v.db"), never)

    assert by_meaning is None


def test_on_fails_instead_of_falling_back(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "v.db")
    store.sync(lib, Ready(), MODEL)

    with pytest.raises(ValueError, match="EU_AI_ACT_AGENT_EMBEDDINGS is on.*does not answer"):
        vectors.choose(vectors.Settings("on", MODEL, "http://x"), lib, store, lambda s: Down())


# What `library refresh` does with the vectors once the index is up to date.

def test_refresh_embeds_what_changed_and_says_how_much(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "v.db")

    assert vectors.refresh(vectors.Settings("auto", MODEL, "http://x"), lib, store, lambda s: Ready()) == (
        True, "vectors: 3 chunks of 2 sources embedded with fake-model")
    assert store.covers(lib, MODEL)


def test_refresh_without_ollama_leaves_the_search_on_keywords_and_is_not_a_failure(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "v.db")

    made, line = vectors.refresh(vectors.Settings("auto", MODEL, "http://x"), lib, store, lambda s: Down())

    assert made and line == "vectors: not made (Ollama does not answer at http://x); the search stays on keywords"
    assert not store.path.exists()


def test_refresh_reports_an_embedding_that_failed_halfway(tmp_path):
    class Breaks(Ready):
        def __call__(self, texts):
            raise OSError("connection reset")

    made, line = vectors.refresh(vectors.Settings("auto", MODEL, "http://x"), library(tmp_path), Vectors(tmp_path / "v.db"), lambda s: Breaks())

    assert not made and "the embedding failed: connection reset" in line


def test_refresh_with_embeddings_off_asks_nothing_and_with_on_fails_loudly(tmp_path):
    lib, store = library(tmp_path), Vectors(tmp_path / "v.db")

    assert vectors.refresh(vectors.Settings("off", MODEL, "http://x"), lib, store, None) == (True, "vectors: not made (search by meaning is off)")
    with pytest.raises(ValueError, match="EU_AI_ACT_AGENT_EMBEDDINGS is on"):
        vectors.refresh(vectors.Settings("on", MODEL, "http://x"), lib, store, lambda s: Down())
