"""Ask the agent a question and get an answer with citations from the library.

It always reasons in the steps of the playbook and leaves each conclusion in a state (applies and is covered, applies
and is missing, unsure for the lawyer, does not apply, accepted risk). It never says "compliant": if the model writes
it, the answer goes back once with the reason and, if it insists, the answer is rejected. It only cites chunks it
received, and an article it names has to appear in the chunk it cites for it.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from eu_ai_act_agent import labels
from eu_ai_act_agent.model import InvalidOutput, Llm, read_json
from eu_ai_act_agent.paths import DEFAULT_LAW, ROOT, law_dir

STATES = ("applies_covered", "applies_missing", "unsure", "does_not_apply", "accepted_risk")
WHO = ("company", "consultant", "lawyer")
# Current models reason inside max_tokens, and requests are streamed, so the limit is generous: with 8,000 a third of
# the answers of the first exam run were cut mid-JSON. You pay for what is written, not for the limit.
TOKENS_ASK, TOKENS_REPORT = 32000, 64000
MAX_SEARCH = 480                           # characters of a question that go into one search
MAX_COMPANY_DATA = 40000
# Personal data: the agent only needs data about the company and its tools. Email, phone (Spanish or international),
# Spanish DNI/NIE with or without dashes, and IBAN. A false positive (the user rewords) is better than a person's data
# travelling to a model.
PERSONAL_DATA = re.compile(
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}"                           # email
    r"|(?<![\w/])\+\d{1,3}[\s.-]?\(?\d{1,4}\)?(?:[\s.-]?\d{2,4}){2,4}"      # international phone: +971 50 123 4567
    r"|(?<![\d/])[6789]\d{2}[\s.]?\d{3}[\s.]?\d{3}(?![\d/])"                # Spanish mobile or landline
    r"|\b[XYZxyz]?[\s-]?\d{7,8}[\s-]?[A-Za-z]\b"                            # DNI / NIE
    r"|\b[A-Z]{2}\d{2}(?:[\s]?[A-Z0-9]{4}){3,7}\b")                         # IBAN
ARTICLE_WORD = r"(?:art(?:ículo|iculo|icle)s?|arts?)\b\.?"     # article, Articles, artículo, art., arts.
ANNEX_CITED = re.compile(r"\b(?:anexo|annex)\s+([IVXL]+)\b", re.IGNORECASE)
# What is not an article number inside a citation: "(1)", the ".4" of "50.4", and whole lists such as "points 3 and 4",
# "apartados 4 y 5" or "recital 12". Each is replaced by a break, so the list of articles stops there.
LIST_JOIN = r"\s*(?:,|;|/|&|\by\b|\be\b|\bo\b|\band\b|\bor\b)\s*"
NOT_AN_ARTICLE = re.compile(r"\(\s*[0-9ivxlca-z]{1,4}\s*\)|(?<=\d)\.\d+|\b(?:puntos?|points?|apartados?|(?:sub)?paragraphs?|p[áa]rrafos?|letras?|letters?"
                            r"|considerandos?|recitals?|secci[óo]n(?:es)?|sections?|n[úu]meros?|numbers?)\s+\d+(?:" + LIST_JOIN + r"\d+)*",
                            re.IGNORECASE)
# An article word and the numbers that follow it as a list: "Articles 50 and 99", "arts. 53, 54 y 55", "art. 4".
ARTICLE_LIST = re.compile(rf"\b{ARTICLE_WORD}\s*(\d{{1,3}}(?!\d)(?:{LIST_JOIN}\d{{1,3}}(?![\d/-]))*)", re.IGNORECASE)

Search = Callable[[str, int], list[dict[str, Any]]]   # (question, limit) → chunks: path, section, text, meta

ASK_FORMAT = """

