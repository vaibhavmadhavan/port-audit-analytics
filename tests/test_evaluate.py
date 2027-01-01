"""Marking Claude's replies with code, and keeping the port's replies private."""

import json
from contextlib import closing

import pytest

from auditpulse import cli
from auditpulse.config import PORT, PRACTICE, PROJECT_ROOT
from auditpulse.controls import runner
from auditpulse.evals import evaluate, questions
from auditpulse.evals.questions import AMOUNT, DATE, KINDS, NUMBER, SCORED, YES_OR_NO, Question
from auditpulse.llm import claude_code
from auditpulse.llm.claude_code import Answer, ClaudeError

VENDOR = "vendor:port:15760"
FIRST = "payment:old:15760:17680|712070.0"
SECOND = "payment:new:4042:17680|300000021031573"


@pytest.fixture
def dataset(practice):
    runner.run(practice, lambda text: None)
    return practice


@pytest.fixture
def connection(dataset):
    with closing(runner.open_database(dataset, read_only=True)) as connection:
        yield connection


def question(answer="$6,945.00", form=AMOUNT, records=((VENDOR,),)):
    return Question("q", "fact", "How much?", form, answer, records)


@pytest.mark.parametrize(
    "reply",
    [
        f"It was this much.\n\nANSWER: $6,945.00\nRECORDS: {VENDOR}",
        f"**ANSWER:** 6945\n**RECORDS:** `{VENDOR}`",
        f"ANSWER: $6,945.00.\nRECORDS: {FIRST.replace('|', chr(92) + '|')}, {VENDOR}\n",
        # Payments to the vendor show its total too.
        f"ANSWER: $6,945.00\nRECORDS: {FIRST}, {SECOND}",
        f"ANSWER: $1.00\nRECORDS: none\n\nI was wrong.\n\nANSWER: $6,945.00\nRECORDS: {VENDOR}",
    ],
)
def test_right_replies_are_accepted(connection, reply):
    assert evaluate.mark(connection, question(), reply) == []


@pytest.mark.parametrize(
    ("reply", "problem"),
    [
        (f"ANSWER: $6,945.01\nRECORDS: {VENDOR}", "the answer is wrong"),
        (f"ANSWER: about $6,945.00\nRECORDS: {VENDOR}", "the answer is wrong"),
        (f"ANSWER: not in the data\nRECORDS: {VENDOR}", "the answer is wrong"),
        ("ANSWER: $6,945.00\nRECORDS: none", "a record that shows it isn't named"),
        ("ANSWER: $6,945.00\nRECORDS: vendor:port:20268", "a record that shows it isn't named"),
        (f"ANSWER: $6,945.00\nRECORDS: {VENDOR}, payment:old:1:X|2", "doesn't exist"),
        (f"ANSWER: $6,945.00\nRECORDS: {VENDOR}, memo:1", "doesn't exist"),
        ("It was $6,945.00.", "the two lines at the end are missing"),
    ],
)
def test_wrong_replies_say_what_is_wrong(connection, reply, problem):
    assert problem in "; ".join(evaluate.mark(connection, question(), reply))


@pytest.mark.parametrize(
    ("form", "expected", "given", "right"),
    [
        (NUMBER, "1200", "1,200 days", True),
        (NUMBER, "120", "-120", False),
        (DATE, "2024-08-12", "2024-08-12", True),
        (DATE, "2024-08-12", "12 August 2024", False),
        (YES_OR_NO, "no", "No.", True),
        (YES_OR_NO, "no", "yes", False),
        ("the item's ID", "item:CT001-0ab91da923", "CT001-0ab91da923", True),
        ("a name", "not in the data", "Not in the data", True),
        ("a name", "not in the data", "J. Smith", False),
    ],
)
def test_each_form_of_answer_is_compared(connection, form, expected, given, right):
    reply = f"ANSWER: {given}\nRECORDS: none"
    problems = evaluate.mark(connection, question(expected, form, ()), reply)
    assert problems == ([] if right else ["the answer is wrong"])


def test_every_group_of_records_is_needed(connection):
    both = question("yes", YES_OR_NO, ((FIRST,), (SECOND,)))

    assert evaluate.mark(connection, both, f"ANSWER: yes\nRECORDS: {FIRST}; {SECOND}") == []
    assert evaluate.mark(connection, both, f"ANSWER: yes\nRECORDS: {FIRST}") != []


def test_an_invoice_number_may_hold_a_comma():
    reply = "ANSWER: yes\nRECORDS: payment:old:1:A, 2|3, CT001-0ab91da923, vendor:port:1"

    assert evaluate.last_lines(reply) == (
        "yes",
        ["payment:old:1:A, 2|3", "item:CT001-0ab91da923", "vendor:port:1"],
    )


