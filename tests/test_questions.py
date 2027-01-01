"""The questions' right answers. Each is checked against the lookups, which use other code."""

import random
import re
from contextlib import closing
from decimal import Decimal

import pytest

from auditpulse.controls import runner
from auditpulse.controls.base import dollars
from auditpulse.evals import questions
from auditpulse.evals.questions import KINDS, NOT_IN_THE_DATA, SCORED, TRIAL
from auditpulse.evidence import lookups

MONEY = r"(-?\$-?[\d,]+\.\d\d)"


@pytest.fixture
def connection(practice):
    runner.run(practice, lambda text: None)
    with closing(runner.open_database(practice, read_only=True)) as connection:
        yield connection


def cents(text):
    return int(Decimal(text.replace("$", "").replace(",", "")) * 100)


def vendor_year(connection, vendor, year):
    text = lookups.get_vendor(connection, vendor)
    return cents(re.search(rf"^  {year}  {MONEY} ", text, re.M)[1])


def period(connection, vendor, start, end):
    text = lookups.find_payments(connection, vendor, start, end)
    return cents(re.search(rf"^Net {MONEY} ", text, re.M)[1])


def largest(text, record_type):
    """Return the ID on the line with the largest amount."""
    lines = re.findall(rf"^({record_type}:.*?) (?:[\d-]{{10}}|[A-Z]+) {MONEY}", text, re.M)
    return max(lines, key=lambda line: cents(line[1]))[0]


def from_lookups(connection, template_id, case):
    """Work out a case's answer as a reader of the lookups would."""
    vendor, year, record = case.get("vendor"), case.get("year"), case.get("record")
    match template_id:
        case "fact-1":
            return vendor_year(connection, vendor, year)
        case "fact-2":
            return re.search(r"First paid (\S+),", lookups.get_vendor(connection, vendor))[1]
        case "fact-3":
            text = lookups.get_invoice(connection, case["number"], vendor)
            return cents(re.search(rf"net {MONEY}, vendor", text)[1])
        case "fact-4":
            text = lookups.get_invoice(connection, case["number"], vendor)
            return re.search(r"^order:.* dated (\S+), first invoice", text, re.M)[1]
        case "item-1":
            text = lookups.get_item(connection, case["item"])
            return re.search(r"Records behind it\n(payment:.*?) paid, net", text)[1]
        case "item-2":
            text = lookups.get_item(connection, case["item"])
            return int(re.search(r", (\d+) days after its first invoice", text)[1])
        case "item-3":
            return largest(lookups.get_item(connection, case["item"]), "payment")
        case "item-4":
            return largest(lookups.list_items(connection, vendor=vendor), "item")
        case "several-1":
            text = lookups.get_invoice(connection, record.removeprefix("payment:"))
            other = case["second_record"].split("|")[0].replace("payment:", "invoice:")
            assert other.split(":")[2] != record.split(":")[2]
            return "yes" if f"Same vendor and number: {other} " in text else "no"
        case "several-2":
            return vendor_year(connection, vendor, year) - vendor_year(
                connection, case["other"], year
            )
        case "several-3":
            days = f"{year}-01-01", f"{year}-12-31"
            amount = float(Decimal(case["size"]) / 100)
            text = lookups.find_payments(connection, vendor, *days, min_amount=amount)
            assert " in 1 invoice payment and " in text
            invoice = re.search(r"^payment:(.*?)\|", text, re.M)[1]
            return re.search(r" dated (\S+?),? ", lookups.get_invoice(connection, invoice))[1]
        case "innocent-1":
            text = lookups.get_invoice(connection, record.removeprefix("payment:"))
            return "no" if f"{record} cancelled, net $0.00" in text else "yes"
        case "innocent-2":
            invoices = [case[name].split("|")[0] for name in ("record", "second_record")]
            amount = f"net {dollars(case['amount'])}, vendor"
            for invoice in invoices:
                invoice = invoice.removeprefix("payment:")
                assert amount in lookups.get_invoice(connection, invoice)
            return "no" if invoices[0] != invoices[1] else "yes"
        case "trial-fact":
            text = lookups.get_vendor(connection, vendor)
            return cents(re.search(rf"^  Total {MONEY}$", text, re.M)[1])
        case "trial-item":
            text = lookups.get_item(connection, case["item"])
            below = re.search(rf"{MONEY} below the", text)  # or exactly at it
            return cents(below[1]) if below else 0
        case "trial-several":
            this = period(connection, vendor, f"{year - 1}-07-01", f"{year}-06-30")
            return this - period(connection, vendor, f"{year - 2}-07-01", f"{year - 1}-06-30")
        case "trial-innocent":
            text = lookups.get_invoice(connection, record.removeprefix("payment:"))
            return "no" if f"{record} paid, net {dollars(case['amount'])}" in text else "yes"
    assert case["answer"] is None
    return None


def check(connection, template, most=15):
    """Compare some of a template's cases with the lookups, and return how many agree."""
    found = questions.cases(connection, template)
    sample = random.Random(1).sample(found, min(most, len(found)))
    sample.append(questions.pick_case(connection, template))
    return [
        from_lookups(connection, template.template_id, case) == case["answer"] for case in sample
    ]


@pytest.mark.parametrize("template", [*SCORED, *TRIAL], ids=lambda template: template.template_id)
def test_right_answers_agree_with_the_lookups(connection, template):
    agree = check(connection, template)
    assert agree and all(agree)


def test_there_are_fifteen_scored_questions_and_five_for_trial(connection):
    scored = questions.pick(connection, SCORED)

    assert [sum(question.kind == kind for question in scored) for kind in KINDS] == [4, 4, 3, 2, 2]
    assert [template.kind for template in TRIAL] == list(KINDS)
    assert not {template.text for template in SCORED} & {template.text for template in TRIAL}
    assert questions.pick(connection, SCORED) == scored


def test_questions_read_well_and_name_their_records(connection):
    asked = {
        question.question_id: question for question in questions.pick(connection, SCORED + TRIAL)
    }

    for question in asked.values():
        assert "{" not in question.text and "None" not in question.text
        assert question.text in question.prompt and f"ANSWER: {question.form}\n" in question.prompt
        if question.kind == "unknown":
            assert (question.answer, question.records) == (NOT_IN_THE_DATA, ())
        else:
            assert all(record for group in question.records for record in group)
    assert asked["several-1"].answer == "yes"
    assert len(asked["several-2"].records) == 2