Answer the question in its own language and set "lang" to "es" if you answered in Spanish, otherwise "en". If the
question is general (not about one company), conclusions are optional: the answer with its citations is enough. If the
chunks are not enough, set "covered" to false and say what is missing.
{search}
Cite a chunk by its number "i". Return only JSON: {"answer": "", "conclusions": [{"text": "", "article": "", "state": "", "sources": [{"i": 0}]}], "overlaps": [""], "sources": [{"i": 0}], "covered": true, "lang": "en"}"""

MAY_SEARCH = ("If the chunks lack something the library surely has (another article, the guideline on a topic), instead of "
              "answering you may ask for up to {n} more searches, once: return only {{\"need\": [\"short search\"]}}. "
              "A search finds the chunks that share words with it, in English or Spanish. Write it with the words the law "
              "and the guidance use (the article number, the kind of tool, the obligation), and add the English terms "
              "when the guidance may exist only in English.")
MAY_NOT_SEARCH = "You can no longer ask for more searches: answer with what you have."


@dataclass(frozen=True)
class Answer:
    text: str
    sources: list[dict[str, Any]]
    covered: bool
    states: dict[str, int]


@dataclass(frozen=True)
class Context:
    """The playbook of one law, and the accepted risks of the user's own organisations if they keep that file."""
    playbook: dict[str, Any]
    accepted_risks: dict[str, Any]

    @classmethod
    def load(cls, law: str = DEFAULT_LAW, risks_file: Path | None = None) -> "Context":
        playbook = yaml.safe_load((law_dir(law) / "playbook.yaml").read_text(encoding="utf-8"))
        risks_file = risks_file or ROOT / "etc" / "accepted-risks.yaml"
        risks = yaml.safe_load(risks_file.read_text(encoding="utf-8")) if risks_file.is_file() else {}
        return cls(playbook, risks or {})

    def risks(self, org: str | None) -> list[dict[str, Any]]:
        if not org:
            return []
        if org not in self.accepted_risks:
            raise ValueError(f"no accepted risks recorded for {org!r} in etc/accepted-risks.yaml; "
                             f"known: {', '.join(self.accepted_risks) or 'none'}")
        return list(self.accepted_risks[org])

    def text(self, key: str, lang: str) -> str:
        return str(self.playbook["texts"][labels.known(lang)][key]).strip()

    def system_ask(self, may_search: bool) -> str:
        n = int(self.playbook["max_extra_searches"])
        return self.playbook["rules"].rstrip() + ASK_FORMAT.replace("{search}", MAY_SEARCH.format(n=n) if may_search else MAY_NOT_SEARCH)


# --- chunks and sources --------------------------------------------------------------------------------------------

def key_of(item: dict[str, Any]) -> tuple[str, str]:
    return (str(item.get("path", "")), str(item.get("section", "")))


