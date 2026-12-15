"""The local index: bilingual keyword search, the section weighs more, one source cannot fill every result."""
from __future__ import annotations

from eu_ai_act_agent.index import Library, query_terms, stems


def note(path, lang, chunks, name="Source", digest="h1"):
    return {"path": path, "name": name, "lang": lang, "hash": digest,
            "chunks": [{"section": s, "text": t, "meta": {"name": name, "lang": lang}} for s, t in chunks]}


def library(tmp_path):
    lib = Library(tmp_path / "library.db")
    lib.replace(note("law/regulation/es/reglamento", "es", [
        ("Artículo 50. Obligaciones de transparencia", "Los proveedores garantizarán que los sistemas de IA informen a las personas."),
        ("Artículo 4. Alfabetización en materia de IA", "Los proveedores y responsables del despliegue adoptarán medidas."),
        ("Artículo 5. Prácticas de IA prohibidas", "Quedan prohibidas las siguientes prácticas de IA.")], name="Reglamento"))
    lib.replace(note("law/regulation/en/regulation", "en", [
        ("Article 50. Transparency obligations", "Providers shall ensure that AI systems inform natural persons."),
        ("Article 4. AI literacy", "Providers and deployers shall take measures to support AI literacy.")], name="Regulation"))
    return lib


def test_stems_drop_stopwords_and_accents_and_keep_numbers():
    assert stems("Las obligaciones del artículo 50", "es") == ["oblig", "articul", "50"]
    assert "the" not in stems("The obligations of Article 50", "en") and "50" in stems("Article 50", "en")


def test_a_question_is_stemmed_in_both_languages_once():
    terms = query_terms("transparency obligations transparencia")

    assert len(terms) == len(set(terms))
    assert "transpar" in terms and "transparent" in terms


def test_a_spanish_question_finds_the_spanish_text(tmp_path):
    results = library(tmp_path).search("¿Qué prácticas están prohibidas?", 3)

    assert results[0]["section"].startswith("Artículo 5.")


def test_an_english_question_finds_the_english_text(tmp_path):
    results = library(tmp_path).search("What does AI literacy require from deployers?", 3)

    assert results[0]["section"] == "Article 4. AI literacy"
    assert results[0]["meta"]["name"] == "Regulation"


def test_the_article_number_in_the_question_pulls_that_article_first(tmp_path):
    results = library(tmp_path).search("artículo 50", 2)

    assert results[0]["section"].startswith("Artículo 50.")


def test_one_source_cannot_fill_every_result(tmp_path):
    lib = Library(tmp_path / "library.db")
    lib.replace(note("law/long", "en", [(f"Article {n}", "transparency obligations for providers") for n in range(1, 9)]))
    lib.replace(note("guidance/short", "en", [("1 Scope", "transparency obligations explained")]))

    results = lib.search("transparency obligations", 10, per_source=4)

    assert sum(r["path"] == "law/long" for r in results) == 4
    assert any(r["path"] == "guidance/short" for r in results)


def test_a_source_with_hundreds_of_chunks_does_not_push_the_others_out(tmp_path):
    lib = Library(tmp_path / "library.db")
    lib.replace(note("law/long", "en", [(f"Article {n}. Transparency obligations", "transparency obligations for providers") for n in range(1, 101)]))
    lib.replace(note("guidance/short", "en", [(f"{n} Scope", "a note that mentions transparency once, among many other words about scope") for n in range(1, 4)]))

    results = lib.search("transparency obligations", 12, per_source=4)

    assert sum(r["path"] == "law/long" for r in results) == 4
    assert sum(r["path"] == "guidance/short" for r in results) == 3


def test_question_words_do_not_count_as_search_terms():
    assert query_terms("¿De quién es la obligación y qué exige?") == query_terms("obligación exige")
    assert query_terms("Who must do what, and when does it apply?") == query_terms("apply")


