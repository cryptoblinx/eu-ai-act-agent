"""A check of the search that needs no model: for each case of the exam, does the first search bring back the passages
a correct answer has to cite? What each case needs is written in etc/laws/<law>/retrieval.yaml.

It is stricter than the exam, where the agent can ask for more searches, and it costs nothing to run, so it is the
place to try a change to the search before paying for a full exam."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

import yaml

Search = Callable[[str, int], list[dict[str, Any]]]
FIELDS = ("path", "section", "text")


def read_needs(yaml_path: Path) -> dict[str, Any]:
    data = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8")) or {}
    cases = data.get("cases") or {}
    for case_id, needs in cases.items():
        for need in needs:
            if not need.get("what") or not need.get("any"):
                raise ValueError(f"{yaml_path}: every need of case {case_id} has a `what` and an `any`")
            for alternative in need["any"]:
                if not alternative or set(alternative) - set(FIELDS):
                    raise ValueError(f"{yaml_path}: case {case_id}, {need['what']!r}: an alternative gives path, section or text")
                for pattern in alternative.values():
                    re.compile(pattern)
    return {"limit": int(data.get("limit", 10)), "cases": {int(k): v for k, v in cases.items()}}


def meets(chunk: dict[str, Any], need: dict[str, Any]) -> bool:
    return any(all(re.search(pattern, chunk[field], re.IGNORECASE) for field, pattern in alternative.items())
               for alternative in need["any"])


def check(exam: dict[str, Any], needs: dict[str, Any], searches: dict[str, Search], everything: list[dict[str, Any]],
          max_search: int) -> list[dict[str, Any]]:
    """One row per case that has needs. For each search by name: the needs its first results did not meet.
    `absent` lists the needs no chunk of the whole library meets: a pattern to fix, or a source that is gone."""
    rows = []
    for case in exam["cases"]:
        wanted = needs["cases"].get(case["id"])
        if not wanted:
            continue
        row = {"id": case["id"], "needs": len(wanted), "absent": [n["what"] for n in wanted if not any(meets(c, n) for c in everything)], "missing": {}}
        for name, search in searches.items():
            found = search(case["question"][:max_search], needs["limit"])
            row["missing"][name] = [n["what"] for n in wanted if not any(meets(c, n) for c in found)]
        rows.append(row)
    return rows


def table(rows: list[dict[str, Any]], limit: int, detail: bool = False) -> str:
    names = list(rows[0]["missing"]) if rows else []
    width = max([len(n) for n in names] + [8])
    lines = ["case  " + "  ".join(f"{n:>{width}}" for n in names)]
    for row in rows:
        needs = {n: len(row["missing"][n]) for n in names}
        lines.append(f"{row['id']:>4}  " + "  ".join(f"{'found' if not needs[n] else f'{needs[n]} missing':>{width}}" for n in names))
        if detail:
            lines.extend(f"        {name}: missing {what}" for name in names for what in row["missing"][name])
        lines.extend(f"        not in the library: {what}" for what in row["absent"])
    lines.append("")
    passages = sum(row["needs"] for row in rows)
    for name in names:
        lines.append(f"{name}: {sum(not row['missing'][name] for row in rows)} of {len(rows)} cases with every passage in the first "
                     f"{limit} results ({passages - sum(len(row['missing'][name]) for row in rows)} of {passages} passages)")
    return "\n".join(lines)