def merge(*lists: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Several search results as one list, each chunk once."""
    seen, out = set(), []
    for chunk in (c for one in lists for c in one):
        fingerprint = (*key_of(chunk), hashlib.sha256(str(chunk.get("text", "")).encode("utf-8")).hexdigest())
        if fingerprint not in seen:
            seen.add(fingerprint)
            out.append(chunk)
    return out


def for_model(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"i": i, "path": c["path"], "section": c["section"], "level": c["meta"].get("level"), "lang": c["meta"].get("lang"),
             "version_date": c["meta"].get("version_date"), "note": c["meta"].get("note"), "text": c["text"]}
            for i, c in enumerate(chunks)]


def catalogue(chunks: list[dict[str, Any]]) -> dict[Any, dict[str, Any]]:
    """The chunks the model received, findable by their number (as sent in "i") and by (path, section)."""
    return {**{key_of(c): c for c in chunks}, **dict(enumerate(chunks))}


def _cited_chunk(citation: Any, known: dict[Any, dict[str, Any]]) -> dict[str, Any] | None:
    """The chunk a citation points at. By number is the normal way: copying a long section title letter by letter is
    where a model slips. The (path, section) pair is still accepted when it is exact."""
    number = citation.get("i") if isinstance(citation, dict) else citation
    if isinstance(number, int) and not isinstance(number, bool) and number in known:
        return known[number]
    if isinstance(citation, dict) and "path" in citation and key_of(citation) in known:
        return known[key_of(citation)]
    return None


def cite(citations: Any, known: dict[Any, dict[str, Any]], where: str) -> list[dict[str, Any]]:
    """The cited sources with their name, URL and version date. A citation that is not among the chunks is rejected."""
    if not isinstance(citations, list):
        raise InvalidOutput(f"{where}: sources go in a list")
    sources = []
    for c in citations:
        chunk = _cited_chunk(c, known)
        if chunk is None:
            raise InvalidOutput(f"{where}: cited source is not among the chunks: {c}. Cite a chunk by its number \"i\"")
        meta = chunk["meta"]
        sources.append({"path": chunk["path"], "section": chunk["section"], "name": meta.get("name", ""), "url": meta.get("url", ""),
                        "version_date": meta.get("version_date", ""), "level": meta.get("level", ""),
                        "consolidated": meta.get("consolidated")})
    return sources


def unique(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return list({(s["path"], s["section"]): s for s in sources}.values())


def forbidden(text: str, playbook: dict[str, Any]) -> list[str]:
    """The forbidden expressions that appear in a text."""
    return [p for p in playbook["forbidden_expressions"] if re.search(p, text, re.IGNORECASE)]


def _strings(value: Any) -> list[str]:
    """Every string of an already decoded output: a JSON escape (\\u0063ompliant) cannot hide a forbidden word."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def as_list(value: Any, where: str) -> list[Any]:
    """A list field of the model's output; a missing one is empty. A number or a string where a list belongs is
    rejected, so it goes back to the model with the reason."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise InvalidOutput(f"{where} must be a list")
    return value


def as_texts(value: Any, where: str) -> list[str]:
    return [str(x).strip() for x in as_list(value, where) if str(x).strip()]


def articles_named(article: str) -> list[str]:
    """The article numbers a text names, each once: "art. 50(1)" → 50, "Articles 50 and 99" → 50 and 99,
    "art. 3, points 3 and 4" → 3, "art. 99, apartados 4 y 5" → 99. Only numbers attached to an article word count."""
    bare = NOT_AN_ARTICLE.sub(" | ", article)
    numbers = [n for found in ARTICLE_LIST.findall(bare) for n in re.findall(r"\d{1,3}", found)]
    return list(dict.fromkeys(numbers))


def article_backed(article: str, sources: list[dict[str, Any]], known: dict[tuple[str, str], dict[str, Any]], where: str) -> None:
    """Each article or annex a conclusion names has to appear in the section or the text of one of its sources: citing
    the Art. 50 chunk and writing "Art. 99" does not pass."""
    # The name of the source counts too: "AI Literacy, Questions and Answers (Article 4)" is about Article 4 throughout.
    text = " ".join(f"{c['meta'].get('name', '')} {c['section']} {c['text']}" for c in (known[(s["path"], s["section"])] for s in sources))
    carried = set(articles_named(text))
    for number in articles_named(article):
        if number not in carried:
            raise InvalidOutput(f"{where}: it says article {number} (in {article!r}) and none of the sources it cites names that "
                                "article: cite the chunk that carries it, or drop it from the citation")
    for annex in ANNEX_CITED.findall(article):
        if not re.search(rf"\b(?:anexo|annex)\s+{annex}\b", text, re.IGNORECASE):
            raise InvalidOutput(f"{where}: it says annex {annex} and none of its sources carries it")


def check_state(value: Any, risks: list[dict[str, Any]], where: str) -> str:
    if value not in STATES:
        raise InvalidOutput(f"{where}: unknown state {value!r}; valid: {', '.join(STATES)}")
    if value == "accepted_risk" and not risks:
        raise InvalidOutput(f"{where}: \"accepted risk\" with no accepted risks given for this organisation")
    return value


def source_line(s: dict[str, Any], lang: str) -> str:
    t = labels.TEXT[labels.known(lang)]
    parts = [s["name"] or s["path"], s["section"]]
    if s["version_date"]:
        parts.append(t["version_of"].format(date=s["version_date"]))
    if s["level"] == "own-note":
        parts.append(t["own_note"])
    if s["level"] == "draft":
        parts.append(t["draft"])
    if s["url"]:
        parts.append(s["url"])
    return " · ".join(p for p in parts if p)


def footer(sources: list[dict[str, Any]], ctx: Context, lang: str) -> list[str]:
    lines = []
    if any(s.get("consolidated") is False for s in sources):
        lines += ["", ctx.text("not_consolidated", lang)]
    return lines + ["", "---", "", ctx.text("notice", lang)]


# --- ask -----------------------------------------------------------------------------------------------------------

def _validate_answer(data: dict[str, Any], chunks: list[dict[str, Any]], risks: list[dict[str, Any]]) -> dict[str, Any]:
    answer = data.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        raise InvalidOutput("empty answer")
    known = catalogue(chunks)
    conclusions = []
    for n, c in enumerate(as_list(data.get("conclusions"), '"conclusions"'), 1):
        where = f"conclusion {n}"
        if not isinstance(c, dict) or not str(c.get("text", "")).strip():
            raise InvalidOutput(f"{where} is empty")
        sources = cite(c.get("sources"), known, where)
        if not sources:
            raise InvalidOutput(f"{where}: no source")
        article_backed(str(c.get("article", "")), sources, known, where)
        conclusions.append({"text": str(c["text"]).strip(), "article": str(c.get("article", "")).strip(),
                            "state": check_state(c.get("state"), risks, where), "sources": sources})
    sources = unique(cite(data.get("sources") or [], known, "answer") + [s for c in conclusions for s in c["sources"]])
    covered = data.get("covered", True)
    if not isinstance(covered, bool):      # the string "false" would otherwise count as covered
        raise InvalidOutput('"covered" must be true or false')
    if covered and not sources:
        raise InvalidOutput("an answer that says it covers the question has to cite at least one source")
    return {"answer": answer.strip(), "conclusions": conclusions, "sources": sources, "covered": covered,
            "overlaps": as_texts(data.get("overlaps"), '"overlaps"'), "lang": labels.known(data.get("lang"))}


def _answer_text(v: dict[str, Any], ctx: Context) -> str:
    lang = v["lang"]
    t = labels.TEXT[lang]
    lines = [v["answer"]]
    if v["conclusions"]:
        lines += ["", t["conclusions"]]
        lines += [f"- [{labels.STATES[lang][c['state']]}] {c['text']}" + (f" ({c['article']})" if c["article"] else "") for c in v["conclusions"]]
    if v["overlaps"]:
        lines += ["", t["overlaps"] + "; ".join(v["overlaps"])]
    if not v["covered"]:
        lines += ["", ctx.text("not_covered", lang)]
    if v["sources"]:
        lines += ["", t["sources"]] + [f"- {source_line(s, lang)}" for s in v["sources"]]
    return "\n".join(lines + footer(v["sources"], ctx, lang)) + "\n"


def validate_text(text: str, validate: Callable[[dict[str, Any]], dict[str, Any]], playbook: dict[str, Any]) -> dict[str, Any]:
    """JSON, with no forbidden expressions (checked on the decoded strings) and with citations that exist."""
    data = read_json(text)
    bad = forbidden("\n".join(_strings(data)), playbook)
    if bad:
        raise InvalidOutput(f"it uses forbidden expressions ({', '.join(bad)}): say which obligation applies and in what state")
    try:
        return validate(data)
    except (TypeError, AttributeError, KeyError) as exc:   # a shape no check foresaw: back to the model, never a crash
        raise InvalidOutput(f"the JSON does not have the expected shape ({type(exc).__name__}: {exc})") from exc


def call_validated(llm: Llm, system: str, user: dict[str, Any], tokens: int, validate: Callable[[dict[str, Any]], dict[str, Any]],
                   playbook: dict[str, Any], reason: str | None = None, attempts: int = 2) -> dict[str, Any]:
    """Call and validate; if it fails (invented citation, forbidden word, odd state) it goes back with the reason."""
    for _ in range(attempts):
        body = user if reason is None else {**user, "your_previous_answer_was_rejected_because": reason}
        text = llm(system, json.dumps(body, ensure_ascii=False), tokens)
        try:
            return validate_text(text, validate, playbook)
        except InvalidOutput as exc:
            reason = str(exc)
    raise InvalidOutput(f"the agent did not give a valid answer: {reason}")


def _requested(text: str, n: int) -> list[str]:
    """The searches the agent asks for in its first turn ({"need": [...]}); empty if it answered directly."""
    try:
        data = read_json(text)
    except InvalidOutput:
        return []
    need = data.get("need")
    return [str(s).strip()[:MAX_SEARCH] for s in (need if isinstance(need, list) else []) if str(s).strip()][:n]


def no_personal_data(text: str) -> None:
    """Questions and company data cannot carry emails, phone numbers or ID numbers: only the company and its tools."""
    if PERSONAL_DATA.search(text):
        raise ValueError("the text carries an email, a phone number or an ID number: remove it and ask again "
                         "(the agent only needs data about the company and its tools, never about people)")


def ask(ctx: Context, llm: Llm, search: Search, question: str, org: str | None = None) -> Answer:
    """Search, let the agent ask for up to N more searches once, and answer citing only what it received.
    At most three model calls: the first, and if it asked for searches or was rejected, two more attempts."""
    no_personal_data(question)   # the question travels to the search and to the model
    pb, risks = ctx.playbook, ctx.risks(org)
    chunks = search(question[:MAX_SEARCH], pb["chunks"]["question"])
    # The model does not know what day it is: without the date it cannot say whether a deadline has already passed.
    user = {"today": date.today().isoformat(), "question": question, "accepted_risks": risks, "chunks": for_model(chunks)}
    first = llm(ctx.system_ask(may_search=True), json.dumps(user, ensure_ascii=False), TOKENS_ASK)
    requested, reason = _requested(first, int(pb["max_extra_searches"])), None
    if requested:
        chunks = merge(chunks, *(search(q, pb["chunks"]["extra"]) for q in requested))
        user = {**user, "chunks": for_model(chunks)}
        data = None
    else:
        try:
            data = validate_text(first, lambda d: _validate_answer(d, chunks, risks), pb)
        except InvalidOutput as exc:
            data, reason = None, str(exc)
    if data is None:
        data = call_validated(llm, ctx.system_ask(may_search=False), user, TOKENS_ASK,
                              lambda d: _validate_answer(d, chunks, risks), pb, reason)
    states = dict(Counter(c["state"] for c in data["conclusions"]))
    return Answer(_answer_text(data, ctx), data["sources"], data["covered"], states)
