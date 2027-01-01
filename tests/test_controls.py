"""Each control against the answer key, the independent rules and small examples."""

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import fields, replace
from datetime import date

import pytest
from conftest import line
from practice_rules import Limits, find_all
from test_practice_set import KEY, expected

from auditpulse.build import build
from auditpulse.config import PORT, PROJECT_ROOT
from auditpulse.controls import (
    ct001_duplicates,
    ct002_price_jumps,
    ct003_late_purchase_orders,
    ct005_new_vendors,
    ct008_below_approval_limit,
)
from auditpulse.controls.base import Item
from auditpulse.controls.runner import CONTROLS

# Which control limit each limit of the independent rules stands for.
SAME_LIMIT = {
    "similar_days": (ct001_duplicates, "similar_within_days"),
    "similar_cents": (ct001_duplicates, "similar_from_cents"),
    "price_rise_basis_points": (ct002_price_jumps, "rise_over_basis_points"),
    "earlier_purchases": (ct002_price_jumps, "earlier_purchases"),
    "order_days": (ct003_late_purchase_orders, "over_days_late"),
    "order_cents": (ct003_late_purchase_orders, "over_cents"),
    "new_vendor_from": (ct005_new_vendors, "new_from"),
    "new_vendor_days": (ct005_new_vendors, "first_days"),
    "new_vendor_cents": (ct005_new_vendors, "over_cents"),
    "year_from_cents": (ct008_below_approval_limit, "from_cents"),
    "year_up_to_cents": (ct008_below_approval_limit, "approval_limit_cents"),
    "first_full_year": (ct008_below_approval_limit, "first_full_year"),
}


def run_all(database, changed=None, **change):
    """Run every control, with one limit of one control changed if asked."""
    with closing(sqlite3.connect(database)) as connection:
        return {
            control.ID: control.run(
                connection, control.LIMITS | (change if control is changed else {})
            )
            for control in CONTROLS
        }


def found(results) -> set[tuple[str, str, int]]:
    items = [item for result in results.values() for item in result.items]
    flagged = {
        (f"{item.control_id} {item.match}".strip(), item.record_id, item.amount_cents)
        for item in items
    }
    assert len(flagged) == len(items), "a record was flagged twice"
    return flagged


def test_the_controls_flag_the_planted_cases_and_nothing_else(practice_database):
    flagged = found(run_all(practice_database))

    assert flagged - expected() == set(), "flagged but not in the answer key"
    assert expected() - flagged == set(), "in the answer key but not flagged"
    assert len(flagged) == 65


def test_the_controls_leave_the_near_misses_alone(practice_database):
    near_misses = {
        (case["control_id"], case["record_id"]) for case in KEY if case["flagged"] == "no"
    }
    flagged = {(name.split()[0], record) for name, record, _ in found(run_all(practice_database))}

    assert len(near_misses) == 30
    assert near_misses & flagged == set()


def test_every_limit_is_compared_with_the_independent_rules():
    assert set(SAME_LIMIT) == {field.name for field in fields(Limits)}
    assert {(control.ID, name) for control, name in SAME_LIMIT.values()} == {
        (control.ID, name) for control in CONTROLS for name in control.LIMITS
    }
    for name, (control, limit) in SAME_LIMIT.items():
        assert as_control_limit(name, getattr(Limits(), name)) == control.LIMITS[limit]


def as_control_limit(name, value):
    return date.fromordinal(value).isoformat() if name == "new_vendor_from" else value


@pytest.mark.parametrize("step", [-1, 1])
@pytest.mark.parametrize("name", SAME_LIMIT)
def test_controls_and_independent_rules_agree_when_a_limit_moves(practice_database, name, step):
    control, limit = SAME_LIMIT[name]
    moved = getattr(Limits(), name) + step

    flagged = found(run_all(practice_database, control, **{limit: as_control_limit(name, moved)}))

    assert flagged == find_all(practice_database, replace(Limits(), **{name: moved}))
    assert flagged != expected()


@pytest.mark.parametrize("control", CONTROLS, ids=lambda control: control.ID)
def test_each_control_states_its_rules_as_the_docs_do(control, practice_database):
    guide = (PROJECT_ROOT / "docs" / "controls.md").read_text(encoding="utf-8")
    [section] = [part for part in guide.split("\n## ") if part.startswith(control.ID)]
    points = dict(re.findall(r"^- \*\*(.+?):\*\* (.+?)(?: \*\*Base severity.*)?$", section, re.M))
    names = {
        "": "Rule",
        "exact": "Exact match",
        "similar": "Similar",
        "posted_twice": "Posted twice",
    }

    assert control.RULES == {match: points[names[match]] for match in control.RULES}
    assert control.EXPLANATIONS == points["Could be explained by"]
    items = run_all(practice_database)[control.ID].items
    assert {item.match for item in items} == set(control.RULES)


