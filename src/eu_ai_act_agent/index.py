"""The local library: chunks of the official texts in one SQLite file, with keyword search in Spanish and English.

No server and no embeddings. Each chunk is stemmed with the stemmer of its own language; a question is stemmed with both,
so a question in English finds the English text and one in Spanish finds the Spanish text. The section title (the article
number, the recital, the FAQ question) weighs more than the body, and one source can fill only a few of the results so
that a long text such as the Regulation does not crowd out the guidelines.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import snowballstemmer

LANGUAGES = {"es": "spanish", "en": "english"}
SECTION_WEIGHT, BODY_WEIGHT = 4.0, 1.0
WORD = re.compile(r"[^\W_]+")
STOPWORDS = frozenset("""
a al algo ante como con cual cuando de del desde donde el ella ellas ellos en entre era es esa ese eso esta este esto
ha han hay la las le les lo los mas me mi muy no nos o para pero por que se segun ser si sin sobre son su sus tambien
te tiene un una uno unas unos y ya
about an and are as at be been but by can do does for from had has have how if in into is it its of on or our shall
should than that the their them then there these they this those to was were what when which who will with would you your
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

    def search(self, question: str, limit: int, per_source: int = 4) -> list[dict[str, Any]]:
        """The best `limit` chunks for a question, at most `per_source` from the same source."""
        terms = query_terms(question)
        if not terms or limit <= 0:
            return []
        match = " OR ".join(f'"{term}"' for term in terms)
        with closing(self._connect()) as conn:
            # Every match, best first, with only its id and its source: the cap is applied over all of them, so a
            # source with hundreds of chunks (the Regulation) cannot push the guidelines out of the candidates.
            ranked = conn.execute(
                "SELECT c.id, c.path FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
                "WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts, ?, ?)", (match, SECTION_WEIGHT, BODY_WEIGHT)).fetchall()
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
