"""Search by meaning, as an optional layer next to the keyword search.

An embedding model turns each chunk into a vector, and a question into another; the chunks whose vectors point the same
way as the question's are close to it in meaning, whatever words or language they use. The model runs in Ollama on this
machine, so no text leaves it, and the call is plain HTTP: the agent needs no extra Python package and still runs with
no Ollama at all.

The vectors live in their own SQLite file next to the index. Each source is stored with the hash of the version that
was embedded and the model that did it, so a refresh embeds only what changed, and a search uses the vectors only when
every source of the library has them for the current model.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import urllib.error
import urllib.request
from array import array
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from eu_ai_act_agent.index import Library

Embed = Callable[[list[str]], list[list[float]]]
MODES = ("auto", "on", "off")
DEFAULT_MODEL = "bge-m3"                      # multilingual: a question in Spanish finds a passage in English
DEFAULT_URL = "http://127.0.0.1:11434"        # Ollama on this machine
BATCH = 16                                    # chunks per call
TIMEOUT_READY, TIMEOUT_EMBED = 3, 300         # seconds: the first call also loads the model

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (path TEXT PRIMARY KEY, hash TEXT NOT NULL, model TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vectors (chunk_id INTEGER PRIMARY KEY, path TEXT NOT NULL, vec BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS vectors_path ON vectors (path);
"""


@dataclass(frozen=True)
class Settings:
    mode: str      # auto: use meaning when Ollama and the vectors are there; on: fail if they are not; off: never
    model: str
    url: str

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        mode = (env.get("EU_AI_ACT_AGENT_EMBEDDINGS") or "auto").strip().lower()
        if mode not in MODES:
            raise ValueError(f"EU_AI_ACT_AGENT_EMBEDDINGS is {mode!r}: it has to be auto, on or off")
        url = (env.get("EU_AI_ACT_AGENT_OLLAMA_URL") or DEFAULT_URL).strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise ValueError("EU_AI_ACT_AGENT_OLLAMA_URL has to start with http:// or https://")
        return cls(mode, (env.get("EU_AI_ACT_AGENT_EMBED_MODEL") or DEFAULT_MODEL).strip(), url)


