"""The draft of a company's review report, in six parts:

  1. Summary: which AI the company uses, what is missing and what is most urgent.
  2. Table per system: system, role of the company, obligation, state, article and source.
  3. Plan by priority (already in force, 2027, 2028), with who can do each step.
  4. Data it relies on: what the company said, with its date.
  5. Versions of the law and the guidance used, with their dates.
  6. The fixed notice: technical review, not legal advice.

It is a draft for a person to review and approve. The agent never sends anything.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from datetime import date
from typing import Any

from eu_ai_act_agent import labels
from eu_ai_act_agent.model import InvalidOutput, Llm
from eu_ai_act_agent.reviewer import (MAX_COMPANY_DATA, MAX_SEARCH, TOKENS_REPORT, WHO, Context, Search, article_backed, as_list, as_texts,
                                      call_validated, catalogue, check_state, cite, for_model, key_of, merge, no_personal_data, source_line,
                                      unique)

ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

Pinned = Callable[[list[dict[str, str]]], list[dict[str, Any]]]   # pins → the chunks they name

REPORT_FORMAT = """

You prepare the draft of a company's review report from the data it gave (a summary and call notes) and from the
chunks, which come grouped by the steps. Go through the steps for each AI system the company uses. Write in {language}.
- "summary": one page for the company: which AI it uses, what is missing and what is most urgent.
- "systems": one per tool or system, with the role of the company ({roles}) and its obligations, each with article,
  state, the date from which it applies (YYYY-MM-DD, the one in the chunks; empty if not recorded) and sources.
  Keep each obligation to two or three sentences. List what applies, what is unsure, and a "does_not_apply" only when
  the company would otherwise expect the duty to be its own; do not repeat the same scope finding for every system.
- "plan": the steps to fix what is missing or unsure, with priority ({priorities}), who can do it ("company",
  "consultant" or "lawyer") and its article.
