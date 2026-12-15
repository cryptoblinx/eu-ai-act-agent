"""Where things live. The agent runs from a checkout of the repository: settings in etc/, local state in var/."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LAW = "ai-act"


def law_dir(law: str = DEFAULT_LAW) -> Path:
    """etc/laws/<law>: the source list, the playbook and the exam of one law."""
    folder = ROOT / "etc" / "laws" / law
    if not folder.is_dir():
        known = sorted(p.name for p in (ROOT / "etc" / "laws").iterdir() if p.is_dir())
        raise ValueError(f"unknown law {law!r}; known: {', '.join(known)}")
    return folder


def var_dir() -> Path:
    """Downloads, the index, exam results and report drafts. Never committed."""
    return Path(os.environ.get("EU_AI_ACT_AGENT_VAR") or ROOT / "var")


def index_path(law: str = DEFAULT_LAW) -> Path:
    return var_dir() / law / "library.db"


def vectors_path(law: str = DEFAULT_LAW) -> Path:
    """The vectors of the search by meaning, next to the index. The file exists only if Ollama made them."""
    return var_dir() / law / "vectors.db"


def cache_dir(law: str = DEFAULT_LAW) -> Path:
    return var_dir() / law / "cache"
