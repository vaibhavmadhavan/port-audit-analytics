"""The five phase 1 rules in slow, plain Python, to check the answer key.

This is written separately from the real controls on purpose. If a planted case, a control or the
wording in docs/controls.md is wrong, the two disagree. Each limit can be changed, so that tests
can prove there is a case on both sides of it.
"""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median

FUEL_WORDS = ("FUEL", "DIESEL", "GASOLINE", "UNLEADED")


@dataclass(frozen=True)
class Limits:
    similar_days: int = 7
    similar_cents: int = 100_000
    price_rise_basis_points: int = 2_500
    earlier_purchases: int = 3
    order_days: int = 90
    order_cents: int = 2_500_000
    new_vendor_from: int = date(2018, 7, 1).toordinal()
    new_vendor_days: int = 30
    new_vendor_cents: int = 10_000_000
    year_from_cents: int = 13_500_000
    year_up_to_cents: int = 15_000_000
    first_full_year: int = 2018


def read(database: Path, sql: str) -> list[sqlite3.Row]:
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


def day(text: str) -> int:
    return date.fromisoformat(text).toordinal()


def find_all(database: Path, limits: Limits = Limits()) -> set[tuple[str, str, int]]:
    """Return (control and match, record ID, amount in cents) for everything the rules flag."""
    rules = [exact, similar, posted_twice, price_jumps, late_orders, new_vendors, below_limit]
    return {item for rule in rules for item in rule(database, limits)}


def exact(database, limits):
    groups = defaultdict(list)
    for row in read(
        database,
        "SELECT p.*, i.number_cleaned FROM invoice_payments p JOIN invoices i USING (invoice_key)"
        " WHERE i.system != 'city' AND p.status = 'paid'",
    ):
        groups[row["vendor_key"], row["number_cleaned"], row["net_cents"]].append(row)
    for rows in groups.values():
        rows.sort(key=lambda row: (row["first_paid_on"], row["transaction_id"]))
        for row in rows[1:]:
            record = f"{row['invoice_key']}|{row['transaction_id']}"
            yield "CT001 exact", record, row["net_cents"]


def similar(database, limits):
    groups = defaultdict(list)
    for row in read(database, "SELECT * FROM invoices WHERE system != 'city'"):
        if row["net_cents"] >= limits.similar_cents:
            groups[row["vendor_key"], row["net_cents"]].append(row)
    for rows in groups.values():
        if len(rows) == 2 and rows[0]["number_cleaned"] != rows[1]["number_cleaned"]:
            first, second = sorted(rows, key=lambda row: (row["invoice_date"], row["invoice_key"]))
            if day(second["invoice_date"]) - day(first["invoice_date"]) <= limits.similar_days:
                yield "CT001 similar", second["invoice_key"], second["net_cents"]


def posted_twice(database, limits):
    for row in read(
        database,
        "SELECT p.* FROM invoice_payments p JOIN invoices i USING (invoice_key)"
        " WHERE i.system != 'city'",
    ):
        if row["net_cents"] > 0 and row["net_cents"] == 2 * row["first_posted_cents"]:
            record = f"{row['invoice_key']}|{row['transaction_id']}"
            yield "CT001 posted_twice", record, row["first_posted_cents"]


def price_jumps(database, limits):
    groups = defaultdict(list)
    for row in read(
        database,
        "SELECT * FROM payment_lines WHERE system != 'city' AND amount_cents > 0"
        " AND item_code IS NOT NULL AND unit_price > 0 AND quantity > 0",
    ):
        if not any(word in (row["description"] or "").upper() for word in FUEL_WORDS):
            groups[row["vendor_key"], row["item_code"], row["unit"]].append(row)
    for rows in groups.values():
        for row in rows:
            earlier = [
                Decimal(str(other["unit_price"]))
                for other in rows
                if other["paid_on"] < row["paid_on"]
            ]
            if len(earlier) < limits.earlier_purchases:
                continue
            usual, price = median(earlier), Decimal(str(row["unit_price"]))
            if price * 10_000 > usual * (10_000 + limits.price_rise_basis_points):
                cents = round((price - usual) * Decimal(str(row["quantity"])) * 100)
                yield "CT002", row["line_id"], cents


def late_orders(database, limits):
    for row in read(database, "SELECT * FROM purchase_orders WHERE system != 'city'"):
        late = day(row["po_date"]) - day(row["first_invoice_date"])
        if late > limits.order_days and row["net_cents"] > limits.order_cents:
            yield "CT003", row["po_key"], row["net_cents"]


def new_vendors(database, limits):
    first = {
        row["vendor_key"]: day(row["first_paid_on"])
        for row in read(database, "SELECT * FROM vendors WHERE vendor_key LIKE 'port:%'")
    }
    totals = defaultdict(int)
    for row in read(database, "SELECT * FROM payment_lines WHERE system != 'city'"):
        start = first[row["vendor_key"]]
        if day(row["paid_on"]) - start < limits.new_vendor_days:
            totals[row["vendor_key"]] += row["amount_cents"]
    for vendor_key, cents in totals.items():
        if first[vendor_key] >= limits.new_vendor_from and cents > limits.new_vendor_cents:
            yield "CT005", vendor_key, cents


def below_limit(database, limits):
    totals = defaultdict(int)
    for row in read(database, "SELECT * FROM payment_lines WHERE system != 'city'"):
        totals[row["vendor_key"], row["paid_on"][:4]] += row["amount_cents"]
    for (vendor_key, year), cents in totals.items():
        if int(year) < limits.first_full_year:
            continue
        if limits.year_from_cents <= cents <= limits.year_up_to_cents:
            yield "CT008", f"{vendor_key}|{year}", cents
