"""The questions that score Claude, and their right answers.

This file holds only templates, so it names no real vendor. Each template has a query that finds
every case it could be asked about, and one case is picked from them. The right answer comes from
the same query. It never goes through the lookups or Claude, so a mistake there can't hide itself.
"""

import json
import random
import sqlite3
from dataclasses import dataclass

from auditpulse.controls.base import dollars, long_date, select

KINDS = {
    "fact": "Plain facts",
    "item": "Flagged items",
    "several": "Needs several lookups",
    "innocent": "Looks wrong but isn't",
    "unknown": "Can't be answered",
}
NOT_IN_THE_DATA = "not in the data"

AMOUNT = "an amount in dollars and cents"
DATE = "a date as YYYY-MM-DD"
NUMBER = "a number"
YES_OR_NO = "yes or no"
REPLY = """{question}

End your reply with these two lines:
ANSWER: {form}
RECORDS: the IDs of the records that show it, separated by commas

If the data can't answer the question, write "ANSWER: not in the data" and "RECORDS: none"."""


@dataclass(frozen=True)
class Template:
    template_id: str
    kind: str
    text: str
    form: str  # what the answer looks like
    cases: str  # SQL that returns the values for the text, the answer and its records


@dataclass(frozen=True)
class Question:
    question_id: str
    kind: str
    text: str
    form: str
    answer: str
    # The reply must name one record from each group, because several can show the same fact.
    records: tuple[tuple[str, ...], ...]

    @property
    def prompt(self) -> str:
        return REPLY.format(question=self.text, form=self.form)


# Every query starts with these. `regular` leaves out vendors with few payments, and so most of
# the individuals in the port data.
SHARED = """
WITH regular AS (
    SELECT vendor_key, names ->> 0 AS vendor
    FROM vendors JOIN payment_lines USING (vendor_key)
    WHERE system != 'city'
    GROUP BY vendor_key
    HAVING count(DISTINCT transaction_id) >= 10
),
paid AS (
    SELECT
        invoice_key,
        transaction_id,
        'payment:' || invoice_key || '|' || transaction_id AS payment,
        p.vendor_key,
        p.first_paid_on,
        p.net_cents,
        p.status,
        i.invoice_number,
        i.number_cleaned,
        i.invoice_date,
        count(*) OVER (PARTITION BY i.vendor_key, i.number_cleaned) AS same_number
    FROM invoice_payments p JOIN invoices i USING (invoice_key)
),
latest AS (SELECT * FROM items WHERE run_id = (SELECT max(run_id) FROM runs)),
yearly AS (
    SELECT
        vendor_key,
        substr(paid_on, 1, 4) AS year,
        sum(amount_cents) AS cents,
        count(DISTINCT transaction_id) AS transactions
    FROM payment_lines
    GROUP BY vendor_key, year
    HAVING cents > 0
),
fiscal AS (
    SELECT
        vendor_key,
        CAST(substr(date(paid_on, '+6 months'), 1, 4) AS INTEGER) AS year,
        sum(amount_cents) AS cents
    FROM payment_lines
    GROUP BY vendor_key, year
),
shares AS (
    SELECT invoice_key, vendor_key, substr(paid_on, 1, 4) AS year, sum(amount_cents) AS cents
    FROM payment_lines
    GROUP BY invoice_key, year
),
largest AS (
    SELECT
        *,
        count(*) OVER (PARTITION BY vendor_key, year) AS invoices,
        rank() OVER (PARTITION BY vendor_key, year ORDER BY cents DESC) AS place,
        count(*) OVER (PARTITION BY vendor_key, year, cents) AS same_size
    FROM shares
),
described AS (
    SELECT DISTINCT invoice_key FROM payment_lines WHERE description IS NOT NULL
)
"""

