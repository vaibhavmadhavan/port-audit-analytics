"""The five lookups that Claude can use. They are ordinary functions that read one database.

Each returns text. Every record in it has an ID, such as `invoice:old:15760:17680`, so that an
answer can be checked. Totals cover everything that matched, even when the list is shortened.
"""

import json
import sqlite3
from datetime import date
from decimal import Decimal

import pandas as pd

from auditpulse.clean.payments import DataError, clean_number
from auditpulse.controls import ct005_new_vendors
from auditpulse.controls.base import LEVELS, dollars
from auditpulse.controls.runner import CONTROLS, vendor_names

MOST_ROWS = 50
MOST_VENDORS = 20
MOST_DESCRIPTIONS = 3

NOT_IN_THE_DATA = (
    "approvals, contracts, receipts, correspondence, or who ordered or checked the work"
)

# One row per payment of an invoice, adding up only the lines that match.
PAYMENTS = """
SELECT
    l.invoice_key || '|' || l.transaction_id AS payment_key,
    l.transaction_id,
    min(l.paid_on) AS paid_on,
    sum(l.amount_cents) AS cents,
    p.status,
    i.invoice_number,
    json_group_array(DISTINCT l.description) AS descriptions
FROM payment_lines l
JOIN invoice_payments p USING (invoice_key, transaction_id)
JOIN invoices i USING (invoice_key)
WHERE {where}
GROUP BY l.invoice_key, l.transaction_id
HAVING sum(l.amount_cents) BETWEEN :from_cents AND :to_cents
ORDER BY paid_on, payment_key
"""
ANY_AMOUNT = {"from_cents": -(2**62), "to_cents": 2**62}


class LookupProblem(Exception):
    """The question can't be answered as asked. The message says what to do instead."""


def list_items(
    connection: sqlite3.Connection,
    control: str | None = None,
    vendor: str | None = None,
    severity: str | None = None,
) -> str:
    """List the flagged items of the latest run, the most serious and largest first."""
    filters = {"run_id": latest_run(connection)}
    if control:
        filters["control_id"] = find_control(control).ID
    if severity:
        if severity.upper() not in LEVELS:
            raise LookupProblem(f"Severity must be one of {', '.join(LEVELS)}.")
        filters["severity"] = severity.upper()
    if vendor:
        filters["vendor_key"] = find_vendor(connection, vendor)
    where = " AND ".join(f"{name} = :{name}" for name in filters)
    rows = select(connection, f"SELECT * FROM items WHERE {where}", filters)
    rows.sort(key=lambda row: (-LEVELS.index(row["severity"]), -row["amount_cents"]))

    counts = ", ".join(
        f"{sum(row['severity'] == level for row in rows):,} {level}" for level in reversed(LEVELS)
    )
    names = vendor_names(connection)
    return page(
        [
            f"{counted(len(rows), 'flagged item')} ({counts}). "
            "An item is a question, not proof of a problem."
        ],
        [f"{item_line(row)} Vendor {names[row['vendor_key']]}." for row in rows],
        "Filter by control, vendor or severity to see the others.",
    )


def get_item(connection: sqlite3.Connection, item_id: str) -> str:
    """Return a flagged item with its rule and the records behind it."""
    found = select(
        connection,
        "SELECT * FROM items WHERE run_id = :run_id AND lower(item_id) = lower(:item_id)",
        {"run_id": latest_run(connection), "item_id": without_type(item_id, "item")},
    )
    if not found:
        raise LookupProblem(f"There is no item {item_id}. Use list_items to see them.")
    [item] = found
    control = find_control(item["control_id"])
    text = [
        f"item:{item['item_id']} from {control.ID}, {control.NAME}",
        f"Severity {item['severity']}, amount {dollars(item['amount_cents'])}",
        f"Vendor {vendor_names(connection)[item['vendor_key']]} (vendor:{item['vendor_key']})",
        f"Why it was flagged: {item['reason']}",
        f"Rule: {control.RULES[item['match']]}",
        f"Could be explained by: {control.EXPLANATIONS}",
        f"The data can't show {NOT_IN_THE_DATA}.",
        "",
        "Records behind it",
    ]
    return "\n".join(text + records_behind(connection, item))


