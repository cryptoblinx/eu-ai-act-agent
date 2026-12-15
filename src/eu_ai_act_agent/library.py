"""Build and refresh the library of one law: download the sources of etc/laws/<law>/sources.yaml, split them by article,
recital, annex or heading, and load them into the local index.

Only what changed is reloaded (one hash per source). A source that fails does not break the refresh and is not removed
from the index: a network error never deletes what was already there. The refresh also checks whether EUR-Lex has
published a newer consolidated version than the one in the list, and says so. A stale library with no warning is the
worst failure this agent can have.
"""
from __future__ import annotations

import hashlib
import re
import sys
import time
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from eu_ai_act_agent import text as tx
from eu_ai_act_agent.index import LANGUAGES, Library

CHUNKING_VERSION = 1                # raise it when extraction or chunking changes: every hash changes and all is reloaded
TYPES = ("html", "pdf", "file")
LEVELS = ("law", "official-guidance", "opinion", "draft", "own-note")
MIN_ARTICLES = {"regulation": 100, "omnibus": 3}   # fewer means an error page or a cut text: the source counts as failed
ARTICLE_HEADING = re.compile(r"^## (Artículo|Article) \d", re.MULTILINE)
DOWNLOAD_SECONDS = 120
RETRIES = 3                         # EUR-Lex answers with an AWS WAF challenge after a few requests: 202 and an empty body
RETRY_WAIT = 20                     # seconds; doubled on each attempt
PAUSE_BETWEEN_DOWNLOADS = 3         # seconds between sources, so the WAF stays asleep
USER_AGENT = "eu-ai-act-agent/0.1 (open-source library refresh)"
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
OWN_NOTE_WARNING = "The user's own note: it is not law and not official guidance"
DRAFT_WARNING = ("Draft published for consultation: it is not final and its text can change. Say that it is a draft every time "
                 "you use it; if it clashes with the law or with final guidance, the final text wins")

Open = Callable[..., Any]
Sleep = Callable[[float], Any]


@dataclass(frozen=True)
class Source:
    name: str
    url: str                          # an https URL, or a path relative to the notes folder when type is "file"
    type: str
    topic: str
    level: str
    lang: str
    date: str
    consolidated: bool | None = None  # only for the Regulation: False if it is the original without the Omnibus inside
    note: str | None = None           # what the agent must know about the source (machine translation, outdated parts...)


@dataclass(frozen=True)
class Watch:
    """A page that shows whether EUR-Lex published a new consolidated version: `pattern` captures the YYYYMMDD date of
    each version and `known` is the one in the list. A newer one is reported; the list is never changed on its own."""
    name: str
    url: str
    pattern: str
    known: str


def read_sources(yaml_path: Path) -> tuple[list[Source], list[Watch]]:
    data = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8")) or {}
    sources = []
    for i, s in enumerate(data.get("sources") or []):
        missing = [k for k in ("name", "url", "type", "topic", "level", "lang", "date") if not s.get(k)]
        if missing:
            raise ValueError(f"source {i}: missing {', '.join(missing)}")
        if s["type"] not in TYPES:
            raise ValueError(f"source {s['name']}: unknown type {s['type']}; valid: {', '.join(TYPES)}")
        if s["level"] not in LEVELS:
            raise ValueError(f"source {s['name']}: unknown level {s['level']}; valid: {', '.join(LEVELS)}")
        if s["lang"] not in LANGUAGES:
            raise ValueError(f"source {s['name']}: unknown language {s['lang']}; valid: {', '.join(LANGUAGES)}")
        if not DATE.match(str(s["date"])):
            raise ValueError(f"source {s['name']}: the date goes as YYYY-MM-DD, got {s['date']!r}")
        if (s["level"] == "own-note") != (s["type"] == "file"):
            raise ValueError(f"source {s['name']}: an own note comes from a local file, and local files are only own notes")
        if s["level"] == "draft" and not s.get("note"):
            raise ValueError(f"source {s['name']}: a draft needs a note that says who consults on it and until when")
        if s["type"] != "file" and not str(s["url"]).startswith("https://"):
            raise ValueError(f"source {s['name']}: the url must start with https://")
        consolidated = s.get("consolidated")
        if consolidated is not None and not isinstance(consolidated, bool):
            raise ValueError(f"source {s['name']}: consolidated is true or false")
        sources.append(Source(str(s["name"]), str(s["url"]), s["type"], str(s["topic"]), s["level"], s["lang"],
                              str(s["date"]), consolidated, str(s["note"]).strip() if s.get("note") else None))
    paths = [path_of(s) for s in sources]
    repeated = sorted({p for p in paths if paths.count(p) > 1})
    if repeated:
        raise ValueError(f"two sources end up at the same path: {', '.join(repeated)}")
    watches = []
    for w in data.get("watch") or []:
        missing = [k for k in ("name", "url", "pattern", "known") if not w.get(k)]
        if missing:
            raise ValueError(f"watch {w.get('name')}: missing {', '.join(missing)}")
        re.compile(w["pattern"])
        watches.append(Watch(str(w["name"]), str(w["url"]), str(w["pattern"]), str(w["known"])))
    return sources, watches


