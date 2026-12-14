"""The report draft: its six parts, the steps it searches, and what it rejects."""
from __future__ import annotations

import pytest
from conftest import CHUNKS, FakeLlm, cite

from eu_ai_act_agent import report as rp
from eu_ai_act_agent import reviewer as rv
from eu_ai_act_agent.model import InvalidOutput

REPORT = {
    "summary": "Usa dos sistemas; le falta el aviso del bot.",
    "systems": [{"system": "Bot de WhatsApp del proveedor X", "role": "deployer", "obligations": [
        {"obligation": "Avisar de que se habla con una IA", "article": "art. 50(1)", "state": "applies_missing", "since": "2026-08-02",
         "sources": [cite(CHUNKS[0])]},
        {"obligation": "Formación del personal", "article": "art. 4", "state": "applies_covered", "since": "", "sources": [cite(CHUNKS[1])]}]},
        {"system": "Hoja de cálculo con reglas fijas", "role": "not_an_ai_system", "obligations": []}],
    "plan": [{"step": "Pedir al proveedor el aviso de IA en el bot", "priority": "in_force", "who": "company", "article": "art. 50(1)"},
             {"step": "Revisar si algún uso entra en el anexo III", "priority": "2027", "who": "lawyer", "article": "anexo III"}],
    "facts": ["Usa un bot de WhatsApp contratado a un proveedor (llamada)"],
    "overlaps": ["RGPD"],
    "sources": [],
}


class SearchEveryStep:
    def __init__(self):
        self.calls = []

    def __call__(self, question, limit):
        self.calls.append((question, limit))
        return list(CHUNKS)


def test_the_spanish_report_has_its_six_parts_and_searches_the_eight_steps(ctx):
    search, llm = SearchEveryStep(), FakeLlm(REPORT)

    text, counts = rp.draft(ctx, llm, search, "Clínica dental, bot de WhatsApp de un proveedor.", "Clínica Prueba", "2026-12-10", lang="es")

    for part in ("## 1. Resumen", "## 2. Sistemas de IA", "## 3. Plan de corrección", "## 4. Datos en los que se apoya",
                 "## 5. Versión de la ley y de las guías usadas", "## 6. Aviso"):
        assert part in text
    assert text.rstrip().endswith(ctx.text("notice", "es"))
    assert "| Bot de WhatsApp del proveedor X | Responsable del despliegue | Avisar de que se habla con una IA (desde el 2026-08-02) | Aplica y falta |" in text
    assert "No es sistema de IA" in text and "### Ya en vigor" in text and "### Llega en 2027" in text
    assert "Lo puede hacer la empresa." in text and "Lo puede hacer su abogado." in text
    assert "versión del 2026-07-27" in text and "(2026-12-10)" in text
    assert len(search.calls) == 9                                    # the company data plus the eight steps
    assert llm.calls[0]["max_tokens"] == rv.TOKENS_REPORT
    assert set(llm.calls[0]["user"]["chunks_by_step"]) >= {"company data", "1. Is there an AI system?", "8. Overlaps with other laws"}
    assert "Write in Spanish" in llm.calls[0]["system"]
    assert llm.calls[0]["user"]["today"] == __import__("datetime").date.today().isoformat()
    assert counts == {"systems": 2, "states": {"applies_missing": 1, "applies_covered": 1}, "plan": {"in_force": 1, "2027": 1}, "sources": 2}


def test_the_report_is_in_english_by_default(ctx):
    llm = FakeLlm(REPORT)

    text, _ = rp.draft(ctx, llm, SearchEveryStep(), "Dental clinic with a WhatsApp bot.", "Test Clinic", "2026-12-10")

    for part in ("# EU AI Act review: Test Clinic", "## 1. Summary", "## 2. AI systems, one by one", "## 3. Plan, by priority",
                 "## 4. Data it relies on", "## 5. Versions of the law and the guidance used", "## 6. Notice"):
        assert part in text
    assert "| Deployer |" in text and "| Applies and is missing |" in text and "Not an AI system" in text
    assert "### Already in force" in text and "It can be done by the company's lawyer." in text
    assert text.rstrip().endswith("Technical review, not legal advice. A lawyer validates the conclusions.")
    assert "Write in English" in llm.calls[0]["system"]


def test_the_system_prompt_lists_the_roles_and_priorities_of_the_playbook(ctx):
    system = rp.system_prompt(ctx, "en")

    for key in (*ctx.playbook["roles"], *ctx.playbook["priorities"]):
        assert f'"{key}"' in system


@pytest.mark.parametrize("change", [
    {"systems": [{**REPORT["systems"][0], "role": "user"}]},
    {"plan": [{**REPORT["plan"][0], "priority": "soon"}]},
    {"plan": [{**REPORT["plan"][0], "who": "nobody"}]},
    {"summary": ""},
    {"systems": []},
])
def test_the_report_rejects_what_does_not_fit(ctx, change):
    bad = {**REPORT, **change}

    with pytest.raises(InvalidOutput):
        rp.draft(ctx, FakeLlm(bad, bad), SearchEveryStep(), "datos", "E", "2026-12-10")