def records_behind(connection: sqlite3.Connection, item: dict) -> list[str]:
    key, earlier = item["record_id"], json.loads(item["related_ids"])
    match item["record_type"]:
        case "invoice_payment":
            return [
                line for payment in [*earlier, key] for line in payment_text(connection, payment)
            ]
        case "invoice":
            return [line for invoice in [*earlier, key] for line in summary(connection, invoice)]
        case "payment_line":
            return [line_text(connection, line) for line in [*earlier, key]]
        case "purchase_order":
            return order_text(connection, key)
        case "vendor":
            values = {
                "vendor": key,
                "start": json.loads(item["details"])["first_paid_on"],
                "days": ct005_new_vendors.LIMITS["first_days"],
            }
            where = "l.vendor_key = :vendor AND julianday(l.paid_on) - julianday(:start) < :days"
            return payments(connection, where, values)
        case "vendor_year":
            vendor, year = key.split("|")
            where = "l.vendor_key = :vendor AND substr(l.paid_on, 1, 4) = :year"
            return payments(connection, where, {"vendor": vendor, "year": year})
    raise AssertionError(item["record_type"])


def get_vendor(connection: sqlite3.Connection, vendor: str) -> str:
    """Return a vendor's names, IDs, yearly totals and flagged items."""
    key = find_vendor(connection, vendor)
    [row] = select(connection, "SELECT * FROM vendors WHERE vendor_key = :key", {"key": key})
    years = select(
        connection,
        "SELECT substr(paid_on, 1, 4) AS year, sum(amount_cents) AS cents,"
        " count(DISTINCT transaction_id) AS checks, max(paid_on) AS last"
        " FROM payment_lines WHERE vendor_key = :key GROUP BY year ORDER BY year",
        {"key": key},
    )
    ids = json.loads(row["vendor_ids"])
    text = [
        f"vendor:{key} {vendor_names(connection)[key]}",
        f"Vendor IDs in the source: {', '.join(ids)}"
        + (" (linked because they share a name or an ID)" if len(ids) > 1 else ""),
        f"First paid {row['first_paid_on']}, last paid {max(year['last'] for year in years)}",
        "Net payments by calendar year, by payment date",
        *(
            f"  {y['year']}  {dollars(y['cents'])} in {counted(y['checks'], 'transaction')}"
            for y in years
        ),
        f"  Total {dollars(sum(year['cents'] for year in years))}",
    ]
    if key.startswith("city:"):
        text.append("This is from a second City system, which the controls leave out.")
        return "\n".join(text)
    return "\n".join([*text, "", list_items(connection, vendor=key)])


def find_payments(
    connection: sqlite3.Connection,
    vendor: str,
    paid_from: str | None = None,
    paid_to: str | None = None,
    min_amount: float | None = None,
    max_amount: float | None = None,
    description: str | None = None,
) -> str:
    """List a vendor's payments. Both dates and both amounts are included."""
    key = find_vendor(connection, vendor)
    values = {"vendor": key, **ANY_AMOUNT}
    where = ["l.vendor_key = :vendor"]
    if paid_from:
        where.append("l.paid_on >= :paid_from")
        values["paid_from"] = iso_date(paid_from)
    if paid_to:
        where.append("l.paid_on <= :paid_to")
        values["paid_to"] = iso_date(paid_to)
    if description:
        where.append("instr(lower(l.description), lower(:description)) > 0")
        values["description"] = description
    if min_amount is not None:
        values["from_cents"] = to_cents(min_amount)
    if max_amount is not None:
        values["to_cents"] = to_cents(max_amount)
    text = [f"Payments to vendor:{key} {vendor_names(connection)[key]}"]
    if description:
        text.append("Amounts add up only the payment lines with these words in the description.")
    return "\n".join([*text, *payments(connection, " AND ".join(where), values)])


