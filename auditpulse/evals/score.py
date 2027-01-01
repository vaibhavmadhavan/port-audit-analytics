"""Compare the latest practice run with the answer key.

The key is read from its file and never saved, so it can't reach a database or a Claude session.
The port data has no answer key, so it can't be scored.
"""

import csv
import json
import sqlite3
from collections import defaultdict
from collections.abc import Callable
from contextlib import closing

from auditpulse.clean.payments import DataError
from auditpulse.config import PRACTICE
from auditpulse.controls.base import dollars
from auditpulse.controls.runner import CONTROLS, open_database
from auditpulse.practice import ANSWER_KEY


def score(report: Callable[[str], None] = print) -> bool:
    """Report the score of the latest practice run, and return whether it is perfect."""
    with closing(open_database(PRACTICE, read_only=True)) as connection:
        items = latest_items(connection)
    with (PRACTICE.folder / ANSWER_KEY).open(encoding="utf-8", newline="") as file:
        key = list(csv.DictReader(file))

    names = {control.ID: control.NAME for control in CONTROLS}
    line = "  {:<7}{:<46}{:>8}{:>7}{:>8}{:>12}{:>17}"
    report(line.format("", "", "To flag", "Found", "Missed", "Left alone", "Wrongly flagged"))
    problems = []
    totals = defaultdict(int)
    for control_id in sorted({case["control_id"] for case in key} | {item[0] for item in items}):
        counts, found_problems = compare(
            [case for case in key if case["control_id"] == control_id],
            {item[1:3]: item[3] for item in items if item[0] == control_id},
            control_id,
        )
        problems += found_problems
        for name, number in counts.items():
            totals[name] += number
        report(line.format(control_id, names.get(control_id, ""), *columns(counts)))
    report(line.format("", "Total", *columns(totals)))

    if problems:
        report("Differences from the answer key")
        for problem in problems:
            report(f"  {problem}")
    return not problems


def latest_items(connection: sqlite3.Connection) -> list[tuple[str, str, str, int]]:
    """Return the control, match, record and amount of each item in the latest run."""
    run = connection.execute("SELECT run_id, snapshot_id FROM runs ORDER BY run_id DESC").fetchone()
    if run is None:
        raise DataError("There is no practice run yet. Run `auditpulse run --dataset practice`.")
    record = json.loads((PRACTICE.snapshot / "snapshot.json").read_text(encoding="utf-8"))
    if run[1] != record["sha256"]:
        raise DataError(
            "The practice files have changed since the database was built. "
            "Run `auditpulse build --dataset practice`, then `auditpulse run --dataset practice`."
        )
    return connection.execute(
        "SELECT control_id, match, record_id, amount_cents FROM items WHERE run_id = ?"
        " ORDER BY item_id",
        run[:1],
    ).fetchall()


def compare(
    cases: list[dict[str, str]], items: dict[tuple[str, str], int], control_id: str
) -> tuple[dict[str, int], list[str]]:
    """Compare one control's items, as {(match, record): cents}, with its cases."""
    to_flag = {(case["match"], case["record_id"]): case for case in cases if is_flagged(case)}
    near_misses = {case["record_id"]: case for case in cases if not is_flagged(case)}
    problems = []

    found = 0
    for record, case in to_flag.items():
        expected = int(case["amount_cents"])
        if record not in items:
            problems.append(f"{case['case_id']} was missed. {case['reason']}")
        elif items[record] != expected:
            problems.append(
                f"{case['case_id']} was flagged for {dollars(items[record])} instead of "
                f"{dollars(expected)}."
            )
        else:
            found += 1

    wrong = [record_id for match, record_id in items if (match, record_id) not in to_flag]
    for record_id in wrong:
        if record_id in near_misses:
            case = near_misses[record_id]
            problems.append(f"{case['case_id']} was flagged but is a near miss. {case['reason']}")
        else:
            problems.append(f"{control_id} flagged {record_id}, which isn't a planted case.")

    return {
        "to_flag": len(to_flag),
        "found": found,
        "near_misses": len(near_misses),
        "left_alone": len(near_misses.keys() - set(wrong)),
        "wrongly_flagged": len(wrong),
    }, problems


def is_flagged(case: dict[str, str]) -> bool:
    return case["flagged"] == "yes"


def columns(counts: dict[str, int]) -> tuple[int | str, ...]:
    return (
        counts["to_flag"],
        counts["found"],
        counts["to_flag"] - counts["found"],
        f"{counts['left_alone']} of {counts['near_misses']}",
        counts["wrongly_flagged"],
    )
