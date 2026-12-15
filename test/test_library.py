"""Building the library with no network: the source list, the shape of EUR-Lex texts, WAF retries, the watch for new
consolidated versions, and a refresh that never deletes what was there because a download failed."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
import yaml

from eu_ai_act_agent import library as lb
from eu_ai_act_agent import text as tx
from eu_ai_act_agent.index import Library
from eu_ai_act_agent.paths import law_dir

LAW_ES = """<html><body>
<p class="oj-normal">REGLAMENTO (UE) 2024/1689 DEL PARLAMENTO EUROPEO Y DEL CONSEJO</p>
<table><tr><td><p>(12)</p></td><td><p>El concepto de «sistema de IA» debe definirse con claridad.</p></td></tr></table>
<p>(13) El concepto de «responsable del despliegue» debe interpretarse como…</p>
<p class="title-division-1">CAPÍTULO I</p><p class="title-division-2">DISPOSICIONES GENERALES</p>
<p class="title-article-norm">▼M1 Artículo 3</p><p class="stitle-article-norm">Definiciones</p>
<p>A los efectos del presente Reglamento, se entenderá por:</p>
<p>1) «sistema de IA»: un sistema basado en una máquina…</p>
<p>4) «responsable del despliegue»: una persona física o jurídica…</p>
<p class="title-article-norm">Artículo 50</p><p class="stitle-article-norm">Obligaciones de transparencia de los proveedores y responsables del despliegue de determinados sistemas de IA</p>
<p>1. Los proveedores garantizarán que los sistemas de IA destinados a interactuar directamente con personas físicas…</p>
<p class="title-annex-1">ANEXO III</p><p class="title-annex-2">Sistemas de IA de alto riesgo a que se refiere el artículo 6, apartado 2</p>
<p>4. Empleo, gestión de los trabajadores y acceso al autoempleo:</p><p>a) sistemas de IA destinados a ser utilizados para la contratación…</p>
</body></html>"""
LAW_URL, GUIDE_URL, WATCH_URL = "https://eur-lex.europa.eu/x", "https://ec.europa.eu/g", "https://eur-lex.europa.eu/all"
WATCH = lb.Watch("Consolidated versions", WATCH_URL, r"02024R1689-(\d{8})", "20260727")


def source(**changes):
    base = dict(name="Ley", url=LAW_URL, type="html", topic="regulation", level="law", lang="es", date="2026-07-27", consolidated=True)
    return lb.Source(**{**base, **changes})


GUIDE = source(name="Guía", url=GUIDE_URL, topic="guidelines", level="official-guidance", consolidated=None)


class Response(io.BytesIO):
    def __init__(self, data: bytes, status: int = 200):
        super().__init__(data)
        self.status = status


class Web:
    """A fake urlopen: per URL, a list of (status, bytes) that is consumed in order; the last one repeats."""

    def __init__(self, pages):
        self.pages, self.requested = {url: list(answers) for url, answers in pages.items()}, []

    def __call__(self, request, timeout=0):
        url = request.full_url
        self.requested.append(url)
        if url not in self.pages:
            raise OSError("404")
        answers = self.pages[url]
        status, data = answers.pop(0) if len(answers) > 1 else answers[0]
        return Response(data, status)


def section_names(src, html):
    return [name for name, _ in tx.sections(lb.text_of(src, html.encode("utf-8")), src.name)]


# --- the list that ships with the repository -------------------------------------------------------------------------

def shipped():
    return lb.read_sources(law_dir() / "sources.yaml")


def test_the_shipped_list_is_official_bilingual_and_consolidated():
    sources, watches = shipped()

    assert all(s.url.startswith("https://") and s.level in ("law", "official-guidance", "draft") for s in sources)
    hosts = {s.url.split("/")[2] for s in sources}
    assert hosts <= {"eur-lex.europa.eu", "digital-strategy.ec.europa.eu", "ec.europa.eu", "ai-act-service-desk.ec.europa.eu", "aesia.digital.gob.es"}
    regulation = [s for s in sources if s.topic == "regulation"]
    assert {s.lang for s in regulation} == {"es", "en"} and all(s.consolidated for s in regulation)
    assert not any("32024R1689" in s.url for s in sources), "the original without the Omnibus stays out"
    for topic in ("omnibus", "guidelines-art-50", "guidelines-definition", "guidelines-prohibited", "guidelines-gpai", "standards"):
        assert {s.lang for s in sources if s.topic == topic} == {"es", "en"}, topic
    assert {"code-art-50", "code-gpai", "template-gpai", "practices-art-4", "questions-service-desk", "aesia"} <= {s.topic for s in sources}
    assert len([s for s in sources if s.topic == "aesia"]) == 16
    assert watches and watches[0].known == "20260727"


def test_no_own_notes_ship_with_the_repository_and_every_draft_is_marked_as_one():
    sources, _ = shipped()

    assert not any(s.type == "file" or s.level == "own-note" for s in sources)
    named_draft = {s.name for s in sources if "draft" in s.name.lower() or "borrador" in s.name.lower()}
    assert named_draft == {s.name for s in sources if s.level == "draft"}       # a draft never passes as guidance
    assert all(s.note for s in sources if s.level == "draft")                    # and says until when it is in consultation


def test_a_draft_is_marked_in_every_chunk_and_lives_under_its_own_path():
    draft = source(name="Draft Addendum", url=GUIDE_URL, topic="guidelines-prohibited", level="draft", lang="en", consolidated=None,
                   note="In consultation until 8 January 2027")

    meta = lb.meta_of(draft)

    assert lb.path_of(draft) == "draft/guidelines-prohibited/en/draft-addendum"
    assert meta["level"] == "draft" and meta["note"].startswith("In consultation until 8 January 2027. Draft")
    assert "not final" in meta["note"]


def test_a_draft_without_a_note_is_refused(tmp_path):
    listed = tmp_path / "sources.yaml"
    listed.write_text('sources:\n  - { name: "Draft X", url: "https://ec.europa.eu/x", type: pdf, topic: t, level: draft, lang: en, date: "2026-12-02" }\n',
                      encoding="utf-8")

    with pytest.raises(ValueError, match="a draft needs a note"):
        lb.read_sources(listed)


@pytest.mark.parametrize("change, error", [
    ({"level": "blog"}, "unknown level"), ({"lang": "fr"}, "unknown language"), ({"date": "27-07-2026"}, "YYYY-MM-DD"),
    ({"type": "file"}, "own note"), ({"type": "doc"}, "unknown type"), ({"consolidated": "yes"}, "true or false"),
    ({"url": "http://insecure.example"}, "https://"), ({"name": ""}, "missing name")])
def test_the_list_rejects_what_does_not_fit(tmp_path, change, error):
    entry = {"name": "x", "url": "https://a", "type": "html", "topic": "m", "level": "law", "lang": "es", "date": "2026-01-01", **change}
    path = tmp_path / "sources.yaml"
    path.write_text(yaml.safe_dump({"sources": [entry]}), encoding="utf-8")

    with pytest.raises(ValueError, match=error):
        lb.read_sources(path)


def test_two_sources_cannot_end_up_at_the_same_path(tmp_path):
    entry = {"name": "x", "url": "https://a", "type": "html", "topic": "m", "level": "law", "lang": "es", "date": "2026-01-01"}
    path = tmp_path / "sources.yaml"
    path.write_text(yaml.safe_dump({"sources": [entry, {**entry, "url": "https://b"}]}), encoding="utf-8")

    with pytest.raises(ValueError, match="same path"):
        lb.read_sources(path)


# --- structure -------------------------------------------------------------------------------------------------------

def test_eurlex_is_split_by_recital_article_point_and_annex():
    text = lb.text_of(source(), LAW_ES.encode("utf-8"))
    names = [name for name, _ in tx.sections(text, "Ley")]

    assert "Considerando (12)" in names and "Considerando (13)" in names
    assert "Artículo 3. Definiciones" in names
    assert any(n.startswith("Artículo 3. Definiciones / punto 4: «responsable del despliegue»") for n in names)
    assert any(n.startswith("Artículo 50. Obligaciones de transparencia") for n in names)
    assert any(n.startswith("Anexo III. Sistemas de IA de alto riesgo") and "/ punto 4: Empleo" in n for n in names)
    assert "▼M1" not in text and "CAPÍTULO I" not in text and "DISPOSICIONES GENERALES" not in text


def test_in_english_recital_article_and_annex():
    html = ("<p>(1) The purpose of this Regulation…</p><p>Article 4</p><p>AI literacy</p><p>Providers and deployers shall take measures…</p>"
            "<p>ANNEX I</p><p>List of Union harmonisation legislation</p><p>Section A. Machinery…</p>")

    assert section_names(source(lang="en"), html) == ["Recital (1)", "Article 4. AI literacy", "Annex I. List of Union harmonisation legislation"]


def test_an_article_without_a_title_does_not_swallow_its_first_paragraph():
    html = "<p>Artículo 7</p><p>1. La Comisión estará facultada.</p>"

    first = tx.sections(lb.text_of(source(), html.encode()), "Ley")[0]

    assert first[0] == "Artículo 7" and "1. La Comisión" in first[1]


def test_inserted_articles_keep_their_suffix():
    html = "<p>Artículo 4 bis</p><p>Tratamiento de categorías especiales</p><p>1. Texto.</p><p>Article 4a</p><p>Special categories</p><p>1. Text.</p>"

    assert section_names(source(), html) == ["Artículo 4 bis. Tratamiento de categorías especiales", "Article 4a. Special categories"]


def test_after_the_signature_footnotes_are_not_points():
    html = ("<p>Artículo 4</p><p>Entrada en vigor</p><p>Entrará en vigor al tercer día.</p>"
            "<p>Hecho en Estrasburgo, el 8 de julio de 2026.</p><p>(1) DO C 2285 de 15.4.2026.</p>")

    assert section_names(source(topic="omnibus"), html) == ["Artículo 4. Entrada en vigor"]


def test_a_pdf_guideline_opens_a_section_per_numbered_heading():
    text = tx.structure_guide("Intro.\n2.1. Elements of the AI system definition\nThe definition has seven elements.\n15. This sentence goes on,")

    assert "## 2.1 Elements of the AI system definition" in text and "## 15" not in text


def test_an_html_guideline_opens_a_section_per_heading_and_skips_the_contents():
    html = ("<p>2.1. Prohibiciones enumeradas ........... 3</p><p>6.2.1. Texto publicado con el objetivo de informar al público.</p>"
            "<p>(131) El artículo 50, apartado 4, no se aplica a la correspondencia privada…</p>")

    assert section_names(source(topic="guidelines-art-50", level="official-guidance"), html) == ["6.2.1 Texto publicado con el objetivo de informar al público"]


def test_a_questions_page_opens_a_section_per_question():
    html = ("<h1>Q&amp;A</h1><p>Intro.</p><p>Who is a deployer and what transparency obligations apply to them?</p><p>A deployer is…</p>"
            "<p>When does Article 50 start to apply?</p><p>From 2 August 2026.</p>")

    names = section_names(source(topic="questions-art-50", level="official-guidance", lang="en"), html)

    assert names[-2:] == ["Who is a deployer and what transparency obligations apply to them?", "When does Article 50 start to apply?"]


def test_only_the_main_part_of_a_page_counts():
    html = "<nav><p>Menu item one</p></nav><main><h2>Scope</h2><p>The body.</p></main><footer><p>Cookies</p></footer>"

    assert tx.extract_html(html) == "## Scope\n\nThe body."


def test_a_long_section_is_cut_by_paragraph():
    pieces = tx.cut("\n\n".join(["word " * 300] * 5), 3000)

    assert len(pieces) > 1 and all(len(piece) <= 3000 for piece in pieces)


def test_every_chunk_keeps_version_level_and_note():
    src = source(note="Machine translation")

    note = lb.note_of(src, lb.text_of(src, LAW_ES.encode("utf-8")), "h")

    assert note["path"] == "law/regulation/es/ley" and note["lang"] == "es"
    expected = {"version_date": "2026-07-27", "level": "law", "lang": "es", "consolidated": True, "note": "Machine translation"}
    assert expected.items() <= note["chunks"][0]["meta"].items()


def test_an_own_note_loses_its_frontmatter_and_is_marked_as_not_law():
    own = source(type="file", level="own-note", topic="own", url="decisions/x.md", consolidated=None)

    assert lb.text_of(own, b"---\ntype: x\n---\n# Decision\n\nWe accepted it.\n").startswith("# Decision")
    assert "not law" in lb.meta_of(own)["note"]


def test_changing_the_date_or_the_note_changes_the_fingerprint():
    text = lb.text_of(source(), LAW_ES.encode("utf-8"))
    base = lb.note_of(source(), text, "h")["hash"]

    assert lb.note_of(source(date="2026-12-01"), text, "h")["hash"] != base
    assert lb.note_of(source(note="new"), text, "h")["hash"] != base


# --- download --------------------------------------------------------------------------------------------------------

def test_the_waf_challenge_is_retried_and_then_works(tmp_path):
    waits = []
    web = Web({LAW_URL: [(202, b""), (202, b""), (200, LAW_ES.encode())]})

    data = lb.download(source(), tmp_path, web, sleep=waits.append)

    assert data and waits == [20, 40] and len(web.requested) == 3
    assert (tmp_path / "law/regulation/es/ley.html").read_bytes() == data


def test_if_the_waf_does_not_give_way_the_source_fails_without_breaking(tmp_path):
    web = Web({LAW_URL: [(202, b"")]})

    assert lb.download(source(), tmp_path, web, sleep=lambda s: None) is None
    assert len(web.requested) == lb.RETRIES + 1


def test_a_pdf_that_is_not_a_pdf_fails(tmp_path):
    web = Web({"https://ec.europa.eu/doc": [(200, b"<html>cookies</html>")]})

    assert lb.download(source(type="pdf", url="https://ec.europa.eu/doc"), tmp_path, web, sleep=lambda s: None) is None


def test_requests_carry_a_generic_user_agent(tmp_path):
    seen = []

    def open_url(request, timeout=0):
        seen.append(request.get_header("User-agent"))
        return Response(LAW_ES.encode())

    lb.download(source(), tmp_path, open_url, sleep=lambda s: None)

    assert seen == [lb.USER_AGENT] and "@" not in lb.USER_AGENT and "http" not in lb.USER_AGENT


def test_an_own_note_is_read_from_the_notes_folder_and_cannot_leave_it(tmp_path):
    (tmp_path / "notes" / "decisions").mkdir(parents=True)
    (tmp_path / "notes" / "decisions" / "x.md").write_text("hello", encoding="utf-8")
    (tmp_path / "secret.md").write_text("no", encoding="utf-8")

    assert lb.read_note("decisions/x.md", tmp_path / "notes") == b"hello"
    with pytest.raises(OSError, match="outside the notes folder"):
        lb.read_note("../secret.md", tmp_path / "notes")
    with pytest.raises(OSError, match="no notes folder"):
        lb.read_note("decisions/x.md", None)


# --- watch and refresh -----------------------------------------------------------------------------------------------

def test_a_newer_consolidated_version_gives_a_warning_and_the_known_one_does_not():
    assert lb.newer_versions(WATCH, "02024R1689-20240712 02024R1689-20260727") == []

    warnings, failed = lb.watch([WATCH], Web({WATCH_URL: [(200, b"02024R1689-20260727 02024R1689-20270115")]}), sleep=lambda s: None)

    assert failed == [] and "2027-01-15" in warnings[0] and "sources.yaml" in warnings[0]


def test_nothing_changed_means_nothing_to_say():
    assert lb.summary([], [], [], [], []) is None


@pytest.fixture(autouse=True)
def _no_minimum_of_articles(monkeypatch, request):
    """The test HTML has two articles: the real minimum (100 in the Regulation) is tested on its own."""
    if "minimum" not in request.node.name:
        monkeypatch.setattr(lb, "MIN_ARTICLES", {})


def refresh(web, library, sources=None, dry_run=False):
    return lb.refresh(sources or [source(), GUIDE], [WATCH], library.path.parent / "cache", library,
                      open_url=web, dry_run=dry_run, sleep=lambda s: None)


def test_a_refresh_loads_the_sources_and_a_second_one_reloads_nothing(tmp_path, capsys):
    library = Library(tmp_path / "library.db")
    web = Web({LAW_URL: [(200, LAW_ES.encode())], GUIDE_URL: [(200, b"<p>1. Scope of the guidelines</p><p>Text of the guide.</p>")],
               WATCH_URL: [(200, b"02024R1689-20260727")]})

    first = refresh(web, library)
    out_first = capsys.readouterr().out
    second = refresh(web, library)
    out_second = capsys.readouterr().out

    assert first == 0 and "reloaded 2" in out_first and "Changed and reloaded (2): Ley; Guía" in out_first
    assert second == 0 and "reloaded 0" in out_second and "Library:" not in out_second
    assert library.search("obligaciones de transparencia artículo 50", 3)[0]["section"].startswith("Artículo 50.")


def test_a_failed_download_is_reported_and_does_not_delete_what_was_there(tmp_path, capsys):
    library = Library(tmp_path / "library.db")
    library.replace({"path": lb.path_of(GUIDE), "name": "Guía", "lang": "es", "hash": "old",
                     "chunks": [{"section": "1 Alcance", "text": "Texto anterior de la guía.", "meta": {"name": "Guía"}}]})
    web = Web({LAW_URL: [(200, LAW_ES.encode())], WATCH_URL: [(200, b"02024R1689-20260727")]})   # the guide answers 404

    code = refresh(web, library)
    out = capsys.readouterr().out

    assert code == 1
    assert "Library: a download failed" in out and "the previous version stays: Guía" in out
    assert library.loaded()[lb.path_of(GUIDE)] == "old"
    assert library.search("texto anterior guía", 3)[0]["section"] == "1 Alcance"


def test_a_source_dropped_from_the_list_is_removed(tmp_path, capsys):
    library = Library(tmp_path / "library.db")
    web = Web({LAW_URL: [(200, LAW_ES.encode())], GUIDE_URL: [(200, b"<p>Text of the guide.</p>")], WATCH_URL: [(200, b"x")]})
    refresh(web, library)

    code = refresh(web, library, sources=[source()])

    assert code == 0 and lb.path_of(GUIDE) not in library.loaded()
    assert "No longer in the list and removed (1)." in capsys.readouterr().out


def test_when_nothing_can_be_read_the_index_is_left_alone(tmp_path, capsys):
    library = Library(tmp_path / "library.db")
    library.replace({"path": "law/regulation/es/ley", "name": "Ley", "lang": "es", "hash": "old", "chunks": []})

    code = refresh(Web({}), library)

    assert code == 2 and library.loaded() == {"law/regulation/es/ley": "old"}
    assert "Library: a download failed" in capsys.readouterr().out


def test_a_dry_run_on_an_empty_library_creates_no_index(tmp_path, capsys):
    library = Library(tmp_path / "library.db")
    web = Web({LAW_URL: [(200, LAW_ES.encode())], GUIDE_URL: [(200, b"<p>Text.</p>")], WATCH_URL: [(200, b"02024R1689-20260727")]})

    code = refresh(web, library, dry_run=True)

    out = capsys.readouterr().out
    assert code == 0 and out.startswith("dry run: ") and "reloaded 2" in out
    assert not library.path.exists()


def test_a_dry_run_counts_against_what_is_loaded_and_changes_nothing(tmp_path, capsys):
    library = Library(tmp_path / "library.db")
    web = Web({LAW_URL: [(200, LAW_ES.encode())], GUIDE_URL: [(200, b"<p>Text of the guide.</p>")], WATCH_URL: [(200, b"02024R1689-20260727")]})
    refresh(web, library)
    before = library.loaded()
    capsys.readouterr()

    code = refresh(web, library, sources=[source()], dry_run=True)

    out = capsys.readouterr().out
    assert code == 0 and "reloaded 0" in out and "removed 1" in out      # the law is unchanged; the guide would be removed
    assert library.loaded() == before


def test_a_section_cut_in_pieces_and_a_repeated_heading_get_unique_names():
    long_article = "<p>Artículo 3</p><p>Definiciones</p>" + "".join(f"<p>{n}) «término {n}»: {'palabra ' * 60}</p>" for n in range(1, 4))
    html = ("<p>Artículo 9</p><p>Sistema de gestión de riesgos</p><p>" + "texto " * 1200 + "</p><p>Sigue el artículo.</p>"
            "<p>Artículo 10</p><p>Datos</p><p>Texto corto.</p>")

    note = lb.note_of(source(), lb.text_of(source(), html.encode()), "h")
    names = [chunk["section"] for chunk in note["chunks"]]

    assert len(names) == len(set(names)), "a citation is a (source, section) pair: no two chunks share one"
    assert "Artículo 9. Sistema de gestión de riesgos [1]" in names and "Artículo 9. Sistema de gestión de riesgos [2]" in names
    assert "Artículo 10. Datos" in names
    assert lb.note_of(source(), lb.text_of(source(), long_article.encode()), "h")["chunks"][0]["section"].startswith("Artículo 3. Definiciones")


def test_a_newer_version_on_eurlex_is_announced_after_a_refresh(tmp_path, capsys):
    web = Web({LAW_URL: [(200, LAW_ES.encode())], GUIDE_URL: [(200, b"<p>Text.</p>")], WATCH_URL: [(200, b"02024R1689-20270115")]})

    code = refresh(web, Library(tmp_path / "library.db"))

    assert code == 0 and "EUR-Lex has a version dated 2027-01-15" in capsys.readouterr().out


def test_a_law_text_with_too_few_articles_does_not_replace_what_is_loaded_minimum(tmp_path, capsys):
    library = Library(tmp_path / "library.db")
    web = Web({LAW_URL: [(200, LAW_ES.encode())], WATCH_URL: [(200, b"02024R1689-20260727")]})

    code = refresh(web, library, sources=[source()])

    assert code == 2 and "only 2 articles" in capsys.readouterr().err and library.loaded() == {}