def get_invoice(connection: sqlite3.Connection, invoice: str, vendor: str | None = None) -> str:
    """Return an invoice with its payments, lines and purchase orders."""
    key = find_invoice(connection, invoice, vendor)
    lines = select(
        connection,
        "SELECT * FROM payment_lines WHERE invoice_key = :key ORDER BY paid_on, line_id",
        {"key": key},
    )
    text = summary(connection, key)
    for order in sorted({line["po_key"] for line in lines if line["po_key"]}):
        text.append(order_text(connection, order)[0])
    if not any(line["po_key"] for line in lines):
        text.append("No purchase order is recorded.")

    same = select(
        connection,
        "SELECT b.* FROM invoices a JOIN invoices b"
        " ON b.vendor_key = a.vendor_key AND b.number_cleaned = a.number_cleaned"
        " AND b.invoice_key != a.invoice_key WHERE a.invoice_key = :key ORDER BY b.invoice_key",
        {"key": key},
    )
    for other in same:
        text.append(
            f"Same vendor and number: invoice:{other['invoice_key']} number "
            f"{other['invoice_number']}, dated {other['invoice_date']}, net "
            f"{dollars(other['net_cents'])}"
        )
    flagged = select(
        connection,
        "SELECT * FROM items WHERE run_id = :run_id AND (record_id = :key"
        " OR substr(record_id, 1, length(:key) + 1) = :key || '|'"
        " OR EXISTS (SELECT 1 FROM json_each(related_ids)"
        "   WHERE value = :key OR substr(value, 1, length(:key) + 1) = :key || '|'))",
        {"run_id": latest_run(connection), "key": key},
    )
    text += [item_line(row) for row in flagged] or ["No flagged item is about this invoice."]
    return page(
        [*text, "", f"Made up of {counted(len(lines), 'payment line')}"],
        [line_text(connection, line["line_id"]) for line in lines],
        "The totals above include them.",
    )


# What the lookups are made of


def payments(connection: sqlite3.Connection, where: str, values: dict) -> list[str]:
    """Add up and list the payments that match, with the total first."""
    rows = select(connection, PAYMENTS.format(where=where), ANY_AMOUNT | values)
    checks = len({row["transaction_id"] for row in rows})
    cancelled = sum(row["status"] == "cancelled" for row in rows)
    credits = sum(row["status"] == "credit" for row in rows)
    shown = [
        f"payment:{row['payment_key']} {row['paid_on']} {dollars(row['cents'])} {row['status']}, "
        f"invoice {row['invoice_number']}{quoted(json.loads(row['descriptions']))}"
        for row in rows
    ]
    header = (
        f"Net {dollars(sum(row['cents'] for row in rows))} in "
        f"{counted(len(rows), 'invoice payment')} and {counted(checks, 'transaction')}, including "
        f"{cancelled:,} cancelled and {counted(credits, 'credit')}"
    )
    hint = "Use find_payments with narrower dates or amounts to see the others."
    return page([header], shown, hint).split("\n")


def payment_text(connection: sqlite3.Connection, key: str) -> list[str]:
    """Describe one payment of an invoice, with every posting."""
    invoice_key, transaction = key.rsplit("|", 1)
    values = {"invoice": invoice_key, "transaction": transaction}
    [row] = select(
        connection,
        "SELECT p.*, i.invoice_number, i.invoice_date FROM invoice_payments p"
        " JOIN invoices i USING (invoice_key)"
        " WHERE invoice_key = :invoice AND transaction_id = :transaction",
        values,
    )
    postings = select(
        connection,
        "SELECT paid_on, sum(amount_cents) AS cents,"
        " json_group_array(DISTINCT description) AS descriptions FROM payment_lines"
        " WHERE invoice_key = :invoice AND transaction_id = :transaction"
        " GROUP BY paid_on ORDER BY paid_on",
        values,
    )
    return [
        f"payment:{key} {row['status']}, net {dollars(row['net_cents'])}, for invoice "
        f"{row['invoice_number']} dated {row['invoice_date']}",
        *(
            f"  posted {posting['paid_on']} {dollars(posting['cents'])}"
            f"{quoted(json.loads(posting['descriptions']))}"
            for posting in postings
        ),
    ]