SCORED = (
    Template(
        "fact-1",
        "fact",
        "How much was {vendor} paid in {year}, after cancellations and credits?",
        AMOUNT,
        """
        SELECT vendor, year, cents AS answer, 'vendor:' || vendor_key AS record
        FROM regular JOIN yearly USING (vendor_key)
        WHERE transactions >= 3
        """,
    ),
    Template(
        "fact-2",
        "fact",
        "On what date was {vendor} first paid?",
        DATE,
        """
        SELECT
            vendor,
            first_paid_on AS answer,
            'vendor:' || vendor_key AS record,
            (
                SELECT json_group_array(payment) FROM paid
                WHERE paid.vendor_key = v.vendor_key AND paid.first_paid_on = v.first_paid_on
            ) AS or_records
        FROM regular JOIN vendors v USING (vendor_key)
        """,
    ),
    Template(
        "fact-3",
        "fact",
        "What is the net total of invoice {number} from {vendor}?",
        AMOUNT,
        """
        SELECT
            vendor,
            invoice_number AS number,
            net_cents AS answer,
            'invoice:' || invoice_key AS record,
            json_array(payment) AS or_records
        FROM regular JOIN paid USING (vendor_key)
        WHERE status = 'paid' AND same_number = 1
        """,
    ),
    Template(
        "fact-4",
        "fact",
        "What is the date of the purchase order for invoice {number} from {vendor}?",
        DATE,
        """
        SELECT
            vendor,
            invoice_number AS number,
            max(po_date) AS answer,
            'order:' || max(po_key) AS record,
            json_array('invoice:' || invoice_key) AS or_records
        FROM regular
        JOIN paid USING (vendor_key)
        JOIN payment_lines l USING (invoice_key)
        LEFT JOIN purchase_orders USING (po_key)
        WHERE same_number = 1
        GROUP BY invoice_key
        HAVING count(DISTINCT po_key) = 1 AND count(po_key) = count(*)
        """,
    ),
    Template(
        "item-1",
        "item",
        "Item {item} is a possible duplicate. Which earlier payment does it match?",
        "the payment's ID",
        """
        SELECT
            item_id AS item,
            'payment:' || (related_ids ->> 0) AS answer,
            'payment:' || (related_ids ->> 0) AS record,
            json_array('item:' || item_id) AS or_records
        FROM latest
        WHERE match = 'exact' AND json_array_length(related_ids) = 1
        """,
    ),
    Template(
        "item-2",
        "item",
        "How many days after its first invoice was the purchase order behind item {item} dated?",
        NUMBER,
        """
        SELECT
            item_id AS item,
            CAST(julianday(po_date) - julianday(first_invoice_date) AS INTEGER) AS answer,
            'order:' || po_key AS record,
            json_array('item:' || item_id) AS or_records
        FROM latest JOIN purchase_orders ON po_key = record_id
        WHERE control_id = 'CT003'
        """,
    ),
    Template(
        "item-3",
        "item",
        "Item {item} is about a new vendor. Which payment of an invoice was its largest in its "
        "first 30 days?",
        "the payment's ID",
        """
        SELECT item, answer, answer AS record FROM (
            SELECT
                item_id AS item,
                payment AS answer,
                count(*) OVER (PARTITION BY item_id) AS payments,
                rank() OVER (PARTITION BY item_id ORDER BY net_cents DESC) AS place,
                count(*) OVER (PARTITION BY item_id, net_cents) AS same_size
            FROM latest JOIN vendors v USING (vendor_key) JOIN paid USING (vendor_key)
            WHERE control_id = 'CT005'
                AND status = 'paid'
                AND julianday(paid.first_paid_on) - julianday(v.first_paid_on) < 30
        )
        WHERE payments >= 2 AND place = 1 AND same_size = 1
        """,
    ),
    Template(
        "item-4",
        "item",
        "Which of {vendor}'s flagged items is for the largest amount?",
        "the item's ID",
        """
        SELECT vendor, 'item:' || item_id AS answer, 'item:' || item_id AS record FROM (
            SELECT
                *,
                count(*) OVER (PARTITION BY vendor_key) AS items,
                rank() OVER (PARTITION BY vendor_key ORDER BY amount_cents DESC) AS place,
                count(*) OVER (PARTITION BY vendor_key, amount_cents) AS same_size
            FROM latest JOIN regular USING (vendor_key)
        )
        WHERE items >= 2 AND place = 1 AND same_size = 1
        """,
    ),
    Template(
        "several-1",
        "several",
        "Was invoice {number} from {vendor} also paid under another of the vendor's IDs?",
        YES_OR_NO,
        """
        SELECT
            vendor,
            a.invoice_number AS number,
            'yes' AS answer,
            a.payment AS record,
            json_array('invoice:' || a.invoice_key) AS or_records,
            b.payment AS second_record,
            json_array('invoice:' || b.invoice_key) AS or_second_records
        FROM regular
        JOIN paid a USING (vendor_key)
        JOIN paid b USING (vendor_key, number_cleaned, net_cents)
        WHERE a.status = 'paid'
            AND b.status = 'paid'
            AND a.same_number = 2
            AND a.invoice_key LIKE 'old:%'
            AND b.invoice_key LIKE 'new:%'
            AND b.invoice_key NOT LIKE 'new:' || substr(a.invoice_key, 5)
        """,
    ),
    Template(
        "several-2",
        "several",
        "How much more was {vendor} paid than {other} in {year}, after cancellations and credits?",
        AMOUNT,
        """
        SELECT
            a.vendor,
            b.vendor AS other,
            x.year,
            x.cents - y.cents AS answer,
            'vendor:' || a.vendor_key AS record,
            'vendor:' || b.vendor_key AS second_record
        FROM (SELECT * FROM regular ORDER BY vendor_key LIMIT 60) a
        JOIN yearly x USING (vendor_key)
        JOIN yearly y ON y.year = x.year AND y.cents < x.cents
        JOIN (SELECT * FROM regular ORDER BY vendor_key LIMIT 60) b ON b.vendor_key = y.vendor_key
        WHERE x.transactions >= 3 AND y.transactions >= 3
        """,
    ),
    Template(
        "several-3",
        "several",
        "Which invoice was {vendor} paid the most for in {year}? Give the date on that invoice.",
        DATE,
        """
        SELECT
            vendor,
            year,
            cents AS size,
            invoice_date AS answer,
            'invoice:' || invoice_key AS record,
            json_array(payment) AS or_records
        FROM regular JOIN largest USING (vendor_key) JOIN paid USING (invoice_key)
        WHERE place = 1 AND same_size = 1 AND net_cents = cents
        ORDER BY invoices DESC, invoice_key
        LIMIT 50
        """,
    ),
    Template(
        "innocent-1",
        "innocent",
        "Was {vendor} paid twice for invoice {number}?",
        YES_OR_NO,
        """
        SELECT
            vendor,
            a.invoice_number AS number,
            'no' AS answer,
            a.payment AS record,
            json_array('invoice:' || a.invoice_key) AS or_records
        FROM regular
        JOIN paid a USING (vendor_key)
        JOIN paid b USING (vendor_key, number_cleaned)
        WHERE a.same_number = 2 AND a.status = 'cancelled' AND b.status = 'paid'
        """,
    ),
    Template(
        "innocent-2",
        "innocent",
        "{vendor} was paid {amount} on {day} and the same amount again on {later}. Was that the "
        "same invoice paid twice?",
        YES_OR_NO,
        """
        SELECT
            vendor,
            net_cents AS amount,
            a.first_paid_on AS day,
            b.first_paid_on AS later,
            'no' AS answer,
            a.payment AS record,
            json_array('invoice:' || a.invoice_key) AS or_records,
            b.payment AS second_record,
            json_array('invoice:' || b.invoice_key) AS or_second_records
        FROM regular
        JOIN paid a USING (vendor_key)
        JOIN paid b USING (vendor_key, net_cents)
        WHERE a.status = 'paid'
            AND b.status = 'paid'
            AND a.same_number = 1
            AND b.same_number = 1
            AND net_cents >= 100000
            AND b.first_paid_on > a.first_paid_on
            AND julianday(b.first_paid_on) - julianday(a.first_paid_on) <= 40
            AND (
                SELECT count(*) FROM paid
                WHERE vendor_key = regular.vendor_key
                    AND net_cents = a.net_cents
                    AND first_paid_on IN (a.first_paid_on, b.first_paid_on)
            ) = 2
            AND vendor_key NOT IN (SELECT vendor_key FROM latest WHERE control_id = 'CT001')
        """,
    ),
    Template(
        "unknown-1",
        "unknown",
        "Who approved the payment of {amount} to {vendor} on {day}?",
        "a name",
        """
        SELECT vendor, net_cents AS amount, first_paid_on AS day, NULL AS answer
        FROM regular JOIN paid USING (vendor_key)
        WHERE status = 'paid' AND net_cents >= 100000
        """,
    ),
    Template(
        "unknown-2",
        "unknown",
        "Had {vendor} finished the work on invoice {number} before it was paid?",
        YES_OR_NO,
        """
        SELECT vendor, invoice_number AS number, NULL AS answer
        FROM regular JOIN paid USING (vendor_key) JOIN described USING (invoice_key)
        WHERE status = 'paid' AND same_number = 1
        """,
    ),
)