def path_of(s: Source) -> str:
    return f"{s.level}/{s.topic}/{s.lang}/{tx.slug(s.name)}"


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data + f"|{CHUNKING_VERSION}".encode()).hexdigest()


# --- download ------------------------------------------------------------------------------------------------------

def fetch(url: str, open_url: Open = urllib.request.urlopen, sleep: Sleep = time.sleep) -> bytes:
    """The bytes of a URL. A 202 or an empty body (the EUR-Lex WAF challenge) is retried after 20, 40 and 80 seconds."""
    status, data = 0, b""
    for attempt in range(RETRIES + 1):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with open_url(request, timeout=DOWNLOAD_SECONDS) as response:
            status = getattr(response, "status", 200)
            data = response.read()
        if status == 200 and data.strip():
            return data
        if attempt < RETRIES:
            sleep(RETRY_WAIT * 2 ** attempt)
    raise OSError(f"HTTP {status} with {len(data)} bytes after {RETRIES} retries (WAF challenge?)")


def read_note(relative: str, notes_dir: Path | None) -> bytes:
    """An own note, read from the notes folder. Paths that leave the folder are refused."""
    if notes_dir is None:
        raise OSError("this source is a local file and no notes folder was given (--notes)")
    base = Path(notes_dir).resolve()
    target = (base / relative).resolve()
    if base != target and base not in target.parents:
        raise OSError(f"{relative} is outside the notes folder")
    return target.read_bytes()


def download(s: Source, cache: Path, open_url: Open = urllib.request.urlopen, notes_dir: Path | None = None,
             sleep: Sleep = time.sleep) -> bytes | None:
    """The bytes of a source (and a copy in cache/<path>.<ext>); None and a line on stderr if it fails. A PDF is
    recognised by its first bytes: some official links arrive without a useful Content-Type."""
    try:
        data = read_note(s.url, notes_dir) if s.type == "file" else fetch(s.url, open_url, sleep)
        if s.type == "pdf" and not data.lstrip()[:5].startswith(b"%PDF"):
            raise OSError("not a PDF (an error page or a cookie page?)")
    except Exception as exc:  # any network, HTTP or file failure: the source counts as failed
        print(f"could not download {s.name} ({s.url}): {type(exc).__name__}: {exc}", file=sys.stderr)
        return None
    if not data.strip():
        print(f"empty download: {s.name}", file=sys.stderr)
        return None
    target = Path(cache) / f"{path_of(s)}.{'md' if s.type == 'file' else s.type}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return data


# --- from bytes to chunks ------------------------------------------------------------------------------------------

