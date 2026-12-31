"""Damage the cleaned tables one at a time and confirm that the right check notices."""

import pytest
from conftest import line

from auditpulse.build import make_tables
from auditpulse.clean.payments import read_snapshot
from auditpulse.quality.checks import run_checks


@pytest.fixture
def cleaned(port, save_snapshot):
    order = {"po_num": "LAHD1", "po_date": "2025-03-01"}
    save_snapshot([line(**order), line(inv_num="B", fiscal_year="2026", dollar_amount="0.5")])
    raw, record = read_snapshot(port.snapshot)
    return raw, *make_tables(raw), record


def failed(raw, lines, tables, record):
    return [check.check_id for check in run_checks(raw, lines, tables, record) if check.failed]


def test_good_data_passes(cleaned):
    assert failed(*cleaned) == []


def test_errors_that_cancel_out_between_years_are_caught(cleaned):
    raw, lines, tables, record = cleaned
    record["years"][0]["total"], record["years"][1]["total"] = "100.5", "0"

    assert failed(raw, lines, tables, record) == ["source_totals"]


def test_a_year_missing_from_the_files_is_caught(cleaned):
    raw, lines, tables, record = cleaned
    record["years"].append({"fiscal_year": 2027, "row_count": 1, "total": "0"})

    assert failed(raw, lines, tables, record) == ["source_totals"]


def test_a_line_lost_while_cleaning_is_caught(cleaned):
    raw, lines, tables, record = cleaned

    assert "lines_accounted_for" in failed(raw, lines.iloc[1:], tables, record)


def test_a_changed_amount_is_caught(cleaned):
    raw, lines, tables, record = cleaned
    lines.loc[0, "amount_cents"] += 1

    assert "lines_accounted_for" in failed(raw, lines, tables, record)


@pytest.mark.parametrize("table", ["invoices", "invoice_payments", "purchase_orders"])
def test_a_table_with_the_wrong_total_is_caught(cleaned, table):
    raw, lines, tables, record = cleaned
    tables[table] = tables[table].iloc[1:]

    assert "table_totals" in failed(raw, lines, tables, record)


@pytest.mark.parametrize("table", ["vendors", "invoices"])
def test_a_line_without_its_record_is_caught(cleaned, table):
    raw, lines, tables, record = cleaned
    tables[table] = tables[table].iloc[:0]

    assert "links" in failed(raw, lines, tables, record)
