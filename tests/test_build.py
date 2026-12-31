import json
import sqlite3
from contextlib import closing

import pytest
from conftest import EMPTY_LINE, line

from auditpulse import cli
from auditpulse.build import build
from auditpulse.clean.payments import DataError


@pytest.fixture
def built(port, save_snapshot):
    """Save lines, build the database, and return a function that queries it."""

    def run(*lines):
        save_snapshot(list(lines))
        build(port, report=lambda text: None)

        def query(sql, *values):
            with closing(sqlite3.connect(port.database)) as connection:
                return connection.execute(sql, values).fetchall()

        return query

    return run


def issues(query, check_id):
    [(count, details)] = query(
        "SELECT issue_count, details FROM quality_results WHERE check_id = ?", check_id
    )
    return count, json.loads(details)


PAYMENTS = "SELECT net_cents, status, first_paid_on, first_posted_cents FROM invoice_payments"


def test_a_line_reaches_every_table(built):
    query = built(
        line(
            dollar_amount="1234.5",
            invoice_due_date="2025-05-01",
            po_num="LAHD1",
            po_date="2025-03-01",
            description="Rope",
            unit_price="411.5",
            quantity="3",
        )
    )

    assert query("SELECT * FROM vendors") == [
        ("port:100", '["100"]', '["Rope Supply, Inc."]', "2025-04-17")
    ]
    assert query("SELECT * FROM invoices") == [
        ("new:100:A-1", "port:100", "new", "A-1", "A1")
        + ("2025-04-01", "2025-05-01", 123450, "2025-04-17")
    ]
    assert query("SELECT * FROM purchase_orders") == [
        ("new:LAHD1:port:100", "LAHD1", "port:100", "new", "2025-03-01", "2025-04-01", 123450)
    ]
    assert query("SELECT amount_cents, description, item_code, quantity FROM payment_lines") == [
        (123450, "Rope", None, 3.0)
    ]
    assert query("SELECT dollar_amount, transaction_date FROM raw_payments") == [
        ("1234.5", "2025-04-17T00:00:00.000")
    ]
    assert query("SELECT row_count, total_cents FROM snapshot") == [(1, 123450)]


def test_a_payment_reversed_and_posted_again_counts_once(built):
    """The pattern behind the identical lines of 30 April 2025."""
    query = built(
        line(),
        line(dollar_amount="-100", transaction_date="2025-04-22"),
        line(dollar_amount="-100", transaction_date="2025-04-30"),
        line(transaction_date="2025-04-30"),
        line(transaction_date="2025-04-30"),
    )

    assert query(PAYMENTS) == [(10000, "paid", "2025-04-17", 10000)]
    assert query("SELECT count(*) FROM payment_lines") == [(5,)]
    assert issues(query, "repeated_lines")[0] == 1
    assert issues(query, "unexplained_repeats") == (0, [])
    assert issues(query, "changed_payments") == (0, [])


def test_a_payment_that_nets_to_zero_is_cancelled(built):
    query = built(line(), line(dollar_amount="-100", payment_status="CANCELLED"))

    assert query(PAYMENTS) == [(0, "cancelled", "2025-04-17", 0)]


def test_a_small_deduction_is_not_a_cancellation(built):
    query = built(line(), line(dollar_amount="-5", payment_status="CANCELLED", inv_dist_line="2"))

    assert query(PAYMENTS) == [(9500, "paid", "2025-04-17", 9500)]


def test_a_negative_payment_is_a_credit(built):
    assert built(line(dollar_amount="-7.25"))(PAYMENTS) == [(-725, "credit", "2025-04-17", -725)]


def test_a_payment_posted_twice_without_a_reversal_is_listed(built):
    query = built(line(), line(transaction_date="2025-06-02"))

    assert query(PAYMENTS) == [(20000, "paid", "2025-04-17", 10000)]
    assert issues(query, "changed_payments") == (
        1,
        [{"invoice_key": "new:100:A-1", "transaction_id": "9001"}],
    )


def test_empty_lines_are_left_out_and_counted(built):
    query = built(line(), EMPTY_LINE, EMPTY_LINE)

    assert query("SELECT count(*) FROM payment_lines") == [(1,)]
    assert query("SELECT count(*) FROM raw_payments") == [(3,)]
    assert issues(query, "empty_lines")[0] == 2
    assert issues(query, "repeated_lines")[0] == 0


def test_one_invoice_paid_under_two_vendor_ids_stays_visible(built):
    query = built(line(), line(vendor_id="200", transaction_id="9002"))

    assert query("SELECT invoice_key, vendor_key, number_cleaned FROM invoices ORDER BY 1") == [
        ("new:100:A-1", "port:100", "A1"),
        ("new:200:A-1", "port:100", "A1"),
    ]


def test_purchase_orders_use_the_earliest_date_and_stay_within_a_system(built):
    order = {"po_num": "55", "po_date": "2025-03-01"}
    query = built(
        line(**order),
        line(**order | {"po_date": "2025-02-01"}, inv_num="A-2", inv_date="2025-01-15"),
        line(**order | {"po_date": "2019-01-01"}, transaction_date="2019-02-01", inv_num="B"),
        line(inv_num="no order"),
    )

    assert query("SELECT system, po_date, first_invoice_date, net_cents FROM purchase_orders") == [
        ("new", "2025-02-01", "2025-01-15", 20000),
        ("old", "2019-01-01", "2025-04-01", 10000),
    ]


def test_payments_dated_before_the_invoice_are_listed(built):
    query = built(line(inv_date="2025-04-18"), line(inv_num="same day", inv_date="2025-04-17"))

    assert issues(query, "paid_before_invoice")[0] == 1


def test_identical_lines_without_a_reversal_stop_the_build(port, save_snapshot):
    save_snapshot([line(), line()])

    with pytest.raises(DataError, match="unexplained_repeats"):
        build(port, report=lambda text: None)

    assert not port.database.exists()


@pytest.mark.parametrize("damage", ["file", "record"])
def test_a_failed_build_leaves_the_old_database(built, port, damage):
    query = built(line())
    if damage == "file":
        path = port.snapshot / "payments_2025.csv"
        path.write_text(path.read_text().replace('"100"', '"900"'))
    else:
        path = port.snapshot / "snapshot.json"
        path.write_text(path.read_text().replace('"total": "100"', '"total": "101"'))

    with pytest.raises(DataError, match="has changed since|source_totals"):
        build(port, report=lambda text: None)

    assert query("SELECT net_cents FROM invoices") == [(10000,)]
    assert sorted(path.name for path in port.folder.iterdir()) == ["auditpulse.db", "snapshot"]


def test_building_again_replaces_the_database(built):
    built(line())

    assert built(line(dollar_amount="3"))("SELECT net_cents FROM invoices") == [(300,)]


def test_build_command(port, save_snapshot, capsys):
    assert cli.main(["build"]) == 1
    assert "auditpulse download" in capsys.readouterr().err

    save_snapshot([line()])
    assert cli.main(["build", "--dataset", "port"]) == 0
    assert "Saved" in capsys.readouterr().out