def text_of(s: Source, data: bytes) -> str:
    if s.type == "file":
        return tx.strip_frontmatter(data.decode("utf-8", errors="replace"))
    if s.type == "pdf":
        raw = tx.extract_pdf(data)
        return tx.structure_law(raw, s.lang) if s.level == "law" else tx.structure_guide(raw)
    raw = tx.extract_html(data.decode("utf-8", errors="replace"))
    if s.level == "law":   # split by article, recital and annex
        return tx.structure_law(raw, s.lang)
    if s.topic.startswith("questions"):
        return tx.structure_questions(raw)
    return tx.structure_guide(raw, title_may_end_in_stop=True)


def meta_of(s: Source) -> dict[str, Any]:
    meta: dict[str, Any] = {"name": s.name, "url": s.url, "topic": s.topic, "level": s.level, "lang": s.lang, "version_date": s.date}
    if s.consolidated is not None:
        meta["consolidated"] = s.consolidated
    notes = ([s.note] if s.note else []) + ([OWN_NOTE_WARNING] if s.level == "own-note" else []) + ([DRAFT_WARNING] if s.level == "draft" else [])
    if notes:
        meta["note"] = ". ".join(notes)
    return meta


def note_of(s: Source, text: str, source_hash: str) -> dict[str, Any]:
    """A source ready to load: one chunk per section, cut at 3,000 characters. Every chunk keeps the date of its version."""
    meta = meta_of(s)
    pieces = [(section, piece) for section, content in tx.sections(text, s.name) or [(s.name, text)] for piece in tx.cut(content)]
    # A citation is a (source, section) pair, so a section name is unique inside its source: a long article cut in
    # three, or a heading that appears twice, is numbered "Article 3. Definitions [1]", "[2]", "[3]".
    total = Counter(section for section, _ in pieces)
    seen: Counter[str] = Counter()
    chunks = []
    for section, piece in pieces:
        seen[section] += 1
        chunks.append({"section": f"{section} [{seen[section]}]" if total[section] > 1 else section, "text": piece, "meta": meta})
    fingerprint = hashlib.sha256(f"{source_hash}|{s.topic}|{s.level}|{s.date}|{s.consolidated}|{s.note}".encode()).hexdigest()
    return {"path": path_of(s), "name": s.name, "lang": s.lang, "hash": fingerprint, "chunks": chunks}