def port_is_built() -> bool:
    if not PORT.database.exists():
        return False
    with closing(sqlite3.connect(PORT.database)) as connection:
        return bool(connection.execute("PRAGMA table_info(items)").fetchall())


@pytest.mark.skipif(not port_is_built(), reason="needs the port data")
def test_controls_and_independent_rules_agree_on_the_port_data():
    flagged = found(run_all(PORT.database))

    # Compare counts first, so that a failure doesn't print real vendors.
    differences = flagged ^ find_all(PORT.database)
    assert len(differences) == 0
    assert len(flagged) > 0


def test_every_item_explains_itself_and_points_to_real_records(practice_database):
    with closing(sqlite3.connect(practice_database)) as connection:
        known = {
            row[0]
            for sql in (
                "SELECT invoice_key || '|' || transaction_id FROM invoice_payments",
                "SELECT invoice_key FROM invoices",
                "SELECT line_id FROM payment_lines",
                "SELECT po_key FROM purchase_orders",
                "SELECT vendor_key FROM vendors",
                "SELECT vendor_key || '|' || substr(paid_on, 1, 4) FROM payment_lines",
            )
            for row in connection.execute(sql)
        }
    for result in run_all(practice_database).values():
        for item in result.items:
            assert {item.vendor_key, item.record_id, *item.related_ids} <= known
            assert item.record_id not in item.related_ids
            assert item.reason.endswith(".") and "None" not in item.reason
            assert json.loads(json.dumps(item.details)) == item.details
            has_related = item.match in ("exact", "similar") or item.control_id == "CT002"
            assert bool(item.related_ids) == has_related


def test_every_record_is_either_tested_or_not_testable(practice_database):
    def rows(sql):
        with closing(sqlite3.connect(practice_database)) as connection:
            return connection.execute(sql).fetchone()[0]

    results = run_all(practice_database)
    covered = {
        name: result.tested + sum(result.not_testable.values()) for name, result in results.items()
    }
    port = "FROM payment_lines WHERE system != 'city'"
    assert covered["CT002"] == rows(f"SELECT count(*) {port} AND amount_cents > 0")
    assert covered["CT005"] == rows(f"SELECT count(DISTINCT vendor_key) {port}")
    assert covered["CT008"] == rows(
        f"SELECT count(DISTINCT vendor_key || substr(paid_on, 1, 4)) {port}"
    )
    assert results["CT003"].tested == rows(
        "SELECT count(*) FROM purchase_orders WHERE system != 'city'"
    )


def item(cents=1_000_000, base="MEDIUM", **changes) -> Item:
    values = {
        "control_id": "CT001",
        "match": "exact",
        "vendor_key": "port:1",
        "record_type": "invoice",
        "record_id": "old:1:A",
        "related_ids": (),
        "amount_cents": cents,
        "base_severity": base,
        "reason": "",
        "details": {},
    }
    return Item(**values | changes)


@pytest.mark.parametrize(
    ("base", "cents", "severity"),
    [
        ("MEDIUM", 499_999, "LOW"),
        ("MEDIUM", 500_000, "MEDIUM"),
        ("MEDIUM", 9_999_999, "MEDIUM"),
        ("MEDIUM", 10_000_000, "HIGH"),
        ("HIGH", 10_000_000, "HIGH"),
        ("HIGH", 499_999, "MEDIUM"),
        ("LOW", 499_999, "LOW"),
        ("LOW", 10_000_000, "MEDIUM"),
    ],
)
def test_severity_depends_on_the_amount(base, cents, severity):
    assert item(cents, base).severity == severity


def test_item_ids_depend_only_on_the_control_match_and_record():
    same = item(cents=5, base="LOW", vendor_key="port:2", reason="Other.")

    assert item().item_id == same.item_id == "CT001-73a4c87b7d"
    others = [item(control_id="CT002"), item(match="similar"), item(record_id="old:1:B")]
    assert len({other.item_id for other in [item(), *others]}) == 4


