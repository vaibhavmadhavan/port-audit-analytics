"""Ask Claude the questions, mark its replies with code and save the score.

Each question gets its own locked-down session. Replies are saved as they arrive, so a run that
stops can go on later, and running it again marks the saved replies without calling Claude. The
port's replies stay in its private folder. Only the number right is published.
"""

import json
import re
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from auditpulse import config
from auditpulse.clean.payments import DataError
from auditpulse.config import PRACTICE, Dataset
from auditpulse.controls.runner import open_database
from auditpulse.evals import questions
from auditpulse.evals.questions import AMOUNT, KINDS, NOT_IN_THE_DATA, NUMBER, Question
from auditpulse.llm import claude_code
from auditpulse.llm.claude_code import ClaudeError

AT_ONCE = 4

# Where each type of record in a reply can be looked up.
RECORDS = {
    "vendor": "SELECT 1 FROM vendors WHERE vendor_key = ?",
    "invoice": "SELECT 1 FROM invoices WHERE invoice_key = ?",
    "payment": "SELECT 1 FROM invoice_payments WHERE invoice_key || '|' || transaction_id = ?",
    "order": "SELECT 1 FROM purchase_orders WHERE po_key = ?",
    "line": "SELECT 1 FROM payment_lines WHERE line_id = ?",
    "item": "SELECT 1 FROM items WHERE item_id = ?",
}
RECORD = rf"(?:(?:{'|'.join(RECORDS)}):|CT\d{{3}}-)"


def evaluate(
    dataset: Dataset, trial: bool = False, report: Callable[[str], None] = print
) -> dict[str, list[int]]:
    """Ask what hasn't been asked yet, mark every reply and return [right, asked] per kind."""
    path = dataset.folder / ("trial.json" if trial else "answers.json")
    templates = questions.TRIAL if trial else questions.SCORED
    with closing(open_database(dataset, read_only=True)) as connection:
        asked = questions.pick(connection, templates)
        saved = load(path, asked)
        ask_the_rest(dataset, asked, saved, path, report)
        marks = {
            question.question_id: mark(
                connection, question, saved["replies"][question.question_id]["text"]
            )
            for question in asked
        }
    score = {
        kind: [
            sum(not marks[question.question_id] for question in asked if question.kind == kind),
            sum(question.kind == kind for question in asked),
        ]
        for kind in KINDS
    }
    print_score(score, asked, marks, report)
    if not trial:
        publish(dataset, saved, score)
    return score


def load(path: Path, asked: list[Question]) -> dict:
    """Return the saved replies, or an empty record if there are none."""
    setup = {"model": claude_code.MODEL, "effort": claude_code.EFFORT}
    if not path.exists():
        return setup | {"replies": {}}
    saved = json.loads(path.read_text(encoding="utf-8"))
    texts = {question.question_id: question.text for question in asked}
    changed = [name for name, reply in saved["replies"].items() if reply["question"] != texts[name]]
    if changed or any(saved[name] != value for name, value in setup.items()):
        raise DataError(
            f"The replies in {path} are to other questions or from another model. "
            "Move that file away to ask again."
        )
    return saved


def ask_the_rest(
    dataset: Dataset,
    asked: list[Question],
    saved: dict,
    path: Path,
    report: Callable[[str], None],
) -> None:
    rest = [question for question in asked if question.question_id not in saved["replies"]]
    if not rest:
        report("Every question has a saved reply, so Claude isn't asked again.")
        return
    report(f"Asking Claude {len(rest)} questions, {AT_ONCE} at a time.")
    problems = []
    with ThreadPoolExecutor(AT_ONCE) as pool:
        replies = {
            pool.submit(claude_code.ask, dataset, question.prompt): question for question in rest
        }
        for reply in as_completed(replies):
            question = replies[reply]
            try:
                answer = reply.result()
            except ClaudeError as error:
                problems.append(f"{question.question_id}: {error}")
                continue
            saved["replies"][question.question_id] = {
                "question": question.text,
                "text": answer.text,
                "lookups": answer.lookups,
                "asked_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "claude_code": answer.claude_code,
            }
            save(path, saved)
    if problems:
        raise ClaudeError(
            f"{len(problems)} questions have no reply yet. Run this again to ask only those. "
            f"{problems[0]}"
        )


