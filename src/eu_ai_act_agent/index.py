"""The local library: chunks of the official texts in one SQLite file, with keyword search in Spanish and English.

No server. Each chunk is stemmed with the stemmer of its own language; a question is stemmed with both,
so a question in English finds the English text and one in Spanish finds the Spanish text. The section title (the article
number, the recital, the FAQ question) weighs more than the body, and one source can fill only a few of the results so
that a long text such as the Regulation does not crowd out the guidelines.

Search by meaning is optional and lives in vectors.py. When a search receives it, the two rankings are fused here by
reciprocal rank, so a chunk that shares no word with the question can still come back, and the weights and the cap
per source apply to the result exactly as they do to keywords alone.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import snowballstemmer

LANGUAGES = {"es": "spanish", "en": "english"}
SECTION_WEIGHT, BODY_WEIGHT = 4.0, 1.0
RRF_K = 60    # reciprocal rank fusion: a chunk scores 1 / (RRF_K + its place) in each ranking; 60 is the usual constant
WORD = re.compile(r"[^\W_]+")
# Words that say nothing about the subject of a question. Checked without accents ("qué" is "que").
STOPWORDS = frozenset("""
a al algo alguna alguno ante aqui asi aun aunque cada como con cual cuales cuando cuanto de debe deben del desde donde dos
e el ella ellas ellos en entre era eres es esa esas ese eso esos esta estan estas este esto estos fue ha hace hacer han
hay la las le les lo los mas me mi mis mismo muy ni no nos nuestra nuestro o otra otro para pero por porque puede pueden
que quien quienes se sea segun ser si sido sin sobre solo son su sus tal tambien tanto te tengo tener tiene tienen todo
todos tras tu tus un una unas uno unos usa usan uso usted y ya yo
about after all also am an and any are as at be been being both but by can could did do does each for from had has have
he her here him his how i if in into is it its just may me more most must my no nor not of on one only or other our out
over shall she should so some such than that the their them then there these they this those through to under up us use
used uses using very was we were what when where which while who whom whose why will with would you your
""".split())

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (path TEXT PRIMARY KEY, hash TEXT NOT NULL, name TEXT NOT NULL, loaded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chunks (id INTEGER PRIMARY KEY, path TEXT NOT NULL, section TEXT NOT NULL, text TEXT NOT NULL,
                                   meta TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS chunks_path ON chunks (path);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(section, body, tokenize = 'unicode61 remove_diacritics 2');
"""

_STEMMERS = {code: snowballstemmer.stemmer(name) for code, name in LANGUAGES.items()}


def _plain(word: str) -> str:
    """Lower case without accents, as the index stores it: "Artículo" and "articulo" are the same word."""
    return "".join(c for c in unicodedata.normalize("NFKD", word.lower()) if not unicodedata.combining(c))


def stems(text: str, lang: str) -> list[str]:
    """The words of a text, stemmed in one language, without stopwords. Numbers stay: "50" finds Article 50."""
    words = [w for w in WORD.findall(text.lower()) if _plain(w) not in STOPWORDS]
    return [_plain(w) for w in _STEMMERS[lang].stemWords(words)]


def query_terms(question: str) -> list[str]:
    """The search terms of a question: its stems in every language of the library, each one once."""
    seen: dict[str, None] = {}
    for lang in LANGUAGES:
        for term in stems(question, lang):
            seen.setdefault(term)
    return list(seen)


def _weight(path: str, weights: dict[str, float] | None) -> float:
    """The weight of the longest prefix of the path that has one; 1 if none does."""
    best = max((prefix for prefix in weights or {} if path.startswith(prefix)), key=len, default=None)
    return float(weights[best]) if best is not None else 1.0


