"""CT008: spending may be kept just under the level that needs Board approval."""

import sqlite3

from auditpulse.controls.base import Item, Limits, Result, count, dollars, long_date, select

ID = "CT008"
NAME = "Yearly spending just below the approval limit"
TESTS = "vendor years"
# Contracts above $150,000 a year need the Board's approval. The data starts in July 2017, so
# 2018 is its first full year.
LIMITS: Limits = {
    "from_cents": 13_500_000,
    "approval_limit_cents": 15_000_000,
    "first_full_year": 2018,
}
RULES = {
    "": (
        "a vendor's net payments in a calendar year are at least $135,000 and no more than "
        "$150,000."
    )
}
EXPLANATIONS = "steady spending at a similar level every year."

YEARS = """
WITH years AS (
    SELECT
        vendor_key,
        CAST(substr(paid_on, 1, 4) AS INTEGER) AS year,
        sum(amount_cents) AS net_cents,
        count(DISTINCT transaction_id) AS payments
    FROM payment_lines
    WHERE system != 'city'
    GROUP BY vendor_key, year
)
"""

JUST_BELOW = f"""
{YEARS}
SELECT
    *,
    (SELECT max(paid_on) FROM payment_lines WHERE system != 'city') AS data_ends_on
FROM years
WHERE year >= :first_full_year AND net_cents BETWEEN :from_cents AND :approval_limit_cents
"""

TESTED = f"{YEARS} SELECT count(*) FROM years WHERE year >= :first_full_year"
PARTIAL = f"{YEARS} SELECT count(*) FROM years WHERE year < :first_full_year"


def run(connection: sqlite3.Connection, limits: Limits) -> Result:
    partial = f"vendor years before {limits['first_full_year']}, the first full year"
    return Result(
        tested=count(connection, TESTED, limits),
        not_testable={partial: count(connection, PARTIAL, limits)},
        items=[year_item(row, limits) for row in select(connection, JUST_BELOW, limits)],
    )


def year_item(row: dict, limits: Limits) -> Item:
    limit = limits["approval_limit_cents"]
    below = limit - row["net_cents"]
    distance = f"{dollars(below)} below" if below else "exactly at"
    reason = (
        f"Payments in {row['year']} total {dollars(row['net_cents'])}, {distance} the "
        f"{dollars(limit)} limit."
    )
    complete = row["data_ends_on"] >= f"{row['year']}-12-31"
    if not complete:
        reason += f" The data ends on {long_date(row['data_ends_on'])}, so the total may change."
    return Item(
        control_id=ID,
        match="",
        vendor_key=row["vendor_key"],
        record_type="vendor_year",
        record_id=f"{row['vendor_key']}|{row['year']}",
        related_ids=(),
        amount_cents=row["net_cents"],
        base_severity="LOW",
        reason=reason,
        details={
            "year": row["year"],
            "payments": row["payments"],
            "below_limit_cents": below,
            "year_complete": complete,
        },
    )