@pytest.fixture
def results(port, save_snapshot):
    """Return a function that builds a database from a few lines and runs the controls."""

    def run(*lines):
        save_snapshot(list(lines))
        build(port, report=lambda text: None)
        return run_all(port.database)

    return run


def test_each_repeat_of_an_invoice_lists_the_earlier_payments(results):
    days = {"1": "2025-04-17", "2": "2025-05-20", "3": "2025-06-24"}
    items = results(
        *(line(transaction_id=number, transaction_date=day) for number, day in days.items())
    )["CT001"].items

    first, second, third = (f"new:100:A-1|{number}" for number in days)
    assert {found.record_id: found.related_ids for found in items} == {
        second: (first,),
        third: (first, second),
    }
    assert items[0].reason == (
        "Invoice A-1 was paid for $100.00 on 20 May 2025. "
        "The same number and amount was first paid on 17 April 2025."
    )


def test_a_payment_reversed_and_posted_twice_more_is_flagged_once(results):
    """The port has one of these. It still adds up to twice the first posting."""
    [found] = results(
        line(transaction_date="2025-04-28"),
        line(transaction_date="2025-04-30", dollar_amount="-100"),
        line(transaction_date="2025-05-01"),
        line(transaction_date="2026-04-01"),
    )["CT001"].items

    assert (found.match, found.amount_cents) == ("posted_twice", 10_000)
    assert found.reason == (
        "Payment 9001 for invoice A-1 was posted for $100.00 on 28 April 2025. "
        "It now totals twice that, and was last posted on 1 April 2026."
    )


def test_similar_invoices_are_described_by_their_dates(results):
    def reason(second_date):
        [found] = results(
            line(dollar_amount="2000"),
            line(dollar_amount="2000", inv_num="A-2", inv_date=second_date, transaction_id="2"),
        )["CT001"].items
        assert (found.match, found.record_id) == ("similar", "new:100:A-2")
        return found.reason

    assert reason("2025-04-01") == (
        "Invoices A-1 and A-2 are both for $2,000.00, both dated 1 April 2025."
    )
    assert reason("2025-04-08") == (
        "Invoices A-1 and A-2 are both for $2,000.00, dated 1 April 2025 and 8 April 2025."
    )


def purchases(*prices, text="Rope"):
    return [
        line(
            inv_num=f"P-{number}",
            transaction_id=str(number),
            transaction_date=f"2025-{number:02}-10",
            inv_date=f"2025-{number:02}-01",
            item_code="55.0",
            unit_of_measure="FT",
            unit_price=price,
            quantity="2",
            dollar_amount=str(round(float(price) * 2, 2)),
            description=text,
        )
        for number, price in enumerate(prices, 1)
    ]


def test_a_price_jump_is_explained(results):
    result = results(*purchases("1.25", "1.5", "0.055", "2.5"))["CT002"]

    [found] = result.items
    assert (found.amount_cents, len(found.related_ids)) == (250, 3)
    assert found.reason == (
        "Item 55.0 cost $2.50 per FT on 10 April 2025, 100.0% above the median of $1.25 "
        "for 3 earlier purchases."
    )
    assert (result.tested, result.not_testable) == (1, {"fewer than 3 earlier purchases": 3})


def test_small_prices_keep_their_decimals():
    assert [ct002_price_jumps.price(value) for value in (1250, 2.5, 0.055, 0.0123)] == [
        "$1,250.00",
        "$2.50",
        "$0.055",
        "$0.0123",
    ]


def test_fuel_is_left_out_and_counted(results):
    result = results(*purchases("1", "1", "1", "9", text="Red Diesel, bulk"))["CT002"]

    assert (result.tested, result.items) == (0, [])
    assert result.not_testable == {"fuel, which follows market prices": 4}


def test_an_unfinished_year_says_so(results):
    """The first vendor's 2025 is complete because a later payment exists. Its 2026 isn't."""
    items = results(
        line(dollar_amount="150000"),
        line(dollar_amount="140000", inv_num="B", transaction_date="2026-02-03"),
    )["CT008"].items

    assert sorted(found.reason for found in items) == [
        "Payments in 2025 total $150,000.00, exactly at the $150,000.00 limit.",
        "Payments in 2026 total $140,000.00, $10,000.00 below the $150,000.00 limit. "
        "The data ends on 3 February 2026, so the total may change.",
    ]


def test_the_city_system_is_never_tested(results):
    for result in results(line(data_source="FMS", dollar_amount="140000")).values():
        assert (result.tested, result.items) == (0, [])