@pytest.mark.parametrize("change", [
    {"systems": 5}, {"systems": [{**REPORT["systems"][0], "obligations": 5}]}, {"systems": [{**REPORT["systems"][0], "role": ["deployer"]}]},
    {"plan": "none"}, {"facts": "one fact"}, {"overlaps": 3},
    {"systems": [{**REPORT["systems"][0], "obligations": [{**REPORT["systems"][0]["obligations"][0], "since": "August 2026 | soon"}]}]}])
def test_a_report_field_of_the_wrong_type_goes_back_to_the_model_and_never_crashes(ctx, change):
    llm = FakeLlm({**REPORT, **change}, REPORT)

    text, _ = rp.draft(ctx, llm, SearchEveryStep(), "datos", "E", "2026-12-10")

    assert "## 1. Summary" in text and len(llm.calls) == 2


def test_each_step_always_receives_its_articles_in_the_language_of_the_report(ctx):
    asked = []

    def pinned(pins):
        asked.append(pins)
        return [{"path": p["path"] + "reglamento", "section": p["section"] + " (texto)", "text": "…", "meta": {"name": "Reglamento", "level": "law"}} for p in pins]

    llm = FakeLlm(REPORT)
    rp.draft(ctx, llm, SearchEveryStep(), "datos", "E", "2026-12-10", lang="es", pinned=pinned)

    assert all(pin["path"] == "law/regulation/es/" for pins in asked for pin in pins)
    titles = [pin["section"] for pins in asked for pin in pins]
    for needed in ("Artículo 3. Definiciones / punto 1:", "Artículo 2.", "Artículo 25.", "Artículo 5.", "Artículo 6.", "Anexo III.",
                   "Artículo 26.", "Artículo 50.", "Artículo 4."):
        assert needed in titles
    sent = {c["section"] for c in llm.calls[0]["user"]["chunks"]}
    assert "Anexo III. (texto)" in sent and "Artículo 5. (texto)" in sent
    by_step = llm.calls[0]["user"]["chunks_by_step"]
    numbers = {c["section"]: c["i"] for c in llm.calls[0]["user"]["chunks"]}
    assert numbers["Anexo III. (texto)"] in by_step["5. Is it high risk?"]


def test_an_english_report_pins_the_english_articles(ctx):
    asked = []
    rp.draft(ctx, FakeLlm(REPORT), SearchEveryStep(), "data", "E", "2026-12-10", pinned=lambda pins: asked.append(pins) or [])

    assert {pin["path"] for pins in asked for pin in pins} == {"law/regulation/en/"}
    assert "Annex III." in [pin["section"] for pins in asked for pin in pins]


def test_the_model_is_told_to_keep_chunk_numbers_out_of_the_text(ctx):
    assert "Never write them in a text the reader sees" in rp.system_prompt(ctx, "en")


def test_the_report_cites_by_number_too(ctx):
    numbered = {**REPORT, "systems": [{"system": "Bot", "role": "deployer", "obligations": [
        {"obligation": "Avisar", "article": "art. 50(1)", "state": "applies_missing", "since": "", "sources": [{"i": 0}]}]}], "sources": [{"i": 2}]}
    llm = FakeLlm(numbered)

    text, counts = rp.draft(ctx, llm, SearchEveryStep(), "datos", "E", "2026-12-10")

    assert "Artículo 50. Obligaciones de transparencia" in text and "Guidelines on the AI system definition" in text
    assert counts["sources"] == 2 and 'Cite a chunk by its number "i"' in llm.calls[0]["system"]


def test_the_report_does_not_say_compliant_either(ctx):
    bad = {**REPORT, "summary": "La clínica es compliant salvo el aviso."}

    text, _ = rp.draft(ctx, FakeLlm(bad, REPORT), SearchEveryStep(), "datos", "E", "2026-12-10")

    assert "compliant" not in text.lower()


def test_company_data_with_personal_data_calls_nobody(ctx):
    llm, search = FakeLlm(), SearchEveryStep()

    with pytest.raises(ValueError, match="never about people"):
        rp.draft(ctx, llm, search, "Contacto: ana@clinica.es", "E", "2026-12-10")

    assert llm.calls == [] and search.calls == []


def test_company_data_over_the_limit_is_refused(ctx):
    with pytest.raises(ValueError, match="summarise it"):
        rp.draft(ctx, FakeLlm(), SearchEveryStep(), "a " * rv.MAX_COMPANY_DATA, "E", "2026-12-10")


def test_a_pipe_in_a_cell_does_not_break_the_table(ctx):
    piped = {**REPORT, "systems": [{**REPORT["systems"][0], "system": "Bot | chat"}]}

    text, _ = rp.draft(ctx, FakeLlm(piped), SearchEveryStep(), "datos", "E", "2026-12-10")

    assert "| Bot / chat |" in text


@pytest.mark.parametrize("name", ["clinic-notes.md", "notas-clinica.md"])
def test_the_example_notes_that_ship_carry_no_personal_data(name):
    from eu_ai_act_agent.paths import ROOT

    text = (ROOT / "docs" / "examples" / name).read_text(encoding="utf-8")

    rv.no_personal_data(text)
    assert len(text) < rv.MAX_COMPANY_DATA