def test_a_weight_moves_a_source_up_or_down_and_the_longest_prefix_wins(tmp_path):
    lib = Library(tmp_path / "library.db")
    lib.replace(note("official-guidance/aesia/es/guia", "es", [("4.2 Transparencia", "obligaciones de transparencia de los proveedores, transparencia y más transparencia")]))
    lib.replace(note("law/regulation/es/reglamento", "es", [("Artículo 13", "Los sistemas se diseñarán con un nivel de transparencia suficiente y otras muchas palabras que alargan el texto del artículo")]))

    plain = lib.search("transparencia proveedores", 2)
    weighted = lib.search("transparencia proveedores", 2, weights={"law/": 5.0, "official-guidance/": 3.0, "official-guidance/aesia/": 0.2})

    assert plain[0]["path"].startswith("official-guidance/aesia/")
    assert weighted[0]["path"].startswith("law/") and len(weighted) == 2      # the guide is still found, lower down


def test_pinned_chunks_are_found_by_the_start_of_path_and_section(tmp_path):
    lib = library(tmp_path)

    found = lib.pinned([{"path": "law/regulation/es/", "section": "Artículo 5."}, {"path": "law/regulation/en/", "section": "Article 4."},
                        {"path": "law/regulation/en/", "section": "Article 5"}, {"path": "guidance/", "section": "Article 4."}])

    assert [c["section"] for c in found] == ["Artículo 5. Prácticas de IA prohibidas", "Article 4. AI literacy", "Article 50. Transparency obligations"]
    assert found[0]["meta"]["name"] == "Reglamento"


def test_a_pin_with_like_wildcards_matches_only_itself(tmp_path):
    assert library(tmp_path).pinned([{"path": "law/%", "section": "Art_cle"}]) == []


def test_a_limit_of_zero_returns_nothing(tmp_path):
    assert library(tmp_path).search("transparency", 0) == []


def test_searches_from_several_threads_do_not_collide(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    lib = library(tmp_path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: lib.search("transparency obligations providers", 3), range(40)))

    assert all(r and r[0]["section"] == "Article 50. Transparency obligations" for r in results)


def test_replacing_a_source_removes_its_old_chunks(tmp_path):
    lib = library(tmp_path)

    lib.replace(note("law/regulation/en/regulation", "en", [("Article 1. Subject matter", "The purpose of this Regulation.")], digest="h2"))

    assert lib.search("AI literacy deployers", 5) == []                      # the old English chunks are gone
    assert lib.search("purpose of this Regulation", 5)[0]["section"] == "Article 1. Subject matter"
    assert lib.loaded()["law/regulation/en/regulation"] == "h2"
    assert {row["path"]: row["chunks"] for row in lib.status()}["law/regulation/en/regulation"] == 1


def test_removing_a_source_takes_it_out_of_the_search(tmp_path):
    lib = library(tmp_path)

    lib.remove("law/regulation/es/reglamento")

    assert all(r["path"] != "law/regulation/es/reglamento" for r in lib.search("prácticas prohibidas artículo 5", 5))
    assert "law/regulation/es/reglamento" not in lib.loaded()


def test_a_question_with_only_stopwords_or_symbols_returns_nothing(tmp_path):
    lib = library(tmp_path)

    assert lib.search("¿¿?? the of la", 5) == []


def test_search_syntax_in_a_question_is_treated_as_plain_words(tmp_path):
    lib = library(tmp_path)

    assert lib.search('"transparency" AND NEAR( -providers *', 5)[0]["section"] == "Article 50. Transparency obligations"


# Search by meaning, next to the keywords. `by_meaning` gives chunk ids, best first; here it is written by hand.

def ids(lib):
    return {row["section"]: row["id"] for path in lib.loaded() for row in lib.chunks(path)}


