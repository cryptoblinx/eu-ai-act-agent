"""The exam: the cases that ship, the grader's verdicts, the pass mark."""
from __future__ import annotations

import json
import re

import pytest
import yaml
from conftest import CHUNKS, GOOD, FakeLlm, FakeSearch

from eu_ai_act_agent import exam as ex
from eu_ai_act_agent import reviewer as rv
from eu_ai_act_agent.model import InvalidOutput
from eu_ai_act_agent.paths import law_dir
from eu_ai_act_agent.reviewer import Answer

EXAM = {"pass_mark": 2, "abbreviations": {"RIA": "the AI Act"},
        "cases": [{"id": 1, "type": "fact", "question": "q1", "expected": "e1"},
                  {"id": 2, "type": "fact", "question": "q2", "expected": "e2"},
                  {"id": 3, "type": "not-in-library", "question": "q3", "expected": "e3"}]}
ANSWER = Answer("The provider. Sources: Article 50", [{"name": "Regulation", "path": "p", "section": "Article 50"}], True, {})


class Grader:
    """Grades by question: the verdict prepared for each one."""

    def __init__(self, verdicts):
        self.verdicts, self.seen = verdicts, []

    def __call__(self, system, user, max_tokens):
        body = json.loads(user)
        self.seen.append(body)
        return json.dumps({"verdict": self.verdicts[body["question"]], "cause": "none", "note": "ok"})


def test_the_shipped_exam_has_twenty_reviewed_cases_and_a_pass_mark_of_eighteen():
    exam = ex.read_exam(law_dir() / "exam.yaml")

    assert len(exam["cases"]) == 20 and exam["pass_mark"] == 18
    assert [c["id"] for c in exam["cases"]] == list(range(1, 21))
    assert sum(c["type"] == "not-in-library" for c in exam["cases"]) == 2
    assert sum(bool(re.match(r"(A |Do |Our |What )", c["question"])) for c in exam["cases"]) == 4, "four cases in English"


def test_every_abbreviation_used_in_the_expected_answers_is_explained():
    exam = ex.read_exam(law_dir() / "exam.yaml")
    used = set(re.findall(r"\b(?:RIA|OMN|DIR50|FAQ50|QA-ALF|DIR-[A-Z]+|SD-FAQ|AESIA-G\d+)\b", " ".join(c["expected"] for c in exam["cases"])))

    assert used and used <= set(exam["abbreviations"])


def test_no_exam_question_carries_personal_data():
    for case in ex.read_exam(law_dir() / "exam.yaml")["cases"]:
        rv.no_personal_data(case["question"])


@pytest.mark.parametrize("change, error", [
    ({"pass_mark": 9}, "pass_mark"), ({"pass_mark": None}, "pass_mark"),
    ({"cases": [{"id": 1, "type": "riddle", "question": "q", "expected": "e"}]}, "unknown type"),
    ({"cases": [{"id": 1, "type": "fact", "question": "q"}]}, "missing expected"),
    ({"cases": [EXAM["cases"][0], EXAM["cases"][0]]}, "share an id")])
def test_a_broken_exam_file_is_refused(tmp_path, change, error):
    path = tmp_path / "exam.yaml"
    path.write_text(yaml.safe_dump({**EXAM, **change}), encoding="utf-8")

    with pytest.raises(ValueError, match=error):
        ex.read_exam(path)


def test_only_correct_counts_and_the_pass_mark_decides():
    grader = Grader({"q1": "correct", "q2": "partial", "q3": "correct"})

    outcome = ex.run(EXAM, lambda q: ANSWER, grader, workers=1)

    assert outcome["correct"] == 2 and outcome["passed"] and outcome["complete"]
    assert [r["verdict"] for r in outcome["results"]] == ["correct", "partial", "correct"]
    assert "2 of 3 correct." in ex.table(outcome) and "passed." in ex.table(outcome)


def test_below_the_pass_mark_the_exam_is_not_passed():
    outcome = ex.run(EXAM, lambda q: ANSWER, Grader({"q1": "correct", "q2": "incorrect", "q3": "partial"}), workers=1)

    assert outcome["correct"] == 1 and not outcome["passed"] and "not passed." in ex.table(outcome)