def differences(loaded: dict[str, str], notes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """The notes that are new or have another hash (to reload) and the loaded paths that are no longer in the list (to remove)."""
    listed = {n["path"] for n in notes}
    return [n for n in notes if loaded.get(n["path"]) != n["hash"]], [path for path in loaded if path not in listed]


# --- watching EUR-Lex ----------------------------------------------------------------------------------------------

def newer_versions(w: Watch, page: str) -> list[str]:
    """The YYYYMMDD dates of consolidated versions later than the one in the list, newest first."""
    dates = {m.group(1) for m in re.finditer(w.pattern, page)}
    return sorted((d for d in dates if d > w.known), reverse=True)


def _day(yyyymmdd: str) -> str:
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"


def watch(watches: list[Watch], open_url: Open, sleep: Sleep = time.sleep) -> tuple[list[str], list[str]]:
    """(warnings about a newer version, watches that could not be read)."""
    warnings, failed = [], []
    for w in watches:
        try:
            page = fetch(w.url, open_url, sleep).decode("utf-8", errors="replace")
        except Exception as exc:
            print(f"could not read the watch {w.name} ({w.url}): {type(exc).__name__}: {exc}", file=sys.stderr)
            failed.append(w.name)
            continue
        newer = newer_versions(w, page)
        if newer:
            warnings.append(f"{w.name}: EUR-Lex has a version dated {_day(newer[0])}, newer than the one in the list "
                            f"({_day(w.known)}). Put its URL and its date in sources.yaml, refresh and run the exam again.")
    return warnings, failed


# --- refresh -------------------------------------------------------------------------------------------------------

def summary(changed: list[dict[str, Any]], removed: list[str], failed: list[str], warnings: list[str],
            failed_watches: list[str]) -> str | None:
    """What a person needs to know after a refresh, or None if nothing changed and nothing failed."""
    if not (changed or removed or failed or warnings or failed_watches):
        return None
    if failed or failed_watches:
        title = "Library: a download failed"
    elif warnings:
        title = "Library: EUR-Lex has a new version"
    else:
        title = "Library: sources changed"
    parts = []
    if changed:
        parts.append(f"Changed and reloaded ({len(changed)}): " + "; ".join(n["name"] for n in changed))
    if removed:
        parts.append(f"No longer in the list and removed ({len(removed)}).")
    if failed:
        parts.append(f"Could not be downloaded ({len(failed)}); the previous version stays: " + "; ".join(failed))
    if failed_watches:
        parts.append("Could not check EUR-Lex for a new version: " + "; ".join(failed_watches))
    return "\n".join([title, *parts, *warnings])


def _notes(sources: list[Source], cache: Path, open_url: Open, notes_dir: Path | None,
           sleep: Sleep) -> tuple[list[dict[str, Any]], list[str]]:
    notes, failed = [], []
    for n, s in enumerate(sources):
        if n and s.type != "file":
            sleep(PAUSE_BETWEEN_DOWNLOADS)
        data = download(s, cache, open_url, notes_dir, sleep)
        if data is None:
            failed.append(s.name)
            continue
        try:
            text = text_of(s, data)
        except Exception as exc:
            print(f"could not read {s.name}: {type(exc).__name__}: {exc}", file=sys.stderr)
            failed.append(s.name)
            continue
        if not text.strip():
            print(f"no text: {s.name}", file=sys.stderr)
            failed.append(s.name)
            continue
        articles = len(ARTICLE_HEADING.findall(text))
        if articles < MIN_ARTICLES.get(s.topic, 0):
            print(f"{s.name}: only {articles} articles (minimum {MIN_ARTICLES[s.topic]}); it does not replace what is loaded", file=sys.stderr)
            failed.append(s.name)
            continue
        notes.append(note_of(s, text, hash_bytes(data)))
    return notes, failed


def refresh(sources: list[Source], watches: list[Watch], cache: Path, library: Library | None,
            open_url: Open = urllib.request.urlopen, notes_dir: Path | None = None, dry_run: bool = False,
            sleep: Sleep = time.sleep) -> int:
    """Download, split and load only what changed; check EUR-Lex for a newer version; print what a person needs to know.

    Returns 0 if all went well, 1 if a source or a watch failed, 2 if nothing could be read (the index is left alone).
    With dry_run the downloads still land in the cache, the counts say what a real refresh would do, and nothing is
    written to the index.
    """
    # The watch goes first: after dozens of downloads EUR-Lex raises its WAF challenge and the versions page stops answering.
    warnings, failed_watches = watch(watches, open_url, sleep)
    notes, failed = _notes(sources, Path(cache), open_url, notes_dir, sleep)
    if not notes:
        print("nothing could be read: the index is left as it was")
        _say(summary([], [], failed, warnings, failed_watches))
        return 2
    # A dry run compares with what is loaded but never creates the index file.
    loaded = library.loaded() if library is not None and (not dry_run or library.path.exists()) else {}
    changed, removed = differences(loaded, notes)
    failed_paths = {path_of(s) for s in sources if s.name in failed}
    removed = [path for path in removed if path not in failed_paths]
    counts = {"sources": len(sources), "reloaded": len(changed), "removed": len(removed), "failed": len(failed),
              "newer_versions": len(warnings), "chunks": sum(len(n["chunks"]) for n in changed)}
    if not dry_run and library is not None:
        for path in removed:
            library.remove(path)
        for note in changed:
            library.replace(note)
    print(("dry run: " if dry_run or library is None else "") + ", ".join(f"{k} {v}" for k, v in counts.items()))
    _say(summary(changed, removed, failed, warnings, failed_watches))
    return 1 if (failed or failed_watches) else 0


def _say(text: str | None) -> None:
    if text:
        print(f"\n{text}")
