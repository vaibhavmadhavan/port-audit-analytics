"""The fictional practice set: payments with planted problems, and the answer key.

Run `python -m auditpulse.practice` to write the files again after changing this package.
"""

import csv
import json
from collections.abc import Iterable, Sequence
from pathlib import Path

import pandas as pd

from auditpulse.clean.payments import line_ids
from auditpulse.practice.cases import Case, add_cases
from auditpulse.practice.payments import Ledger, add_ordinary_payments
from auditpulse.source import checkbook_la

ANSWER_KEY = "answer_key.csv"
ABOUT = {
    "source": "Fictional data from auditpulse/practice. Every vendor and payment is invented.",
    "downloaded_at": "2026-12-31T00:00:00+00:00",
}


def write(folder: Path) -> None:
    """Write the payment files and the answer key. The result is the same every time."""
    ledger = Ledger()
    cases = add_cases(ledger, add_ordinary_payments(ledger))

    ledger.start_section("order of lines")
    rows = sorted(ledger.shuffled(ledger.rows), key=lambda row: row["fiscal_year"])
    ids = line_ids(pd.DataFrame(rows, dtype=str))
    id_of_row = {id(row): line_id for row, line_id in zip(rows, ids, strict=True)}

    snapshot = folder / "snapshot"
    snapshot.mkdir(parents=True, exist_ok=True)
    years = []
    for year in sorted({row["fiscal_year"] for row in rows}):
        path = snapshot / f"payments_{year}.csv"
        lines = (row.values() for row in rows if row["fiscal_year"] == year)
        write_csv(path, checkbook_la.COLUMNS, lines)
        years.append(checkbook_la.describe_file(int(year), path))
    record = checkbook_la.snapshot_record(years, **ABOUT)
    text = json.dumps(record, indent=2) + "\n"
    (snapshot / "snapshot.json").write_text(text, encoding="utf-8", newline="\n")

    write_csv(
        folder / ANSWER_KEY,
        KEY_COLUMNS,
        (key_row(case, id_of_row[id(case.row)] if case.row else case.record_id) for case in cases),
    )


KEY_COLUMNS = (
    "case_id",
    "control_id",
    "match",
    "label",
    "flagged",
    "record_type",
    "record_id",
    "amount_cents",
    "recommendation",
    "used_for",
    "reason",
)


def key_row(case: Case, record_id: str) -> tuple:
    return (
        case.case_id,
        case.control_id,
        case.match,
        case.label,
        "yes" if case.flagged else "no",
        case.record_type,
        record_id,
        case.cents if case.flagged else "",
        case.recommendation,
        case.used_for,
        case.reason,
    )


def write_csv(path: Path, header: Sequence[str], rows: Iterable[Iterable]) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