def test_a_partial_run_never_counts_as_passed():
    outcome = ex.run(EXAM, lambda q: ANSWER, Grader({"q1": "correct"}), only={1}, workers=1)

    assert outcome["cases"] == 1 and not outcome["complete"] and not outcome["passed"]
    assert "Partial run" in ex.table(outcome)
    with pytest.raises(ValueError, match="no case"):
        ex.run(EXAM, lambda q: ANSWER, Grader({}), only={99})


def test_the_grader_sees_the_expected_answer_and_the_agent_does_not(ctx):
    asked = []
    grader = Grader({"q1": "correct", "q2": "correct", "q3": "correct"})

    def answer(question):
        asked.append(question)
        return ANSWER

    ex.run(EXAM, answer, grader, workers=1)

    assert asked == ["q1", "q2", "q3"]
    assert grader.seen[0]["expected"] == "e1" and grader.seen[0]["abbreviations_in_the_expected_answer"] == {"RIA": "the AI Act"}
    assert grader.seen[0]["sources_the_agent_cited"] == ["Regulation · Article 50"]


def test_an_agent_that_gives_no_valid_answer_fails_the_case_without_stopping_the_exam(ctx):
    invented = {**GOOD, "sources": [{"path": "nowhere", "section": "Article 99"}]}
    llm = FakeLlm(invented, invented, invented)

    outcome = ex.run({**EXAM, "cases": EXAM["cases"][:1], "pass_mark": 1}, lambda q: rv.ask(ctx, llm, FakeSearch(), q), Grader({}), workers=1)

    assert outcome["results"][0]["verdict"] == "incorrect" and outcome["results"][0]["cause"] == "no_valid_answer"


def test_a_grader_that_returns_nonsense_fails_that_case_and_keeps_the_others():
    def grader(system, user, max_tokens):
        return "I cannot grade this." if json.loads(user)["question"] == "q2" else '{"verdict": "correct", "cause": "none", "note": "ok"}'

    outcome = ex.run(EXAM, lambda q: ANSWER, grader, workers=1)

    assert [r["verdict"] for r in outcome["results"]] == ["correct", "incorrect", "correct"]
    assert outcome["results"][1]["cause"] == "grader_failed" and outcome["results"][1]["answer"] == ANSWER.text


def test_a_refusal_on_one_case_does_not_lose_the_exam():
    from eu_ai_act_agent.model import ModelRefused

    def answer(question):
        if question == "q1":
            raise ModelRefused("the model declined this request (category: cyber)")
        return ANSWER

    outcome = ex.run(EXAM, answer, Grader({"q2": "correct", "q3": "correct"}), workers=1)

    assert outcome["correct"] == 2 and outcome["results"][0]["cause"] == "no_valid_answer"


def test_an_api_failure_on_one_case_keeps_the_others_and_the_run_does_not_count_as_complete():
    def answer(question):
        if question == "q2":
            raise ConnectionError("rate limited after the retries")
        return ANSWER

    outcome = ex.run(EXAM, answer, Grader({"q1": "correct", "q3": "correct"}), workers=1)

    assert outcome["correct"] == 2 and outcome["results"][1]["cause"] == "error" and "ConnectionError" in outcome["results"][1]["note"]
    assert not outcome["complete"] and not outcome["passed"] and "Partial run" in ex.table(outcome)


def test_the_exam_runs_in_parallel_and_keeps_the_order_of_the_cases():
    outcome = ex.run(EXAM, lambda q: ANSWER, Grader({"q1": "correct", "q2": "partial", "q3": "incorrect"}), workers=3)

    assert [(r["id"], r["verdict"]) for r in outcome["results"]] == [(1, "correct"), (2, "partial"), (3, "incorrect")]


def test_an_unknown_verdict_from_the_grader_is_an_error():
    with pytest.raises(InvalidOutput, match="unknown verdict"):
        ex.grade(lambda s, u, t: '{"verdict": "great"}', EXAM["cases"][0], ANSWER, {})


def test_results_are_saved_by_date(tmp_path):
    outcome = ex.run(EXAM, lambda q: ANSWER, Grader({"q1": "correct", "q2": "correct", "q3": "correct"}), workers=1)

    saved = ex.save(outcome, tmp_path / "exam")

    assert re.fullmatch(rf"{outcome['date']}-[0-9]{{6}}[.]json", saved.name)
    assert json.loads(saved.read_text(encoding="utf-8"))["correct"] == 3
