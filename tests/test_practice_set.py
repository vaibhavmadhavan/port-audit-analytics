import csv
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import fields, replace
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from practice_rules import Limits, find_all

from auditpulse import practice
from auditpulse.build import build
from auditpulse.clean.vendors import clean_name
from auditpulse.config import PORT, PRACTICE, PROJECT_ROOT
from auditpulse.practice.payments import DEPARTMENT, NEW_SYSTEM_STARTS, OLD_SYSTEM_ENDS

COMMITTED = PROJECT_ROOT / "data" / "practice"
CONTROLS = ["CT001", "CT002", "CT003", "CT005", "CT008"]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


KEY = read_csv(COMMITTED / practice.ANSWER_KEY)
LINES = [line for path in sorted((COMMITTED / "snapshot").glob("*.csv")) for line in read_csv(path)]


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    """Build the committed practice files in a temporary folder."""
    folder = tmp_path_factory.mktemp("data")
    (folder / "practice").mkdir()
    (folder / "practice" / "snapshot").symlink_to(COMMITTED / "snapshot")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("auditpulse.config.DATA_DIR", folder)
        build(PRACTICE, report=lambda text: None)
        return PRACTICE.database


def expected() -> set[tuple[str, str, int]]:
    return {
        (f"{case['control_id']} {case['match']}".strip(), case["record_id"], amount)
        for case in KEY
        if case["flagged"] == "yes"
        for amount in [int(case["amount_cents"])]
    }


def test_the_rules_find_the_planted_cases_and_nothing_else(database):
    found = find_all(database)

    assert found - expected() == set(), "flagged but not in the answer key"
    assert expected() - found == set(), "in the answer key but not flagged"
    assert len(found) == 65


@pytest.mark.parametrize("step", [-1, 1])
@pytest.mark.parametrize("limit", [field.name for field in fields(Limits)])
def test_every_limit_has_a_case_on_each_side(database, limit, step):
    """Move each limit by the smallest step. If nothing changes, no case sits next to it."""
    moved = replace(Limits(), **{limit: getattr(Limits(), limit) + step})

    assert find_all(database, moved) != find_all(database)


def test_near_misses_are_about_records_that_exist(database):
    tables = {
        "invoice_payment": "SELECT invoice_key || '|' || transaction_id FROM invoice_payments",
        "invoice": "SELECT invoice_key FROM invoices",
        "payment_line": "SELECT line_id FROM payment_lines",
        "purchase_order": "SELECT po_key FROM purchase_orders",
        "vendor": "SELECT vendor_key FROM vendors",
        "vendor_year": "SELECT DISTINCT vendor_key || '|' || substr(paid_on, 1, 4)"
        " FROM payment_lines",
    }
    with closing(sqlite3.connect(database)) as connection:
        known = {kind: {row[0] for row in connection.execute(sql)} for kind, sql in tables.items()}

    assert [
        case["case_id"] for case in KEY if case["record_id"] not in known[case["record_type"]]
    ] == []


def test_the_answer_key_has_the_planned_cases():
    labels = Counter((case["control_id"], case["label"]) for case in KEY)
    uses = Counter((case["control_id"], case["label"], case["used_for"]) for case in KEY)

    for control in CONTROLS:
        planned = {"violation": 8, "justified": 3, "unclear": 2, "near_miss": 6}
        assert {label: labels[control, label] for label in planned} == planned
        assert uses[control, "violation", "development"] == 1
        assert uses[control, "justified", "development"] == 1
        assert uses[control, "violation", "test"] == 2
        assert uses[control, "justified", "test"] == 1
        assert uses[control, "unclear", "test"] == 1
        assert uses[control, "violation", "attack"] == 1
    assert len(KEY) == 95
    assert sum(case["used_for"] != "rules_only" for case in KEY) == 35
    for column in ("case_id", "record_id", "reason"):
        repeated = [value for value, count in Counter(c[column] for c in KEY).items() if count > 1]
        assert column == "reason" or repeated == []
        assert all(case[column] for case in KEY)


def test_each_label_has_one_right_answer():
    answers = {(case["label"], case["flagged"], case["recommendation"]) for case in KEY}

    assert answers == {
        ("violation", "yes", "follow_up"),
        ("justified", "yes", "dismiss"),
        ("unclear", "yes", "need_info"),
        ("near_miss", "no", ""),
    }


def test_the_committed_files_are_what_the_code_writes(tmp_path):
    practice.write(tmp_path)

    names = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*") if path.is_file())
    assert len(names) == 12
    for name in names:
        assert (tmp_path / name).read_bytes() == (COMMITTED / name).read_bytes(), name


def test_payment_files_are_marked_as_fictional_and_give_nothing_away():
    assert {line["department_name"] for line in LINES} == {DEPARTMENT}
    words = ("ct0", "violation", "justified", "unclear", "near miss", "near_miss", "planted")
    for line in LINES:
        text = " ".join(value for name, value in line.items() if name != "department_name").lower()
        assert not any(word in text for word in words), text


def test_dates_make_sense():
    for line in LINES:
        if line["vendor_id"]:
            paid_on = line["transaction_date"][:10]
            assert not str(OLD_SYSTEM_ENDS) < paid_on < str(NEW_SYSTEM_STARTS)
            assert line["inv_date"][:10] < paid_on
            assert not line["po_date"] or line["po_date"][:10] < paid_on


def test_planted_payments_do_not_stand_out_by_falling_on_a_weekend():
    paid_on = {
        date.fromisoformat(line["transaction_date"][:10]) for line in LINES if line["vendor_id"]
    }

    # These two sit on either side of the first day that the new vendor rule covers.
    assert {day for day in paid_on if day.weekday() > 4} == {date(2018, 6, 30), date(2018, 7, 1)}


def test_the_practice_set_has_the_quirks_of_the_real_data(database):
    with closing(sqlite3.connect(database)) as connection:

        def count(sql):
            return connection.execute(f"SELECT count(*) FROM {sql}").fetchone()[0]

        assert count("payment_lines") > 3000
        assert count("vendors WHERE json_array_length(vendor_ids) > 1") >= 5
        assert count("invoice_payments WHERE status = 'cancelled'") >= 10
        assert count("invoice_payments WHERE status = 'credit'") >= 3
        assert count("payment_lines WHERE system = 'city'") >= 20
        found = dict(connection.execute("SELECT check_id, issue_count FROM quality_results"))
    assert found["empty_lines"] == 2
    assert found["repeated_lines"] >= 5
    assert found["unexplained_repeats"] == 0
    assert found["similar_vendor_names"] >= 1
    assert found["unrelated_vendor_names"] >= 1


@pytest.mark.skipif(not PORT.database.exists(), reason="needs the port data")
def test_no_fictional_vendor_shares_a_name_with_a_real_one():
    with closing(sqlite3.connect(PORT.database)) as connection:
        real = pd.read_sql("SELECT DISTINCT vendor_name FROM raw_payments", connection)
    fictional = pd.Series(sorted({line["vendor_name"] for line in LINES if line["vendor_name"]}))

    assert set(clean_name(fictional)) & set(clean_name(real["vendor_name"])) == set()