class Library:
    """One SQLite file. Every call opens and closes its own connection, so it is safe to use from several threads."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.executescript(SCHEMA)
        return conn

    def loaded(self) -> dict[str, str]:
        """path → hash of every source in the library."""
        with closing(self._connect()) as conn:
            return dict(conn.execute("SELECT path, hash FROM sources").fetchall())

    def status(self) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT s.path, s.name, s.loaded_at, count(c.id) FROM sources s LEFT JOIN chunks c ON c.path = s.path "
                                "GROUP BY s.path ORDER BY s.path").fetchall()
        return [{"path": p, "name": n, "loaded_at": at, "chunks": k} for p, n, at, k in rows]

    def remove(self, path: str) -> None:
        with closing(self._connect()) as conn, conn:
            self._delete(conn, path)

    def replace(self, note: dict[str, Any]) -> None:
        """Swap one source for its new version in a single transaction: a failed load leaves the old one in place."""
        lang = note["lang"]
        with closing(self._connect()) as conn, conn:
            self._delete(conn, note["path"])
            for chunk in note["chunks"]:
                row = conn.execute("INSERT INTO chunks (path, section, text, meta) VALUES (?, ?, ?, ?)",
                                   (note["path"], chunk["section"], chunk["text"], json.dumps(chunk["meta"], ensure_ascii=False)))
                conn.execute("INSERT INTO chunks_fts (rowid, section, body) VALUES (?, ?, ?)",
                             (row.lastrowid, " ".join(stems(chunk["section"], lang)), " ".join(stems(chunk["text"], lang))))
            conn.execute("INSERT INTO sources (path, hash, name, loaded_at) VALUES (?, ?, ?, ?)",
                         (note["path"], note["hash"], note["name"], datetime.now(timezone.utc).isoformat(timespec="seconds")))

    @staticmethod
    def _delete(conn: sqlite3.Connection, path: str) -> None:
        conn.execute("DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE path = ?)", (path,))
        conn.execute("DELETE FROM chunks WHERE path = ?", (path,))
        conn.execute("DELETE FROM sources WHERE path = ?", (path,))

    def chunks(self, path: str) -> list[dict[str, Any]]:
        """The chunks of one source, in order, each with the id the search knows it by."""
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT id, section, text, meta FROM chunks WHERE path = ? ORDER BY id", (path,)).fetchall()
        return [{"id": chunk_id, "section": section, "text": text, "meta": json.loads(meta)} for chunk_id, section, text, meta in rows]

    def pinned(self, pins: list[dict[str, str]]) -> list[dict[str, Any]]:
        """The chunks named by `pins`: each pin gives the start of a source path and the start of a section title."""
        found: list[dict[str, Any]] = []
        with closing(self._connect()) as conn:
            for pin in pins:
                rows = conn.execute(
                    "SELECT path, section, text, meta FROM chunks WHERE substr(path, 1, ?) = ? AND substr(section, 1, ?) = ? ORDER BY id",
                    (len(pin["path"]), pin["path"], len(pin["section"]), pin["section"])).fetchall()
                found += [{"path": p, "section": s, "text": t, "meta": json.loads(m)} for p, s, t, m in rows]
        return found

    def search(self, question: str, limit: int, per_source: int = 4, weights: dict[str, float] | None = None,
               by_meaning: Callable[[str], list[int]] | None = None) -> list[dict[str, Any]]:
        """The best `limit` chunks for a question, at most `per_source` from the same source.

        `weights` multiplies the score of a source by the start of its path ("law/": 1.5): the text of the law can
        weigh more than a long technical guide that happens to share words with the question.
        `by_meaning` is the optional second search: it returns chunk ids, closest in meaning first, and its ranking
        is fused with the keyword ranking. Without it the search is by keywords alone."""
        terms = query_terms(question)
        if limit <= 0 or (not terms and by_meaning is None):
            return []
        with closing(self._connect()) as conn:
            # Every match, best first, with only its id and its source: the cap is applied over all of them, so a
            # source with hundreds of chunks (the Regulation) cannot push the guidelines out of the candidates.
            scored = conn.execute(
                "SELECT c.id, c.path, bm25(chunks_fts, ?, ?) FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
                "WHERE chunks_fts MATCH ?", (SECTION_WEIGHT, BODY_WEIGHT, " OR ".join(f'"{term}"' for term in terms))).fetchall() if terms else []
            if by_meaning is None:
                # bm25 is negative and lower is better, so a weight above 1 moves a source up.
                ranked = [(chunk_id, path) for chunk_id, path, _ in sorted(scored, key=lambda row: (row[2] * _weight(row[1], weights), row[0]))]
            else:
                ranked = self._fused(conn, scored, by_meaning(question), weights)
            taken: dict[str, int] = {}
            chosen = []
            for chunk_id, path in ranked:
                if taken.get(path, 0) >= per_source:
                    continue
                taken[path] = taken.get(path, 0) + 1
                chosen.append(chunk_id)
                if len(chosen) == limit:
                    break
            marks = ",".join("?" * len(chosen))
            rows = {row[0]: row[1:] for row in conn.execute(f"SELECT id, path, section, text, meta FROM chunks WHERE id IN ({marks})", chosen)}
        return [{"path": path, "section": section, "text": text, "meta": json.loads(meta)}
                for path, section, text, meta in (rows[chunk_id] for chunk_id in chosen)]

    @staticmethod
    def _fused(conn: sqlite3.Connection, scored: list[tuple[int, str, float]], close: list[int],
               weights: dict[str, float] | None) -> list[tuple[int, str]]:
        """Keywords and meaning as one ranking. Each chunk scores by its place in each of the two (reciprocal rank
        fusion), and the weight of its source multiplies the sum, once."""
        paths = dict(conn.execute("SELECT id, path FROM chunks"))
        by_keywords = [chunk_id for chunk_id, _, _ in sorted(scored, key=lambda row: (row[2], row[0]))]
        score: dict[int, float] = {}
        for ranking in (by_keywords, [chunk_id for chunk_id in close if chunk_id in paths]):
            for place, chunk_id in enumerate(ranking, 1):
                score[chunk_id] = score.get(chunk_id, 0.0) + 1.0 / (RRF_K + place)
        return [(chunk_id, paths[chunk_id])
                for chunk_id in sorted(score, key=lambda i: (-score[i] * _weight(paths[i], weights), i))]