def summary(connection: sqlite3.Connection, key: str) -> list[str]:
    """Describe an invoice and every payment of it."""
    [row] = select(connection, "SELECT * FROM invoices WHERE invoice_key = :key", {"key": key})
    paid = select(
        connection,
        "SELECT transaction_id FROM invoice_payments WHERE invoice_key = :key"
        " ORDER BY first_paid_on, transaction_id",
        {"key": key},
    )
    due = f", due {row['due_date']}" if row["due_date"] else ""
    return [
        f"invoice:{key} number {row['invoice_number']}, dated {row['invoice_date']}{due}, net "
        f"{dollars(row['net_cents'])}, vendor {vendor_names(connection)[row['vendor_key']]} "
        f"(vendor:{row['vendor_key']})",
        *(
            f"  {line}"
            for payment in paid
            for line in payment_text(connection, f"{key}|{payment['transaction_id']}")
        ),
    ]


def order_text(connection: sqlite3.Connection, key: str) -> list[str]:
    """Describe a purchase order, then list its payments."""
    [row] = select(connection, "SELECT * FROM purchase_orders WHERE po_key = :key", {"key": key})
    return [
        f"order:{key} number {row['po_num']}, dated {row['po_date']}, first invoice dated "
        f"{row['first_invoice_date']}, net payments {dollars(row['net_cents'])}",
        *payments(connection, "l.po_key = :key", {"key": key}),
    ]


def line_text(connection: sqlite3.Connection, line_id: str) -> str:
    [row] = select(
        connection, "SELECT * FROM payment_lines WHERE line_id = :line_id", {"line_id": line_id}
    )
    price = ""
    if row["unit_price"] and row["quantity"]:
        unit = f" {row['unit']}" if row["unit"] else ""
        price = f", {row['quantity']:,g}{unit} at ${row['unit_price']:,.4f}"
    code = f", item code {row['item_code']}" if row["item_code"] else ""
    return (
        f"line:{line_id} {row['paid_on']} {dollars(row['amount_cents'])}{price}{code}"
        f"{quoted([row['description']])}"
    )


def item_line(row: dict) -> str:
    amount = dollars(row["amount_cents"])
    return f"item:{row['item_id']} {row['severity']} {amount}. {row['reason']}"


def page(header: list[str], rows: list[str], hint: str) -> str:
    """Join a list, and say so if it is shortened."""
    left_out = len(rows) - MOST_ROWS
    note = [f"{left_out:,} more are not shown. {hint}"] if left_out > 0 else []
    return "\n".join([*header, *rows[:MOST_ROWS], *note])


def counted(number: int, thing: str) -> str:
    return f"{number:,} {thing}" + ("" if number == 1 else "s")


def quoted(descriptions: list[str | None]) -> str:
    """Put the source's own words in quotation marks, so they can't pass for the lookup's."""
    texts = [" ".join(text.split()).replace('"', "'") for text in descriptions if text]
    if not texts:
        return ", no description"
    more = len(texts) - MOST_DESCRIPTIONS
    shown = "; ".join(f'"{text}"' for text in texts[:MOST_DESCRIPTIONS])
    return f", {shown}" + (f" and {more:,} more descriptions" if more > 0 else "")


# Finding what a question is about


def find_control(control: str):
    for module in CONTROLS:
        if module.ID == control.strip().upper():
            return module
    raise LookupProblem(f"Controls are {', '.join(module.ID for module in CONTROLS)}.")