class Ollama:
    """The embedding model, through the HTTP API of an Ollama server."""

    def __init__(self, url: str, model: str, open_url: Callable[..., Any] = urllib.request.urlopen):
        self.url, self.model, self.open_url = url, model, open_url

    def _call(self, endpoint: str, body: dict[str, Any] | None, timeout: int) -> dict[str, Any]:
        request = urllib.request.Request(f"{self.url}/api/{endpoint}", data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
        with self.open_url(request, timeout=timeout) as reply:
            return json.load(reply)

    def problem(self) -> str | None:
        """Why this model cannot be used right now, or None if it can."""
        try:
            names = [str(m.get("name", "")) for m in self._call("tags", None, TIMEOUT_READY).get("models", [])]
        except (OSError, ValueError):   # nothing listening, a timeout, or something that is not Ollama
            return f"Ollama does not answer at {self.url}"
        if self.model not in names and f"{self.model}:latest" not in names:
            return f"Ollama does not have the model {self.model}: run `ollama pull {self.model}`"
        return None

    def __call__(self, texts: list[str]) -> list[list[float]]:
        vectors = self._call("embed", {"model": self.model, "input": texts, "truncate": True}, TIMEOUT_EMBED).get("embeddings") or []
        if len(vectors) != len(texts):
            raise ValueError(f"Ollama returned {len(vectors)} vectors for {len(texts)} texts")
        return vectors


def _dot(a: array, b: array) -> float:
    return math.sumprod(a, b) if hasattr(math, "sumprod") else sum(x * y for x, y in zip(a, b))   # sumprod: Python 3.12


def _unit(vector: list[float]) -> array:
    """The vector with length 1, so that a dot product between two of them is their cosine."""
    length = math.sqrt(sum(x * x for x in vector)) or 1.0
    return array("f", (x / length for x in vector))


class Vectors:
    """One SQLite file of vectors, keyed by the chunk ids of the library next to it."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.executescript(SCHEMA)
        return conn

    def _embedded(self, model: str) -> dict[str, str]:
        """path → hash of every source that has vectors made by this model."""
        if not self.path.exists():
            return {}
        with closing(self._connect()) as conn:
            return dict(conn.execute("SELECT path, hash FROM sources WHERE model = ?", (model,)).fetchall())

    def covers(self, library: Library, model: str) -> bool:
        """True if every source of the library, in the version that is loaded, has vectors made by this model."""
        loaded = library.loaded()
        return bool(loaded) and self._embedded(model) == loaded

    def sync(self, library: Library, embed: Embed, model: str) -> dict[str, int]:
        """Embed the sources that are new, changed or were embedded by another model, and drop the ones that are gone.
        One source at a time, each in its own transaction: a failure keeps what was already done."""
        loaded, embedded = library.loaded(), self._embedded(model)
        counts = {"sources": 0, "chunks": 0, "removed": 0}
        with closing(self._connect()) as conn:
            gone = [path for (path,) in conn.execute("SELECT path FROM sources") if path not in loaded]
            with conn:
                for path in gone:
                    self._delete(conn, path)
            counts["removed"] = len(gone)
            for path, digest in sorted(loaded.items()):
                if embedded.get(path) == digest:
                    continue
                chunks = library.chunks(path)
                texts = [f"{c['meta'].get('name', '')}\n{c['section']}\n{c['text']}" for c in chunks]
                vectors = [v for start in range(0, len(texts), BATCH) for v in embed(texts[start:start + BATCH])]
                with conn:
                    self._delete(conn, path)
                    conn.executemany("INSERT INTO vectors (chunk_id, path, vec) VALUES (?, ?, ?)",
                                     [(c["id"], path, _unit(v).tobytes()) for c, v in zip(chunks, vectors)])
                    conn.execute("INSERT INTO sources (path, hash, model) VALUES (?, ?, ?)", (path, digest, model))
                counts["sources"] += 1
                counts["chunks"] += len(chunks)
        return counts

    @staticmethod
    def _delete(conn: sqlite3.Connection, path: str) -> None:
        conn.execute("DELETE FROM vectors WHERE path = ?", (path,))
        conn.execute("DELETE FROM sources WHERE path = ?", (path,))

    def ranking(self, embed: Embed, model: str) -> Callable[[str], list[int]]:
        """A function from a question to the chunk ids of the library, closest in meaning first.
        The vectors are read once, on the first question, and shared by every thread after that."""
        lock, loaded = threading.Lock(), []

        def rows() -> list[tuple[int, array]]:
            with lock:
                if not loaded:
                    with closing(self._connect()) as conn:
                        found = conn.execute("SELECT v.chunk_id, v.vec FROM vectors v JOIN sources s ON s.path = v.path "
                                             "WHERE s.model = ?", (model,)).fetchall()
                    loaded.append([(chunk_id, array("f", blob)) for chunk_id, blob in found])
                return loaded[0]

        def by_meaning(question: str) -> list[int]:
            query = _unit(embed([question])[0])
            closeness = {chunk_id: _dot(query, vector) for chunk_id, vector in rows() if len(vector) == len(query)}
            return sorted(closeness, key=lambda chunk_id: (-closeness[chunk_id], chunk_id))
        return by_meaning


def ollama(settings: Settings) -> Ollama:
    return Ollama(settings.url, settings.model)


def choose(settings: Settings, library: Library, store: Vectors,
           connect: Callable[[Settings], Any] = ollama) -> tuple[Callable[[str], list[int]] | None, str]:
    """Which search a command uses: (the search by meaning or None, one line that says which and why).
    The line is always printed, so two machines that answer differently can see that they searched differently."""
    if settings.mode == "off":
        return None, "search: keywords only (search by meaning is off)"
    if not store.covers(library, settings.model):   # checked first: with no vectors there is no reason to call Ollama
        reason = f"the library has no vectors for {settings.model}: run `eu-ai-act-agent library refresh`"
    else:
        model = connect(settings)
        reason = model.problem()
        if reason is None:
            return store.ranking(model, settings.model), f"search: keywords and meaning ({settings.model})"
    if settings.mode == "on":
        raise ValueError(f"EU_AI_ACT_AGENT_EMBEDDINGS is on, but {reason}")
    return None, f"search: keywords only ({reason})"


def refresh(settings: Settings, library: Library, store: Vectors, connect: Callable[[Settings], Any] = ollama) -> tuple[bool, str]:
    """Bring the vectors up to date after a library refresh: (it went well, one line for the person)."""
    if settings.mode == "off":
        return True, "vectors: not made (search by meaning is off)"
    model = connect(settings)
    reason = model.problem()
    if reason is None:
        try:
            counts = store.sync(library, model, settings.model)
        except (OSError, ValueError) as exc:
            reason = f"the embedding failed: {exc}"
        else:
            return True, (f"vectors: {counts['chunks']} chunks of {counts['sources']} sources embedded with {settings.model}"
                          + (f", {counts['removed']} sources removed" if counts["removed"] else ""))
    if settings.mode == "on":
        raise ValueError(f"EU_AI_ACT_AGENT_EMBEDDINGS is on, but {reason}")
    return not reason.startswith("the embedding failed"), f"vectors: not made ({reason}); the search stays on keywords"
