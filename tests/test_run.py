"""Running the controls: what is saved, what is listed and what stops a run."""

import csv
import json
import sqlite3
from contextlib import closing

import pytest
from conftest import line

from auditpulse import cli
from auditpulse.build import build
from auditpulse.clean.payments import DataError
from auditpulse.controls import ct008_below_approval_limit, runner


def quiet(text):
    pass


def query(dataset, sql):
    with closing(sqlite3.connect(dataset.database)) as connection:
        return connection.execute(sql).fetchall()


def read_list(dataset):
    with dataset.item_list.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def test_a_run_saves_its_counts_limits_and_items(practice):
    runner.run(practice, quiet)

    [(dataset, same_snapshot, version)] = query(
        practice,
        "SELECT dataset, snapshot_id = (SELECT snapshot_id FROM snapshot), code_version FROM runs",
    )
    assert (dataset, same_snapshot) == ("practice", 1)
    assert version
    counts = query(practice, "SELECT control_id, item_count, tested > 0 FROM control_results")
    assert counts == [(name, 13, 1) for name in ("CT001", "CT002", "CT003", "CT005", "CT008")]
    [(limits,)] = query(practice, "SELECT limits FROM control_results WHERE control_id = 'CT008'")
    assert json.loads(limits) == ct008_below_approval_limit.LIMITS
    assert query(practice, "SELECT count(*), count(DISTINCT item_id) FROM items") == [(65, 65)]
    assert query(practice, "PRAGMA foreign_key_check") == []


def test_a_second_run_is_added_and_finds_the_same_items(practice):
    runner.run(practice, quiet)
    first_list = practice.item_list.read_bytes()
    runner.run(practice, quiet)

    everything = "SELECT item_id, severity, amount_cents, reason, details FROM items"
    first = query(practice, f"{everything} WHERE run_id = 1 ORDER BY item_id")
    assert len(first) == 65
    assert query(practice, f"{everything} WHERE run_id = 2 ORDER BY item_id") == first
    assert practice.item_list.read_bytes() == first_list


def test_the_list_is_ranked_by_severity_then_amount(practice):
    runner.run(practice, quiet)
    rows = read_list(practice)

    order = [("HIGH", "MEDIUM", "LOW").index(row["severity"]) for row in rows]
    assert len(rows) == 65
    assert order == sorted(order)
    for level in ("HIGH", "MEDIUM", "LOW"):
        amounts = [float(row["amount"]) for row in rows if row["severity"] == level]
        assert amounts == sorted(amounts, reverse=True)
    assert all(row["vendor"] and row["reason"] and row["item_id"] for row in rows)


@pytest.mark.parametrize("broken", ["control", "list"])
def test_a_failed_run_changes_nothing(practice, monkeypatch, broken):
    runner.run(practice, quiet)
    before = practice.item_list.read_bytes()

    def fail(*args):
        raise RuntimeError("broken on purpose")

    if broken == "control":
        monkeypatch.setattr(ct008_below_approval_limit, "run", fail)
    else:
        monkeypatch.setattr(runner, "safe", fail)
    with pytest.raises(RuntimeError):
        runner.run(practice, quiet)

    assert query(practice, "SELECT count(*) FROM runs") == [(1,)]
    assert query(practice, "SELECT count(*) FROM items") == [(65,)]
    assert practice.item_list.read_bytes() == before


def test_a_control_with_nothing_to_test_is_not_reported_as_passed(port, save_snapshot):
    save_snapshot([line()])
    build(port, report=quiet)
    printed = []
    runner.run(port, printed.append)

    [price_jumps] = [text for text in printed if "Price jumps" in text]
    assert "not run" in price_jumps
    [new_vendors] = [text for text in printed if "new vendors" in text and "CT005  Large" in text]
    assert "not run" not in new_vendors
    assert query(port, "SELECT tested FROM control_results WHERE control_id = 'CT002'") == [(0,)]


def test_the_list_shows_every_name_but_not_every_spelling(port, save_snapshot):
    names = ["ROPE SUPPLY, INC.", "Rope Supply, Inc.", "Harbor Rope"]
    save_snapshot(
        [
            line(vendor_name=name, inv_num=name, dollar_amount="47000", transaction_id=str(number))
            for number, name in enumerate(names)
        ]
    )
    build(port, report=quiet)
    runner.run(port, quiet)

    [row] = [row for row in read_list(port) if row["control"] == "CT008"]
    assert sorted(row["vendor"].split(" / ")) == ["Harbor Rope", "Rope Supply, Inc."]
    assert row["amount"] == "141000.00"


def test_text_that_looks_like_a_formula_is_made_harmless(port, save_snapshot):
    save_snapshot([line(vendor_name='=HYPERLINK("http://example.com")', dollar_amount="140000")])
    build(port, report=quiet)
    runner.run(port, quiet)

    assert {row["vendor"] for row in read_list(port)} == {'\'=HYPERLINK("http://example.com")'}


def test_running_needs_a_current_database(port, save_snapshot, capsys):
    assert cli.main(["run"]) == 1
    assert "no port database yet" in capsys.readouterr().err

    save_snapshot([line()])
    build(port, report=quiet)
    with closing(sqlite3.connect(port.database)) as connection:
        connection.execute("DROP TABLE items")
    with pytest.raises(DataError, match="older version"):
        runner.run(port, quiet)
    assert not port.item_list.exists()


@pytest.mark.parametrize(
    "change",
    [
        "INSERT INTO vendors VALUES ('port:0', '[]', '[]', '2025-01-01')",
        "UPDATE payment_lines SET amount_cents = 0",
        "DELETE FROM items",
        "DROP TABLE items",
    ],
)
def test_a_read_only_database_refuses_every_change(practice, change):
    runner.run(practice, quiet)
    before = practice.database.read_bytes()

    with closing(runner.open_database(practice, read_only=True)) as connection:
        assert connection.execute("SELECT count(*) FROM items").fetchone() == (65,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute(change)

    assert practice.database.read_bytes() == before


def test_run_command(practice, capsys):
    assert cli.main(["run", "--dataset", "practice"]) == 0

    printed = capsys.readouterr().out
    assert "CT001" in printed and "items.csv" in printed
