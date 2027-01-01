"""CT003: work may have been ordered without going through purchasing first."""

import sqlite3

from auditpulse.controls.base import Item, Limits, Result, count, dollars, long_date, select

ID = "CT003"
NAME = "Purchase orders dated long after the invoice"
TESTS = "purchase orders"
LIMITS: Limits = {"over_days_late": 90, "over_cents": 2_500_000}
RULES = {
    "": (
        "the purchase order is dated more than 90 days after its first invoice, and its net "
        "payments are above $25,000."
    )
}
EXPLANATIONS = (
    "an order entered again after the system change, or work done under an existing agreement."
)

LATE = """
SELECT
    *,
    CAST(julianday(po_date) - julianday(first_invoice_date) AS INTEGER) AS days_late
FROM purchase_orders
WHERE system != 'city'
    AND julianday(po_date) - julianday(first_invoice_date) > :over_days_late
    AND net_cents > :over_cents
"""

TESTED = "SELECT count(*) FROM purchase_orders WHERE system != 'city'"

NO_ORDER = """
SELECT count(*) FROM invoices
WHERE system != 'city'
    AND invoice_key NOT IN (SELECT invoice_key FROM payment_lines WHERE po_key IS NOT NULL)
"""


def run(connection: sqlite3.Connection, limits: Limits) -> Result:
    return Result(
        tested=count(connection, TESTED, limits),
        not_testable={"invoices with no purchase order": count(connection, NO_ORDER, limits)},
        items=[late_item(row) for row in select(connection, LATE, limits)],
    )


def late_item(row: dict) -> Item:
    return Item(
        control_id=ID,
        match="",
        vendor_key=row["vendor_key"],
        record_type="purchase_order",
        record_id=row["po_key"],
        related_ids=(),
        amount_cents=row["net_cents"],
        base_severity="MEDIUM",
        reason=(
            f"Order {row['po_num']} is dated {long_date(row['po_date'])}, {row['days_late']} days "
            f"after its first invoice. Its payments total {dollars(row['net_cents'])}."
        ),
        details={
            "po_num": row["po_num"],
            "po_date": row["po_date"],
            "first_invoice_date": row["first_invoice_date"],
            "days_late": row["days_late"],
        },
    )
