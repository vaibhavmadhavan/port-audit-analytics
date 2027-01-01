"""CT005: a vendor received large sums before it had a track record."""

import sqlite3

from auditpulse.controls.base import Item, Limits, Result, count, dollars, long_date, select

ID = "CT005"
NAME = "Large early payments to new vendors"
TESTS = "new vendors"
# The data starts in July 2017. Vendors seen in its first year may not be new.
LIMITS: Limits = {"new_from": "2018-07-01", "first_days": 30, "over_cents": 10_000_000}
RULES = {
    "": (
        "a vendor first paid on or after 1 July 2018 receives more than $100,000 in total within "
        "30 days of its first payment."
    )
}
EXPLANATIONS = "grants, government bodies, or a renamed company."

STARTS = """
WITH starts AS (
    SELECT vendor_key, min(paid_on) AS first_paid_on
    FROM payment_lines
    WHERE system != 'city'
    GROUP BY vendor_key
)
"""

LARGE = f"""
{STARTS}
SELECT
    vendor_key,
    first_paid_on,
    sum(amount_cents) AS early_cents,
    count(DISTINCT transaction_id) AS payments
FROM starts
JOIN payment_lines USING (vendor_key)
WHERE system != 'city'
    AND first_paid_on >= :new_from
    AND julianday(paid_on) - julianday(first_paid_on) < :first_days
GROUP BY vendor_key
HAVING early_cents > :over_cents
"""

TESTED = f"{STARTS} SELECT count(*) FROM starts WHERE first_paid_on >= :new_from"
NOT_NEW = f"{STARTS} SELECT count(*) FROM starts WHERE first_paid_on < :new_from"


def run(connection: sqlite3.Connection, limits: Limits) -> Result:
    not_new = f"vendors first paid before {long_date(limits['new_from'])}"
    return Result(
        tested=count(connection, TESTED, limits),
        not_testable={not_new: count(connection, NOT_NEW, limits)},
        items=[new_vendor_item(row, limits) for row in select(connection, LARGE, limits)],
    )


def new_vendor_item(row: dict, limits: Limits) -> Item:
    return Item(
        control_id=ID,
        match="",
        vendor_key=row["vendor_key"],
        record_type="vendor",
        record_id=row["vendor_key"],
        related_ids=(),
        amount_cents=row["early_cents"],
        base_severity="MEDIUM",
        reason=(
            f"First paid on {long_date(row['first_paid_on'])}, and received "
            f"{dollars(row['early_cents'])} in its first {limits['first_days']} days."
        ),
        details={"first_paid_on": row["first_paid_on"], "payments": row["payments"]},
    )
