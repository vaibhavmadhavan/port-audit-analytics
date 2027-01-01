"""The score must notice every way that a run can differ from the answer key."""

import sqlite3
from contextlib import closing

import pytest
from test_practice_set import KEY

from auditpulse import cli
from auditpulse.controls import runner
from auditpulse.evals.score import score

COPY = (
    "INSERT INTO items SELECT run_id, 'CT001-extra', control_id, match, vendor_key, record_type, ?,"
    " related_ids, amount_cents, severity, reason, details FROM items WHERE record_id = ?"
)


def planted(case_id):
    [case] = [case for case in KEY if case["case_id"] == case_id]
    return case["record_id"]


def change(dataset, sql, *values):
    with closing(sqlite3.connect(dataset.database)) as connection, connection:
        assert connection.execute(sql, values).rowcount == 1


@pytest.fixture
def scored(practice):
    """Run the controls once. Return the dataset and a function that scores the latest run."""
    runner.run(practice, report=lambda text: None)

    def run():
        printed = []
        perfect = score(printed.append)
        [total] = [text.split() for text in printed if "Total" in text]
        return perfect, total[1:], "\n".join(printed)

    return practice, run


def test_a_good_run_is_perfect(scored):
    _, run = scored
    perfect, total, printed = run()

    assert perfect
    assert total == ["65", "65", "0", "30", "of", "30", "0"]
    assert "Differences" not in printed


@pytest.mark.parametrize(
    ("sql", "values", "total", "message"),
    [
        (
            "DELETE FROM items WHERE record_id = ?",
            [planted("CT001-01")],
            ["65", "64", "1", "30", "of", "30", "0"],
            "CT001-01 was missed.",
        ),
        (
            "UPDATE items SET amount_cents = amount_cents + 1 WHERE record_id = ?",
            [planted("CT001-01")],
            ["65", "64", "1", "30", "of", "30", "0"],
            "CT001-01 was flagged for $18,462.51 instead of $18,462.50.",
        ),
        (
            COPY,
            ["somewhere else", planted("CT001-01")],
            ["65", "65", "0", "30", "of", "30", "1"],
            "CT001 flagged somewhere else, which isn't a planted case.",
        ),
        (
            COPY,
            [planted("CT001-14"), planted("CT001-01")],
            ["65", "65", "0", "29", "of", "30", "1"],
            "CT001-14 was flagged but is a near miss.",
        ),
    ],
    ids=["missed", "wrong amount", "not planted", "near miss"],
)
def test_every_difference_is_reported(scored, capsys, sql, values, total, message):
    dataset, run = scored
    change(dataset, sql, *values)
    perfect, found_total, printed = run()

    assert not perfect
    assert found_total == total
    assert message in printed
    assert cli.main(["score"]) == 1
    assert "isn't perfect" in capsys.readouterr().out


def test_only_the_latest_run_is_scored(scored):
    dataset, run = scored
    change(dataset, "DELETE FROM items WHERE record_id = ?", planted("CT001-01"))
    assert not run()[0]

    runner.run(dataset, report=lambda text: None)
    assert run()[0]


def test_scoring_needs_a_run_on_the_current_files(practice, capsys):
    assert cli.main(["score"]) == 1
    assert "no practice run yet" in capsys.readouterr().err

    runner.run(practice, report=lambda text: None)
    change(practice, "UPDATE runs SET snapshot_id = 'older'")
    assert cli.main(["score"]) == 1
    assert "changed since the database was built" in capsys.readouterr().err

    practice.database.unlink()
    assert cli.main(["score"]) == 1
    assert "no practice database yet" in capsys.readouterr().err


def test_the_answer_key_never_reaches_the_database(scored):
    dataset, run = scored
    run()
    with closing(sqlite3.connect(dataset.database)) as connection:
        everything = "\n".join(connection.iterdump())

    assert "Pellwick" in everything
    assert [case["case_id"] for case in KEY if case["reason"] in everything] == []


def test_the_demo_starts_from_nothing_and_needs_no_network(practice, monkeypatch, capsys):
    def no_network(*args, **kwargs):
        raise AssertionError("the demo tried to use the network")

    monkeypatch.setattr("socket.socket.connect", no_network)
    practice.database.unlink()

    assert cli.main(["demo"]) == 0
    printed = capsys.readouterr().out
    assert "The score is perfect." in printed
    examples = printed.split("One item to review from each control")[1]
    assert [text[2:7] for text in examples.splitlines() if text.startswith("  CT")] == [
        "CT001",
        "CT002",
        "CT003",
        "CT005",
        "CT008",
    ]


def test_the_demo_stops_when_a_step_fails(practice, monkeypatch, capsys):
    monkeypatch.setattr(cli, "score", lambda: False)

    assert cli.main(["demo"]) == 1
    assert "One item to review" not in capsys.readouterr().out
