"""The fixed words of an answer and of a report, in English and Spanish. English is the default."""
from __future__ import annotations

from typing import Any

DEFAULT = "en"

STATES = {
    "en": {"applies_covered": "Applies and is covered", "applies_missing": "Applies and is missing",
           "unsure": "Unsure, for the lawyer", "does_not_apply": "Does not apply", "accepted_risk": "Accepted risk"},
    "es": {"applies_covered": "Aplica y está cubierto", "applies_missing": "Aplica y falta",
           "unsure": "Dudoso, para el abogado", "does_not_apply": "No aplica", "accepted_risk": "Riesgo asumido"},
}

WHO = {
    "en": {"company": "the company", "consultant": "a technical consultant", "lawyer": "the company's lawyer"},
    "es": {"company": "la empresa", "consultant": "un consultor técnico", "lawyer": "su abogado"},
}

LANGUAGE_NAME = {"en": "English", "es": "Spanish"}

TEXT = {
    "en": {
        "conclusions": "Conclusions:",
        "overlaps": "It also touches (flagged only, not analysed): ",
        "sources": "Sources:",
        "version_of": "version of {date}",
        "own_note": "your own note, not law",
        "draft": "draft in consultation, not final",
        "report_title": "EU AI Act review: {name}",
        "report_intro": "Internal draft of {today}, with the data the company gave on {date}. A person reviews and approves it before it goes anywhere.",
        "h_summary": "## 1. Summary",
        "h_systems": "## 2. AI systems, one by one",
        "table_head": "| System | Role of the company | Obligation | State | Article | Source |",
        "none": "(none)",
        "since": " (since {date})",
        "h_plan": "## 3. Plan, by priority",
        "who_can": ". It can be done by {who}.",
        "nothing_to_fix": "Nothing to fix with what the company gave.",
        "h_facts": "## 4. Data it relies on",
        "facts_intro": "What the company said ({date}):",
        "no_facts": "- (the agent listed no data: check)",
        "h_versions": "## 5. Versions of the law and the guidance used",
        "version_line": "- {name}: version of {date}",
        "no_date": "date not recorded",
        "own_note_suffix": " (your own note, not law)",
        "draft_suffix": " (draft in consultation, not final)",
        "cited": "Sources cited:",
        "h_notice": "## 6. Notice",
    },
    "es": {
        "conclusions": "Conclusiones:",
        "overlaps": "Toca además (solo se señala, no se analiza): ",
        "sources": "Fuentes:",
        "version_of": "versión del {date}",
        "own_note": "nota propia, no es ley",
        "draft": "borrador en consulta, no es definitivo",
        "report_title": "Revisión de la ley europea de IA: {name}",
        "report_intro": "Borrador interno del {today}, con los datos que dio la empresa el {date}. Una persona lo revisa y lo aprueba antes de que salga.",
        "h_summary": "## 1. Resumen",
        "h_systems": "## 2. Sistemas de IA, uno por uno",
        "table_head": "| Sistema | Papel de la empresa | Obligación | Estado | Artículo | Fuente |",
        "none": "(ninguna)",
        "since": " (desde el {date})",
        "h_plan": "## 3. Plan de corrección, por prioridad",
        "who_can": ". Lo puede hacer {who}.",
        "nothing_to_fix": "Nada que corregir con lo que dio la empresa.",
        "h_facts": "## 4. Datos en los que se apoya",
        "facts_intro": "Lo que dijo la empresa ({date}):",
        "no_facts": "- (el agente no listó datos: revisar)",
        "h_versions": "## 5. Versión de la ley y de las guías usadas",
        "version_line": "- {name}: versión del {date}",
        "no_date": "fecha no consta",
        "own_note_suffix": " (nota propia, no es ley)",
        "draft_suffix": " (borrador en consulta, no es definitivo)",
        "cited": "Fuentes citadas:",
        "h_notice": "## 6. Aviso",
    },
}


def known(lang: Any) -> str:
    """A language the agent has fixed words for; anything else falls back to English."""
    return lang if isinstance(lang, str) and lang in TEXT else DEFAULT