def mark(connection: sqlite3.Connection, question: Question, reply: str) -> list[str]:
    """Return what is wrong with a reply. An empty list means it is right."""
    answer, records = last_lines(reply)
    if answer is None or records is None:
        return ["the two lines at the end are missing"]
    problems = []
    if value(question.form, answer) != value(question.form, question.answer):
        problems.append("the answer is wrong")
    shown = {*records, *vendors_paid(connection, records)}
    if not all(shown.intersection(group) for group in question.records):
        problems.append("a record that shows it isn't named")
    if not all(exists(connection, record) for record in records):
        problems.append("a record it names doesn't exist")
    return problems


def last_lines(reply: str) -> tuple[str | None, list[str] | None]:
    """Return the answer and the records from the end of a reply, without any formatting."""
    plain = re.sub(r"[*`]", "", reply).replace("\\|", "|")
    found = dict(re.findall(r"^\s*(ANSWER|RECORDS):\s*(.*?)\s*$", plain, re.MULTILINE))
    if "ANSWER" not in found or "RECORDS" not in found:
        return None, None
    # An invoice number may hold a comma, so split only where the next record starts.
    records = re.split(rf"[,;]?\s+(?={RECORD})", found["RECORDS"])
    if records[0].casefold().rstrip(".") in ("", "none"):
        records = []
    return full_id(found["ANSWER"]), [full_id(record) for record in records]


def full_id(text: str) -> str:
    """Complete an item's ID, which the questions write without `item:`."""
    return f"item:{text}" if re.fullmatch(r"CT\d{3}-[0-9a-f]{10}", text) else text


def value(form: str, answer: str) -> str | int | Decimal:
    """Return an answer in a form that can be compared, or the text if it isn't in that form."""
    text = answer.strip().rstrip(".").casefold()
    if text == NOT_IN_THE_DATA:
        return text
    if form == AMOUNT and re.fullmatch(r"\$?[\d,]+(\.\d+)?", text):
        return Decimal(text.replace("$", "").replace(",", ""))
    if form == NUMBER and (number := re.fullmatch(r"([\d,]+)( days?)?", text)):
        return int(number[1].replace(",", ""))
    return text


def vendors_paid(connection: sqlite3.Connection, records: list[str]) -> set[str]:
    """Return the vendors of these payments, because a vendor's payments show its totals."""
    sql = "SELECT vendor_key FROM invoice_payments WHERE invoice_key || '|' || transaction_id = ?"
    payments = [record.removeprefix("payment:") for record in records]
    return {
        f"vendor:{vendor_key}"
        for payment in payments
        for (vendor_key,) in connection.execute(sql, (payment,))
    }


def exists(connection: sqlite3.Connection, record: str) -> bool:
    record_type, _, key = record.partition(":")
    sql = RECORDS.get(record_type)
    return bool(sql and connection.execute(sql, (key,)).fetchone())


def print_score(
    score: dict[str, list[int]],
    asked: list[Question],
    marks: dict[str, list[str]],
    report: Callable[[str], None],
) -> None:
    for kind, (right, total) in score.items():
        report(f"  {KINDS[kind]:<24}{right:>3} of {total}")
    report(f"  {'Total':<24}{sum(r for r, _ in score.values()):>3} of {len(asked)}")
    for question in asked:
        if marks[question.question_id]:
            report(f"  {question.question_id} is wrong: {'; '.join(marks[question.question_id])}.")


def publish(dataset: Dataset, saved: dict, score: dict[str, list[int]]) -> None:
    """Save the score, which names no vendor, where it can be committed."""
    replies = saved["replies"].values()
    save(
        config.DATA_DIR / "published" / f"{dataset.name}_answers.json",
        {
            "data": "fictional" if dataset == PRACTICE else "real port payments",
            "model": saved["model"],
            "effort": saved["effort"],
            "claude_code": sorted({reply["claude_code"] for reply in replies}),
            "asked_on": max(reply["asked_at"] for reply in replies)[:10],
            "right": {KINDS[kind]: f"{right} of {total}" for kind, (right, total) in score.items()},
        },
    )


def save(path: Path, content: dict) -> None:
    path.parent.mkdir(exist_ok=True)
    text = json.dumps(content, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