- "facts": each piece of the company's data you rely on, as the company gave it.
- "overlaps": other laws the case touches, flagged only.
Cite a chunk by its number "i". Return only JSON: {{"summary": "", "systems": [{{"system": "", "role": "", "obligations": [{{"obligation": "", "article": "", "state": "", "since": "", "sources": [{{"i": 0}}]}}]}}], "plan": [{{"step": "", "priority": "", "who": "", "article": ""}}], "facts": [""], "overlaps": [""], "sources": [{{"i": 0}}]}}"""


def system_prompt(ctx: Context, lang: str) -> str:
    quoted = lambda keys: ", ".join(f'"{k}"' for k in keys)   # noqa: E731
    return ctx.playbook["rules"].rstrip() + REPORT_FORMAT.format(
        language=labels.LANGUAGE_NAME[lang], roles=quoted(ctx.playbook["roles"]), priorities=quoted(ctx.playbook["priorities"]))


def retrieve(ctx: Context, search: Search, company_data: str, pinned: Pinned | None = None,
             lang: str = labels.DEFAULT) -> dict[int, list[dict[str, Any]]]:
    """The chunks of each step and, as step 0, the ones found with the company's data. A step gets the articles the
    playbook names for it, in the language of the report, and then what its search finds."""
    by_step = {0: search(" ".join(company_data.split())[:MAX_SEARCH], ctx.playbook["chunks"]["question"])}
    regulation = f"{ctx.playbook.get('regulation_path', 'law/regulation/')}{lang}/"
    for step in ctx.playbook["steps"]:
        titles = (step.get("articles") or {}).get(lang) or []
        articles = pinned([{"path": regulation, "section": title} for title in titles]) if pinned and titles else []
        by_step[int(step["step"])] = merge(articles, search(step["search"][:MAX_SEARCH], ctx.playbook["chunks"]["step"]))
    return by_step


def validate(data: dict[str, Any], chunks: list[dict[str, Any]], risks: list[dict[str, Any]], playbook: dict[str, Any]) -> dict[str, Any]:
    known = catalogue(chunks)
    roles, priorities = playbook["roles"], playbook["priorities"]
    summary = str(data.get("summary", "")).strip()
    if not summary:
        raise InvalidOutput("the summary is missing")
    systems = []
    for s_i, s in enumerate(as_list(data.get("systems"), '"systems"'), 1):
        if not isinstance(s, dict) or not str(s.get("system", "")).strip():
            raise InvalidOutput(f"system {s_i} has no name")
        if not isinstance(s.get("role"), str) or s["role"] not in roles:
            raise InvalidOutput(f"system {s_i}: unknown role {s.get('role')!r}; valid: {', '.join(roles)}")
        obligations = []
        for o_i, o in enumerate(as_list(s.get("obligations"), f"the obligations of system {s_i}"), 1):
            where = f"system {s_i}, obligation {o_i}"
            if not isinstance(o, dict) or not str(o.get("obligation", "")).strip():
                raise InvalidOutput(f"{where} is empty")
            sources = cite(o.get("sources"), known, where)
            if not sources:
                raise InvalidOutput(f"{where}: no source")
            article_backed(str(o.get("article", "")), sources, known, where)
            since = str(o.get("since") or "").strip()
            if since and not ISO_DATE.fullmatch(since):
                raise InvalidOutput(f"{where}: \"since\" is a date as YYYY-MM-DD or empty, got {since!r}")
            obligations.append({"obligation": str(o["obligation"]).strip(), "article": str(o.get("article", "")).strip(),
                                "state": check_state(o.get("state"), risks, where), "since": since,
                                "sources": sources})
        systems.append({"system": str(s["system"]).strip(), "role": s["role"], "obligations": obligations})
    if not systems:
        raise InvalidOutput("the report has no system")
    plan = []
    for p_i, p in enumerate(as_list(data.get("plan"), '"plan"'), 1):
        if not isinstance(p, dict) or not str(p.get("step", "")).strip():
            raise InvalidOutput(f"step {p_i} of the plan is empty")
        if str(p.get("priority")) not in priorities or p.get("who") not in WHO:
            raise InvalidOutput(f"step {p_i} of the plan: unknown priority {p.get('priority')!r} or who {p.get('who')!r}")
        plan.append({"step": str(p["step"]).strip(), "priority": str(p["priority"]), "who": p["who"], "article": str(p.get("article", "")).strip()})
    sources = unique(cite(data.get("sources") or [], known, "report") + [s for system in systems for o in system["obligations"] for s in o["sources"]])
    return {"summary": summary, "systems": systems, "plan": plan, "sources": sources,
            "facts": as_texts(data.get("facts"), '"facts"'), "overlaps": as_texts(data.get("overlaps"), '"overlaps"')}


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "/")


def markdown(v: dict[str, Any], name: str, data_date: str, today: str, ctx: Context, lang: str) -> str:
    t, states = labels.TEXT[lang], labels.STATES[lang]
    roles, priorities = ctx.playbook["roles"], ctx.playbook["priorities"]
    lines = [f"# {t['report_title'].format(name=name)}", "", t["report_intro"].format(today=today, date=data_date), "",
             t["h_summary"], "", v["summary"], "", t["h_systems"], "", t["table_head"], "|---|---|---|---|---|---|"]
    for s in v["systems"]:
        role = roles[s["role"]][lang]
        if not s["obligations"]:
            lines.append(f"| {_cell(s['system'])} | {role} | {t['none']} | | | |")
        for o in s["obligations"]:
            source = "; ".join(f"{f['name'] or f['path']}, {f['section']}" for f in o["sources"])
            since = t["since"].format(date=o["since"]) if o["since"] else ""
            lines.append(f"| {_cell(s['system'])} | {role} | {_cell(o['obligation'])}{since} | {states[o['state']]} | "
                         f"{_cell(o['article'])} | {_cell(source)} |")
    lines += ["", t["h_plan"], ""]
    for priority, title in priorities.items():
        steps = [p for p in v["plan"] if p["priority"] == str(priority)]
        if steps:
            lines += [f"### {title[lang]}", ""]
            lines += [f"- {p['step']}" + (f" ({p['article']})" if p["article"] else "") + t["who_can"].format(who=labels.WHO[lang][p["who"]])
                      for p in steps]
            lines.append("")
    if not v["plan"]:
        lines += [t["nothing_to_fix"], ""]
    if v["overlaps"]:
        lines += [t["overlaps"] + "; ".join(v["overlaps"]), ""]
    lines += [t["h_facts"], "", t["facts_intro"].format(date=data_date), ""]
    lines += [f"- {d}" for d in v["facts"]] or [t["no_facts"]]
    versions = sorted({(f["name"] or f["path"], f["version_date"], f["level"]) for f in v["sources"]})
    lines += ["", t["h_versions"], ""]
    lines += [t["version_line"].format(name=n, date=d or t["no_date"]) + (t["own_note_suffix"] if level == "own-note" else t["draft_suffix"] if level == "draft" else "")
              for n, d, level in versions]
    lines += ["", t["cited"]] + [f"- {source_line(f, lang)}" for f in v["sources"]]
    lines += ["", t["h_notice"], ""]
    if any(f.get("consolidated") is False for f in v["sources"]):
        lines += [ctx.text("not_consolidated", lang), ""]
    lines.append(ctx.text("notice", lang))
    return "\n".join(lines) + "\n"


def counts(v: dict[str, Any]) -> dict[str, Any]:
    """How many systems, obligations per state and plan steps per priority."""
    obligations = [o for s in v["systems"] for o in s["obligations"]]
    return {"systems": len(v["systems"]), "states": dict(Counter(o["state"] for o in obligations)),
            "plan": dict(Counter(p["priority"] for p in v["plan"])), "sources": len(v["sources"])}


def draft(ctx: Context, llm: Llm, search: Search, company_data: str, name: str, data_date: str, org: str | None = None,
          lang: str = labels.DEFAULT, pinned: Pinned | None = None) -> tuple[str, dict[str, Any]]:
    """(the report in markdown, its counts). Company data with personal data in it never reaches the search or the model."""
    no_personal_data(company_data)
    if len(company_data) > MAX_COMPANY_DATA:
        raise ValueError(f"the data is {len(company_data)} characters long and the limit is {MAX_COMPANY_DATA}: summarise it")
    lang = labels.known(lang)
    risks = ctx.risks(org)
    by_step = retrieve(ctx, search, company_data, pinned, lang)
    chunks = merge(*by_step.values())
    names = {int(s["step"]): s["name"]["en"] for s in ctx.playbook["steps"]}
    position = {(key_of(c), c["text"]): i for i, c in enumerate(chunks)}
    user = {"today": date.today().isoformat(), "company": name, "date_of_the_data": data_date, "company_data": company_data,
            "accepted_risks": risks,
            "chunks": for_model(chunks),
            "chunks_by_step": {("company data" if n == 0 else f"{n}. {names[n]}"): sorted({position[(key_of(c), c["text"])] for c in found})
                               for n, found in by_step.items()}}
    data = call_validated(llm, system_prompt(ctx, lang), user, TOKENS_REPORT,
                          lambda d: validate(d, chunks, risks, ctx.playbook), ctx.playbook)
    return markdown(data, name, data_date, date.today().isoformat(), ctx, lang), counts(data)
