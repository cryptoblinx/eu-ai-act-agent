"""The check of the search that needs no model."""
from __future__ import annotations

import pytest

from eu_ai_act_agent import paths, retrieval

EXAM = {"cases": [{"id": 1, "question": "transcribe"}, {"id": 2, "question": "officer"}, {"id": 3, "question": "a trap"}]}
NEEDS = {"limit": 2, "cases": {
    1: [{"what": "transcription tools", "any": [{"path": "art-50", "section": r"^3\.1\.1", "text": "transcri"}]},
        {"what": "the dates", "any": [{"section": "Article 113"}, {"section": "Artículo 113"}]}],
    2: [{"what": "no AI officer", "any": [{"section": "AI officer"}]}]}}
A = {"path": "guidance/art-50/en", "section": "3.1.1 Direct interaction", "text": "Transcription tools do not interact."}
B = {"path": "law/regulation/es", "section": "Artículo 113. Entrada en vigor", "text": "Será aplicable…"}
C = {"path": "guidance/faq/en", "section": "Is an AI officer necessary?", "text": "No."}


def test_a_case_is_found_when_every_need_is_met_by_some_result():
    rows = retrieval.check(EXAM, NEEDS, {"keywords": lambda q, limit: [A], "both": lambda q, limit: [A, B, C]}, [A, B, C], 480)

    assert [r["id"] for r in rows] == [1, 2]                                   # the case without needs is left out
    assert rows[0]["missing"] == {"keywords": ["the dates"], "both": []}
    assert rows[1]["missing"] == {"keywords": ["no AI officer"], "both": []}


def test_every_pattern_of_an_alternative_has_to_match_the_same_chunk():
    other = {**A, "section": "4.3 Exceptions"}

    assert retrieval.meets(A, NEEDS["cases"][1][0]) and not retrieval.meets(other, NEEDS["cases"][1][0])


def test_the_search_gets_the_question_cut_and_the_limit_of_the_file():
    seen = []

    retrieval.check({"cases": [{"id": 2, "question": "x" * 600}]}, NEEDS, {"keywords": lambda q, limit: seen.append((len(q), limit)) or []}, [C], 480)

    assert seen == [(480, 2)]


def test_a_need_no_chunk_of_the_library_meets_is_reported_apart():
    rows = retrieval.check(EXAM, NEEDS, {"keywords": lambda q, limit: []}, [A], 480)

    assert rows[0]["absent"] == ["the dates"] and rows[1]["absent"] == ["no AI officer"]
    assert "not in the library: the dates" in retrieval.table(rows, 2)


def test_the_table_counts_the_cases_found_by_each_search():
    rows = retrieval.check(EXAM, NEEDS, {"keywords": lambda q, limit: [A], "both": lambda q, limit: [A, B, C]}, [A, B, C], 480)

    text = retrieval.table(rows, 2, detail=True)

    assert "keywords: 0 of 2 cases with every passage in the first 2 results (1 of 3 passages)" in text
    assert "both: 2 of 2 cases" in text and "keywords: missing the dates" in text


def test_the_needs_file_of_the_law_is_well_formed_and_covers_every_case_that_has_an_answer():
    import yaml

    needs = retrieval.read_needs(paths.law_dir() / "retrieval.yaml")
    exam = yaml.safe_load((paths.law_dir() / "exam.yaml").read_text(encoding="utf-8"))

    assert set(needs["cases"]) == {c["id"] for c in exam["cases"] if c["type"] != "not-in-library"}


def test_a_need_without_alternatives_or_with_an_unknown_field_is_refused(tmp_path):
    bad = tmp_path / "retrieval.yaml"
    bad.write_text("cases:\n  1:\n    - {what: x, any: [{title: y}]}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="path, section or text"):
        retrieval.read_needs(bad)
