"""The command line, with the model and the downloads replaced."""
from __future__ import annotations

import pytest
from conftest import CHUNKS, GOOD, FakeLlm, cite

from eu_ai_act_agent import cli, model, paths
from eu_ai_act_agent.index import Library


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A var folder of its own with a small library loaded."""
    monkeypatch.setenv("EU_AI_ACT_AGENT_VAR", str(tmp_path))
    Library(paths.index_path()).replace({"path": CHUNKS[0]["path"], "name": "Reglamento", "lang": "es", "hash": "h",
                                         "chunks": [{"section": c["section"], "text": c["text"], "meta": c["meta"]} for c in CHUNKS[:2]]})
    return tmp_path


def use_llm(monkeypatch, llm):
    monkeypatch.setattr(model.Claude, "from_env", classmethod(lambda cls, *a: llm))
    monkeypatch.setattr(cli.Claude, "from_env", classmethod(lambda cls, *a: llm))


def test_ask_prints_the_answer_with_its_sources(home, monkeypatch, capsys):
    use_llm(monkeypatch, FakeLlm(GOOD))

    code = cli.main(["ask", "¿De quién es el deber del artículo 50?"])

    out = capsys.readouterr().out
    assert code == 0 and "proveedor" in out and "Artículo 50" in out and "no asesoría jurídica" in out


def test_the_search_uses_the_weights_and_the_cap_of_the_playbook(home, monkeypatch):
    seen = []
    monkeypatch.setattr(Library, "search", lambda self, question, limit, per_source=4, weights=None: seen.append((limit, per_source, weights)) or [])
    ctx = cli.Context.load()

    cli._search(paths.DEFAULT_LAW, ctx)("question", 10)

    assert seen == [(10, 4, {"law/": 1.5, "official-guidance/aesia/": 0.7, "official-guidance/practices-art-4/": 0.5})]


def test_every_search_also_brings_the_passages_the_playbook_pins_each_once(home, monkeypatch):
    dates = {"path": "law/regulation/es/reglamento", "section": "Artículo 113. Entrada en vigor y aplicación", "text": "Será aplicable a partir del…",
             "meta": {"name": "Reglamento", "level": "law", "lang": "es"}}
    hit = {"path": "law/regulation/es/reglamento", "section": "Artículo 50", "text": "…", "meta": {}}
    monkeypatch.setattr(Library, "pinned", lambda self, pins: [dates])
    monkeypatch.setattr(Library, "search", lambda self, question, limit, per_source=4, weights=None: [hit, dates] if "fechas" in question else [hit])
    search = cli._search(paths.DEFAULT_LAW, cli.Context.load())

    assert [c["section"] for c in search("chatbot", 10)] == ["Artículo 50", "Artículo 113. Entrada en vigor y aplicación"]
    assert [c["section"] for c in search("fechas", 10)] == ["Artículo 50", "Artículo 113. Entrada en vigor y aplicación"]


def test_the_shipped_playbook_pins_the_application_dates_in_both_languages():
    pins = cli.Context.load().playbook["always"]

    assert {(p["path"], p["section"]) for p in pins} == {("law/regulation/en/", "Article 113."), ("law/regulation/es/", "Artículo 113.")}


def test_ask_with_an_empty_library_says_what_to_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("EU_AI_ACT_AGENT_VAR", str(tmp_path))
    use_llm(monkeypatch, FakeLlm(GOOD))

    assert cli.main(["ask", "question"]) == cli.EXIT_INPUT
    assert "library refresh" in capsys.readouterr().err


def test_ask_refuses_personal_data_with_its_own_exit_code(home, monkeypatch, capsys):
    llm = FakeLlm(GOOD)
    use_llm(monkeypatch, llm)

    code = cli.main(["ask", "Write to ana@clinica.es about the bot"])

    assert code == cli.EXIT_INPUT and llm.calls == [] and "never about people" in capsys.readouterr().err


def test_an_answer_the_agent_cannot_validate_ends_with_the_model_exit_code(home, monkeypatch, capsys):
    invented = {**GOOD, "sources": [{"path": "x", "section": "Article 99"}]}
    use_llm(monkeypatch, FakeLlm(invented, invented, invented))

    assert cli.main(["ask", "question"]) == cli.EXIT_MODEL
    assert "did not give a valid answer" in capsys.readouterr().err


def test_report_saves_the_draft_under_var_and_prints_it(home, monkeypatch, capsys):
    notes = home / "notes.md"
    notes.write_text("Clínica dental con un bot de WhatsApp de un proveedor.", encoding="utf-8")
    report = {"summary": "Falta el aviso.", "systems": [{"system": "Bot", "role": "deployer", "obligations": [
        {"obligation": "Avisar", "article": "art. 50", "state": "applies_missing", "since": "", "sources": [cite(CHUNKS[0])]}]}],
        "plan": [], "facts": ["Usa un bot"], "overlaps": [], "sources": []}
    use_llm(monkeypatch, FakeLlm(report))

    code = cli.main(["report", "Clínica <Prueba>", str(notes), "--date", "2026-12-10", "--lang", "es"])

    saved = home / "ai-act" / "reports" / "clinica-prueba-2026-12-10.md"
    assert code == 0 and saved.is_file() and "# Revisión de la ley europea de IA: Clínica Prueba" in saved.read_text(encoding="utf-8")
    assert "Saved to" in capsys.readouterr().out


def test_report_with_an_empty_notes_file_is_a_usage_error(home, monkeypatch, capsys):
    notes = home / "empty.md"
    notes.write_text("  \n", encoding="utf-8")
    use_llm(monkeypatch, FakeLlm())

    assert cli.main(["report", "Clinic", str(notes)]) == cli.EXIT_USAGE


@pytest.mark.parametrize("argv", [["ask", "q", "--org", "Not A Key!"], ["report", "C", "notes.md", "--date", "10/12/2026"],
                                  ["report", "C", "notes.md", "--lang", "fr"]])
def test_bad_arguments_are_refused_by_the_parser(argv):
    with pytest.raises(SystemExit):
        cli.main(argv)


def test_library_status_lists_what_is_loaded(home, capsys):
    assert cli.main(["library", "status"]) == 0
    out = capsys.readouterr().out
    assert "Reglamento" in out and "1 sources, 2 chunks" in out


@pytest.mark.parametrize("command", [["library", "refresh", "--dry-run"], ["library", "status"], ["ask", "q"]])
def test_an_unknown_law_is_named_and_writes_nothing(monkeypatch, tmp_path, capsys, command):
    monkeypatch.setenv("EU_AI_ACT_AGENT_VAR", str(tmp_path))

    assert cli.main(["--law", "gdpr", *command]) == cli.EXIT_INPUT
    assert "unknown law 'gdpr'; known: ai-act" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("law", ["../../src", "AI-Act", "ai act", "a/b"])
def test_a_law_name_cannot_leave_its_folder(law):
    with pytest.raises(SystemExit):
        cli.main(["--law", law, "library", "status"])


def test_a_missing_notes_file_is_an_input_error_not_a_crash(home, monkeypatch, capsys):
    use_llm(monkeypatch, FakeLlm())

    assert cli.main(["report", "Clinic", str(home / "nowhere.md")]) == cli.EXIT_INPUT
    assert "nowhere.md" in capsys.readouterr().err


def test_status_of_an_empty_library_does_not_create_the_index(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("EU_AI_ACT_AGENT_VAR", str(tmp_path))

    assert cli.main(["library", "status"]) == 0
    assert "the library is empty" in capsys.readouterr().out and list(tmp_path.iterdir()) == []