def find_vendor(connection: sqlite3.Connection, vendor: str) -> str:
    """Return the key of the vendor with this key, source ID, name or part of a name."""
    wanted = without_type(vendor, "vendor").casefold()
    if not wanted:
        raise LookupProblem("Give a vendor's ID, name or part of its name.")
    rows = select(connection, "SELECT vendor_key, vendor_ids, names FROM vendors", {})
    known = {
        row["vendor_key"]: (
            [row["vendor_key"].casefold(), *map(str.casefold, json.loads(row["vendor_ids"]))],
            [name.casefold() for name in json.loads(row["names"])],
        )
        for row in rows
    }
    for matches in (
        [key for key, (ids, _) in known.items() if wanted == ids[0]],
        [key for key, (ids, names) in known.items() if wanted in ids or wanted in names],
        [key for key, (_, names) in known.items() if any(wanted in name for name in names)],
    ):
        if len(matches) == 1:
            return matches[0]
        if matches:
            shown = vendor_names(connection)
            options = "; ".join(f"vendor:{key} {shown[key]}" for key in matches[:MOST_VENDORS])
            more = len(matches) - MOST_VENDORS
            rest = f"; and {more:,} more" if more > 0 else ""
            raise LookupProblem(
                f"{len(matches):,} vendors match {vendor!r}. Use one of these IDs: {options}{rest}."
            )
    raise LookupProblem(f"No vendor matches {vendor!r}. Try a shorter part of the name.")


def find_invoice(connection: sqlite3.Connection, invoice: str, vendor: str | None) -> str:
    """Return the key of the invoice with this key, or this number if only one has it.

    Numbers are compared as the controls do, so `pw 20204` also finds `PW-20204`.
    """
    wanted = without_type(without_type(invoice, "invoice"), "payment").split("|")[0]
    exact = select(connection, "SELECT 1 FROM invoices WHERE invoice_key = :key", {"key": wanted})
    if exact:
        return wanted
    values = {"number": clean_number(pd.Series([wanted])).iloc[0]}
    sql = "SELECT * FROM invoices WHERE number_cleaned = :number"
    if vendor:
        sql += " AND vendor_key = :vendor"
        values["vendor"] = find_vendor(connection, vendor)
    matches = select(connection, f"{sql} ORDER BY invoice_date, invoice_key", values)
    if len(matches) == 1:
        return matches[0]["invoice_key"]
    if not matches:
        raise LookupProblem(f"No invoice matches {invoice!r}. Use find_payments to look for it.")
    names = vendor_names(connection)
    options = "; ".join(
        f"invoice:{row['invoice_key']} from {names[row['vendor_key']]}, dated "
        f"{row['invoice_date']}, net {dollars(row['net_cents'])}"
        for row in matches[:MOST_VENDORS]
    )
    more = len(matches) - MOST_VENDORS
    rest = f"; and {more:,} more. Give the vendor too" if more > 0 else ""
    raise LookupProblem(
        f"{len(matches):,} invoices match {invoice!r}. Use one of these IDs: {options}{rest}."
    )


def latest_run(connection: sqlite3.Connection) -> int:
    run_id = connection.execute("SELECT max(run_id) FROM runs").fetchone()[0]
    if run_id is None:
        raise DataError("The controls haven't been run on this data. Use `auditpulse run` first.")
    return run_id


def select(connection: sqlite3.Connection, sql: str, values: dict) -> list[dict]:
    cursor = connection.execute(sql, values)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor]


def without_type(text: str, record_type: str) -> str:
    return text.strip().removeprefix(f"{record_type}:")


def iso_date(text: str) -> str:
    try:
        return date.fromisoformat(text.strip()).isoformat()
    except ValueError:
        raise LookupProblem(f"{text!r} isn't a date. Write it as YYYY-MM-DD.") from None


def to_cents(amount: float) -> int:
    return round(Decimal(str(amount)) * 100)
