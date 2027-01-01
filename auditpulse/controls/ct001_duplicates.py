"""CT001: the same work may have been paid for twice."""

import json
import sqlite3

from auditpulse.controls.base import Item, Limits, Result, count, dollars, long_date, select

ID = "CT001"
NAME = "Possible duplicate payments"
TESTS = "payments"
LIMITS: Limits = {"similar_from_cents": 100_000, "similar_within_days": 7}
RULES = {
    "exact": (
        "the same vendor, cleaned invoice number and amount appear in more than one payment, and "
        "none of them was cancelled. A cancelled payment is one that nets to zero, because the "
        "source's own label is unreliable."
    ),
    "similar": (
        "a vendor has exactly two invoices for the same total of $1,000 or more, with different "
        "numbers and dates no more than 7 days apart."
    ),
    "posted_twice": (
        "one payment ID was posted in full on two dates, so its net is exactly twice its first "
        "posting."
    ),
}
EXPLANATIONS = (
    "separate jobs at the same price, shown in the descriptions, or a check that was reissued."
)

# The same vendor, cleaned invoice number and amount in more than one payment.
EXACT = """
WITH matching AS (
    SELECT
        p.*,
        i.invoice_number,
        first_value(p.first_paid_on) OVER same AS earlier_paid_on,
        json_group_array(p.invoice_key || '|' || p.transaction_id) OVER (
            same ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS earlier,
        row_number() OVER same AS position
    FROM invoice_payments p
    JOIN invoices i USING (invoice_key)
    WHERE i.system != 'city' AND p.status = 'paid'
    WINDOW same AS (
        PARTITION BY p.vendor_key, i.number_cleaned, p.net_cents
        ORDER BY p.first_paid_on, p.transaction_id, p.invoice_key
    )
)
SELECT * FROM matching WHERE position > 1
"""

# Exactly two invoices for the same total, close together, under different numbers.
SIMILAR = """
WITH matching AS (
    SELECT
        *,
        count(*) OVER (PARTITION BY vendor_key, net_cents) AS invoices,
        lag(invoice_key) OVER same AS earlier_key,
        lag(invoice_number) OVER same AS earlier_number,
        lag(number_cleaned) OVER same AS earlier_cleaned,
        lag(invoice_date) OVER same AS earlier_date
    FROM invoices
    WHERE system != 'city' AND net_cents >= :similar_from_cents
    WINDOW same AS (PARTITION BY vendor_key, net_cents ORDER BY invoice_date, invoice_key)
)
SELECT *, CAST(julianday(invoice_date) - julianday(earlier_date) AS INTEGER) AS days_apart
FROM matching
WHERE invoices = 2
    AND number_cleaned != earlier_cleaned
    AND julianday(invoice_date) - julianday(earlier_date) <= :similar_within_days
"""

# One payment that adds up to exactly twice its first posting.
POSTED_TWICE = """
SELECT p.*, i.invoice_number, max(l.paid_on) AS last_posted_on
FROM invoice_payments p
JOIN invoices i USING (invoice_key)
JOIN payment_lines l USING (invoice_key, transaction_id)
WHERE i.system != 'city' AND p.net_cents > 0 AND p.net_cents = 2 * p.first_posted_cents
GROUP BY p.invoice_key, p.transaction_id
"""

TESTED = """
SELECT count(*) FROM invoice_payments JOIN invoices USING (invoice_key)
WHERE system != 'city' AND status = 'paid'
"""


def run(connection: sqlite3.Connection, limits: Limits) -> Result:
    items = [
        *map(exact_item, select(connection, EXACT, limits)),
        *map(similar_item, select(connection, SIMILAR, limits)),
        *map(posted_twice_item, select(connection, POSTED_TWICE, limits)),
    ]
    return Result(count(connection, TESTED, limits), {}, items)


def exact_item(row: dict) -> Item:
    return Item(
        control_id=ID,
        match="exact",
        vendor_key=row["vendor_key"],
        record_type="invoice_payment",
        record_id=f"{row['invoice_key']}|{row['transaction_id']}",
        related_ids=tuple(json.loads(row["earlier"])),
        amount_cents=row["net_cents"],
        base_severity="HIGH",
        reason=(
            f"Invoice {row['invoice_number']} was paid for {dollars(row['net_cents'])} on "
            f"{long_date(row['first_paid_on'])}. The same number and amount was first paid on "
            f"{long_date(row['earlier_paid_on'])}."
        ),
        details={
            "invoice_number": row["invoice_number"],
            "paid_on": row["first_paid_on"],
            "first_paid_on": row["earlier_paid_on"],
        },
    )


def similar_item(row: dict) -> Item:
    dates = f"dated {long_date(row['earlier_date'])} and {long_date(row['invoice_date'])}"
    if row["days_apart"] == 0:
        dates = f"both dated {long_date(row['invoice_date'])}"
    return Item(
        control_id=ID,
        match="similar",
        vendor_key=row["vendor_key"],
        record_type="invoice",
        record_id=row["invoice_key"],
        related_ids=(row["earlier_key"],),
        amount_cents=row["net_cents"],
        base_severity="MEDIUM",
        reason=(
            f"Invoices {row['earlier_number']} and {row['invoice_number']} are both for "
            f"{dollars(row['net_cents'])}, {dates}."
        ),
        details={
            "invoice_number": row["invoice_number"],
            "invoice_date": row["invoice_date"],
            "earlier_invoice_number": row["earlier_number"],
            "earlier_invoice_date": row["earlier_date"],
            "days_apart": row["days_apart"],
        },
    )


def posted_twice_item(row: dict) -> Item:
    return Item(
        control_id=ID,
        match="posted_twice",
        vendor_key=row["vendor_key"],
        record_type="invoice_payment",
        record_id=f"{row['invoice_key']}|{row['transaction_id']}",
        related_ids=(),
        amount_cents=row["first_posted_cents"],
        base_severity="MEDIUM",
        reason=(
            f"Payment {row['transaction_id']} for invoice {row['invoice_number']} was posted for "
            f"{dollars(row['first_posted_cents'])} on {long_date(row['first_paid_on'])}. It now "
            f"totals twice that, and was last posted on {long_date(row['last_posted_on'])}."
        ),
        details={
            "invoice_number": row["invoice_number"],
            "first_posted_on": row["first_paid_on"],
            "last_posted_on": row["last_posted_on"],
            "net_cents": row["net_cents"],
        },
    )