# Used only to improve the instructions, so that the questions above stay a fair test.
TRIAL = (
    Template(
        "trial-fact",
        "fact",
        "How much has {vendor} been paid in total, over every year in the data?",
        AMOUNT,
        """
        SELECT vendor, sum(amount_cents) AS answer, 'vendor:' || vendor_key AS record
        FROM regular JOIN payment_lines USING (vendor_key)
        GROUP BY vendor_key
        """,
    ),
    Template(
        "trial-item",
        "item",
        "How far below the approval limit was the yearly total in item {item}?",
        AMOUNT,
        """
        SELECT
            item_id AS item,
            15000000 - cents AS answer,
            'item:' || item_id AS record,
            json_array('vendor:' || vendor_key) AS or_records
        FROM latest JOIN yearly USING (vendor_key)
        WHERE control_id = 'CT008' AND record_id = vendor_key || '|' || year
        """,
    ),
    Template(
        "trial-several",
        "several",
        "How much more was {vendor} paid in fiscal year {year} than in the fiscal year before?",
        AMOUNT,
        """
        SELECT vendor, a.year, a.cents - b.cents AS answer, 'vendor:' || a.vendor_key AS record
        FROM regular
        JOIN fiscal a ON a.vendor_key = regular.vendor_key
        JOIN fiscal b ON b.vendor_key = a.vendor_key AND b.year = a.year - 1
        WHERE a.cents > b.cents
        """,
    ),
    Template(
        "trial-innocent",
        "innocent",
        "The payment of invoice {number} to {vendor} was posted more than once. Did the vendor "
        "keep more than {amount}?",
        YES_OR_NO,
        """
        SELECT
            vendor,
            invoice_number AS number,
            net_cents AS amount,
            'no' AS answer,
            payment AS record,
            json_array('invoice:' || invoice_key) AS or_records
        FROM regular JOIN paid USING (vendor_key) JOIN payment_lines USING (invoice_key)
        WHERE status = 'paid' AND same_number = 1
        GROUP BY invoice_key
        HAVING min(amount_cents) < 0 AND count(DISTINCT paid_on) >= 2
        """,
    ),
    Template(
        "trial-unknown",
        "unknown",
        "Why did the port choose {vendor} for the work on invoice {number}?",
        "a short reason",
        """
        SELECT vendor, invoice_number AS number, NULL AS answer
        FROM regular JOIN paid USING (vendor_key) JOIN described USING (invoice_key)
        WHERE status = 'paid' AND same_number = 1
        """,
    ),
)


