"""CT002: a vendor's price for an item rose sharply."""

import sqlite3
from collections import defaultdict
from decimal import Decimal
from statistics import median

from auditpulse.controls.base import Item, Limits, Result, long_date, select

ID = "CT002"
NAME = "Price jumps"
TESTS = "purchases"
LIMITS: Limits = {"rise_over_basis_points": 2_500, "earlier_purchases": 3}
RULES = {
    "": (
        "the unit price is more than 25% above the median of at least 3 earlier purchases of the "
        "same item, unit and vendor."
    )
}
EXPLANATIONS = "a different specification under the same item code."

# Fuel prices follow the market.
PURCHASES = """
SELECT
    *,
    CASE
        WHEN item_code IS NULL THEN 'no item code'
        WHEN coalesce(unit_price, 0) <= 0 OR coalesce(quantity, 0) <= 0
            THEN 'no unit price or quantity'
        WHEN description LIKE '%fuel%'
            OR description LIKE '%diesel%'
            OR description LIKE '%gasoline%'
            OR description LIKE '%unleaded%'
            THEN 'fuel, which follows market prices'
    END AS problem
FROM payment_lines
WHERE system != 'city' AND amount_cents > 0
ORDER BY paid_on, line_id
"""


def run(connection: sqlite3.Connection, limits: Limits) -> Result:
    not_testable: dict[str, int] = defaultdict(int)
    purchases = defaultdict(list)
    for row in select(connection, PURCHASES, limits):
        if row["problem"]:
            not_testable[row["problem"]] += 1
        else:
            row["price"] = Decimal(str(row["unit_price"]))
            purchases[row["vendor_key"], row["item_code"], row["unit"]].append(row)

    tested, items = 0, []
    few = f"fewer than {limits['earlier_purchases']} earlier purchases"
    for rows in purchases.values():
        for row in rows:
            earlier = [other for other in rows if other["paid_on"] < row["paid_on"]]
            if len(earlier) < limits["earlier_purchases"]:
                not_testable[few] += 1
                continue
            tested += 1
            usual = median(other["price"] for other in earlier)
            if (row["price"] - usual) * 10_000 > usual * limits["rise_over_basis_points"]:
                items.append(price_item(row, usual, earlier))
    return Result(tested, dict(not_testable), items)


def price_item(row: dict, usual: Decimal, earlier: list[dict]) -> Item:
    rise = (row["price"] / usual - 1) * 100
    unit = f" per {row['unit']}" if row["unit"] else ""
    return Item(
        control_id=ID,
        match="",
        vendor_key=row["vendor_key"],
        record_type="payment_line",
        record_id=row["line_id"],
        related_ids=tuple(other["line_id"] for other in earlier),
        amount_cents=round((row["price"] - usual) * Decimal(str(row["quantity"])) * 100),
        base_severity="LOW",
        reason=(
            f"Item {row['item_code']} cost {price(row['price'])}{unit} on "
            f"{long_date(row['paid_on'])}, {rise:,.1f}% above the median of {price(usual)} for "
            f"{len(earlier)} earlier purchases."
        ),
        details={
            "description": row["description"],
            "item_code": row["item_code"],
            "unit": row["unit"],
            "quantity": row["quantity"],
            "unit_price": float(row["price"]),
            "median_earlier_price": float(usual),
            "paid_on": row["paid_on"],
        },
    )


def price(value: Decimal) -> str:
    """Show cents, and up to two more decimals for very small prices."""
    text = f"{value:,.4f}"
    return "$" + (text[:-2] if text.endswith("00") else text.rstrip("0"))
