import pandas as pd
import pytest
from conftest import line

from auditpulse.clean.payments import DataError, clean_lines, clean_number, line_ids


def raw(*lines):
    frame = pd.DataFrame(list(lines), dtype=str)
    frame.insert(0, "line_id", line_ids(frame))
    return frame


@pytest.mark.parametrize(
    ("text", "cents"),
    [("36", 3600), ("189.6", 18960), ("0.07", 7), ("-0.05", -5), ("-12.5", -1250)]
    + [("0", 0), ("1.1", 110), ("90071992547409.91", 9007199254740991)],
)
def test_amounts_become_exact_cents(text, cents):
    assert clean_lines(raw(line(dollar_amount=text)))["amount_cents"].tolist() == [cents]


@pytest.mark.parametrize(
    ("column", "value"),
    [("dollar_amount", value) for value in ("abc", "1.234", "1e3", "1,000", "")]
    + [("transaction_date", ""), ("transaction_date", "17/04/2025"), ("inv_date", "2025-02-30")]
    + [("inv_num", ""), ("vendor_id", ""), ("data_source", "OTHER"), ("quantity", "three")],
)
def test_values_that_cannot_be_read_stop_the_build(column, value):
    with pytest.raises(DataError, match=f"^{column} .* on 1 lines"):
        clean_lines(raw(line(), line(**{column: value})))


def test_an_order_number_needs_a_date():
    with pytest.raises(DataError, match="po_date is missing"):
        clean_lines(raw(line(po_num="LAHD1")))


@pytest.mark.parametrize(
    ("source", "paid_on", "system"),
    [
        ("HARBOR-ERP", "2024-09-30", "old"),
        ("HARBOR-ERP", "2024-10-01", "new"),
        ("FMS", "2024-09-30", "city"),
        ("FMS", "2024-10-01", "city"),
    ],
)
def test_each_line_records_its_system(source, paid_on, system):
    lines = clean_lines(raw(line(data_source=source, transaction_date=paid_on)))

    assert lines["system"].tolist() == [system]


def test_line_ids_do_not_depend_on_the_order_of_lines():
    first, second = line(), line(inv_num="B")
    ids = raw(first, second, first)["line_id"].tolist()

    assert raw(second, first)["line_id"].tolist() == [ids[1], ids[0]]
    assert ids[2] == f"{ids[0]}-2"


def test_invoice_numbers_are_cleaned():
    numbers = pd.Series(["INV-0012", "00-12 a", "inv 0012", "000", "--"])

    assert clean_number(numbers).tolist() == ["INV0012", "12A", "INV0012", "000", "--"]