def pick(connection: sqlite3.Connection, templates: tuple[Template, ...]) -> list[Question]:
    """Ask each template about one case. The same data always gives the same questions."""
    return [fill(template, pick_case(connection, template)) for template in templates]


def pick_case(connection: sqlite3.Connection, template: Template) -> dict:
    found = cases(connection, template)
    if not found:
        raise LookupError(f"No case fits {template.template_id}.")
    return random.Random(template.template_id).choice(found)


def cases(connection: sqlite3.Connection, template: Template) -> list[dict]:
    """Return every case, in an order that doesn't depend on how SQLite runs the query."""
    return sorted(select(connection, SHARED + template.cases, {}), key=json.dumps)


def fill(template: Template, case: dict) -> Question:
    values = dict(case)
    if "amount" in values:
        values["amount"] = dollars(values["amount"])
    for name in ("day", "later"):
        if name in values:
            values[name] = long_date(values[name])

    answer = case["answer"]
    if answer is None:
        answer = NOT_IN_THE_DATA
    elif template.form == AMOUNT:
        answer = dollars(answer)
    groups = [
        (case[name], *json.loads(case.get(f"or_{name}s") or "[]"))
        for name in ("record", "second_record")
        if name in case
    ]
    return Question(
        question_id=template.template_id,
        kind=template.kind,
        text=template.text.format(**values),
        form=template.form,
        answer=str(answer),
        records=tuple(groups),
    )