def perfect(connection):
    """Return a stand-in for Claude that gives every right answer."""
    asked = {question.prompt: question for question in questions.pick(connection, SCORED)}

    def ask(dataset, prompt):
        question = asked[prompt]
        records = ", ".join(group[0] for group in question.records) or "none"
        return Answer(f"ANSWER: {question.answer}\nRECORDS: {records}", [], "9.9")

    return ask


def test_replies_are_saved_and_marked_again_without_claude(dataset, connection, monkeypatch):
    lines = []
    monkeypatch.setattr(claude_code, "ask", perfect(connection))
    score = evaluate.evaluate(dataset, report=lines.append)

    assert list(score.values()) == [[4, 4], [4, 4], [3, 3], [2, 2], [2, 2]]
    assert "  Total                    15 of 15" in lines
    monkeypatch.setattr(claude_code, "ask", None)
    path = dataset.folder / "answers.json"
    saved = json.loads(path.read_text())
    saved["replies"]["fact-1"]["text"] = f"ANSWER: $1.00\nRECORDS: {VENDOR}"
    path.write_text(json.dumps(saved))
    assert evaluate.evaluate(dataset, report=lines.append)["fact"] == [3, 4]
    assert any(line.startswith("  fact-1 is wrong: the answer is wrong") for line in lines)


def test_a_run_that_stops_goes_on_with_the_questions_left(dataset, connection, monkeypatch, capsys):
    answer, count = perfect(connection), []

    def ask(dataset, prompt):
        count.append(prompt)
        if "approved" in prompt:
            raise ClaudeError("usage limit reached")
        return answer(dataset, prompt)

    monkeypatch.setattr(claude_code, "ask", ask)
    assert cli.main(["evaluate"]) == 1
    assert "1 questions have no reply yet" in capsys.readouterr().err
    assert not (dataset.folder.parent / "published").exists()
    monkeypatch.setattr(claude_code, "ask", lambda *values: count.append(1) or answer(*values))
    assert cli.main(["evaluate"]) == 0
    assert len(count) == 16


def test_replies_to_other_questions_are_never_replaced(dataset, connection, monkeypatch, capsys):
    monkeypatch.setattr(claude_code, "ask", perfect(connection))
    assert cli.main(["evaluate"]) == 0
    path = dataset.folder / "answers.json"
    path.write_text(path.read_text().replace("How much was", "How much had"))

    assert cli.main(["evaluate"]) == 1
    assert "Move that file away to ask again" in capsys.readouterr().err


def test_only_the_number_right_is_published(dataset, connection, monkeypatch):
    PORT.folder.mkdir()
    PORT.database.symlink_to(dataset.database)
    monkeypatch.setattr(claude_code, "ask", perfect(connection))

    evaluate.evaluate(PORT, report=lambda text: None)

    published = json.loads((PORT.folder.parent / "published" / "port_answers.json").read_text())
    assert published.pop("asked_on")
    assert published == {
        "data": "real port payments",
        "model": claude_code.MODEL,
        "effort": claude_code.EFFORT,
        "claude_code": ["9.9"],
        "right": dict(
            zip(KINDS.values(), ("4 of 4", "4 of 4", "3 of 3", "2 of 2", "2 of 2"), strict=True)
        ),
    }


def test_trial_questions_publish_nothing(dataset, connection, monkeypatch):
    reply = Answer("ANSWER: not in the data\nRECORDS: none")
    monkeypatch.setattr(claude_code, "ask", lambda *values: reply)

    score = evaluate.evaluate(dataset, trial=True, report=lambda text: None)

    assert list(score.values()) == [[0, 1], [0, 1], [0, 1], [0, 1], [1, 1]]
    assert not (dataset.folder.parent / "published").exists()


SAVED = PROJECT_ROOT / "data" / "practice" / "answers.json"


@pytest.mark.skipif(not SAVED.exists(), reason="the practice questions haven't been asked")
def test_the_saved_practice_replies_still_get_their_published_score(dataset, monkeypatch):
    monkeypatch.setattr(claude_code, "ask", None)
    (PRACTICE.folder / "answers.json").write_text(SAVED.read_text(encoding="utf-8"))

    evaluate.evaluate(dataset, report=lambda text: None)

    name = "practice_answers.json"
    now = (PRACTICE.folder.parent / "published" / name).read_text(encoding="utf-8")
    assert now == (PROJECT_ROOT / "data" / "published" / name).read_text(encoding="utf-8")