def meaning_library(tmp_path):
    lib = Library(tmp_path / "library.db")
    lib.replace(note("guidance/art-50/en", "en", [
        ("3.1.1 Direct interaction", "Transcription tools do not interact directly with natural persons."),
        ("4.3 Exceptions", "Standard adjustments to colour and contrast.")], name="Guidelines"))
    lib.replace(note("law/regulation/es/reglamento", "es", [
        ("Artículo 50. Obligaciones de transparencia", "Los proveedores informarán a las personas."),
        ("Artículo 4. Alfabetización", "Los proveedores adoptarán medidas.")], name="Reglamento"))
    return lib


def test_chunks_lists_a_source_with_the_ids_the_search_uses(tmp_path):
    lib = meaning_library(tmp_path)

    rows = lib.chunks("guidance/art-50/en")

    assert [r["section"] for r in rows] == ["3.1.1 Direct interaction", "4.3 Exceptions"]
    assert rows[0]["meta"]["name"] == "Guidelines" and isinstance(rows[0]["id"], int)


def test_meaning_brings_a_chunk_that_shares_no_word_with_the_question(tmp_path):
    lib = meaning_library(tmp_path)
    question = "Una clínica usa una IA que transcribe consultas"
    wanted = ids(lib)["3.1.1 Direct interaction"]

    assert all(r["section"] != "3.1.1 Direct interaction" for r in lib.search(question, 5))
    assert lib.search(question, 5, by_meaning=lambda q: [wanted])[0]["section"] == "3.1.1 Direct interaction"


def test_a_chunk_both_searches_agree_on_goes_first(tmp_path):
    lib = meaning_library(tmp_path)
    by_id = ids(lib)
    order = [by_id["4.3 Exceptions"], by_id["Artículo 50. Obligaciones de transparencia"], by_id["Artículo 4. Alfabetización"]]

    results = lib.search("obligaciones de transparencia proveedores", 3, by_meaning=lambda q: order)

    assert results[0]["section"] == "Artículo 50. Obligaciones de transparencia"      # first by keywords, second by meaning
    assert {r["section"] for r in results} >= {"4.3 Exceptions", "Artículo 4. Alfabetización"}


def test_the_question_reaches_the_meaning_search_as_written(tmp_path):
    seen = []

    meaning_library(tmp_path).search("¿Qué exige el artículo 50?", 3, by_meaning=lambda q: seen.append(q) or [])

    assert seen == ["¿Qué exige el artículo 50?"]


def test_the_cap_per_source_holds_with_meaning(tmp_path):
    lib = Library(tmp_path / "library.db")
    lib.replace(note("law/long", "en", [(f"Article {n}", "transparency obligations for providers") for n in range(1, 9)]))
    lib.replace(note("guidance/short", "en", [("1 Scope", "an unrelated note")]))
    everything = sorted(ids(lib).values())

    results = lib.search("transparency obligations", 10, per_source=4, by_meaning=lambda q: everything)

    assert sum(r["path"] == "law/long" for r in results) == 4 and any(r["path"] == "guidance/short" for r in results)


def test_the_weights_still_move_a_source_with_meaning(tmp_path):
    lib = meaning_library(tmp_path)
    by_id = ids(lib)
    order = [by_id["3.1.1 Direct interaction"], by_id["Artículo 50. Obligaciones de transparencia"]]

    plain = lib.search("zzz", 2, by_meaning=lambda q: order)
    weighted = lib.search("zzz", 2, weights={"law/": 5.0}, by_meaning=lambda q: order)

    assert plain[0]["path"] == "guidance/art-50/en" and weighted[0]["path"].startswith("law/")


def test_a_question_without_search_terms_can_still_be_found_by_meaning(tmp_path):
    lib = meaning_library(tmp_path)

    assert lib.search("¿¿?? the of la", 5, by_meaning=lambda q: [ids(lib)["4.3 Exceptions"]])[0]["section"] == "4.3 Exceptions"


def test_ids_the_library_no_longer_has_are_ignored(tmp_path):
    lib = meaning_library(tmp_path)

    assert lib.search("zzz", 5, by_meaning=lambda q: [999999]) == []
