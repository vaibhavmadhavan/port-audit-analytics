"""Run every control on a dataset, save the results and list the items to review.

Each run is added beside the earlier ones. A run is saved completely or not at all.
"""

import csv
import json
import sqlite3
import subprocess
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from auditpulse import db
from auditpulse.clean.payments import DataError
from auditpulse.config import PROJECT_ROOT, Dataset
from auditpulse.controls import (
    ct001_duplicates,
    ct002_price_jumps,
    ct003_late_purchase_orders,
    ct005_new_vendors,
    ct008_below_approval_limit,
)
from auditpulse.controls.base import LEVELS, Item, Result, dollars

CONTROLS = (
    ct001_duplicates,
    ct002_price_jumps,
    ct003_late_purchase_orders,
    ct005_new_vendors,
    ct008_below_approval_limit,
)
COLUMNS = [
    "severity",
    "amount",
    "control",
    "match",
    "vendor",
    "reason",
    "record_type",
    "record_id",
    "item_id",
]


def run(dataset: Dataset, report: Callable[[str], None] = print) -> None:
    with closing(open_database(dataset)) as connection:
        results = {control.ID: control.run(connection, control.LIMITS) for control in CONTROLS}
        # The list is written before the database commits, so a failure leaves both unchanged.
        with connection:
            save(connection, dataset, results)
            write_list(dataset.item_list, ranked(results), vendor_names(connection))
    print_results(results, report)


def open_database(dataset: Dataset, read_only: bool = False) -> sqlite3.Connection:
    """Open a dataset's database. With `read_only`, SQLite refuses every change to it."""
    command = f"Run `auditpulse build --dataset {dataset.name}` first."
    if not dataset.database.exists():
        raise DataError(f"There is no {dataset.name} database yet. {command}")
    mode = "ro" if read_only else "rw"
    connection = sqlite3.connect(f"{dataset.database.as_uri()}?mode={mode}", uri=True)
    connection.execute("PRAGMA foreign_keys = ON")
    if not db.columns(connection, "items"):
        connection.close()
        raise DataError(f"The {dataset.name} database is from an older version. {command}")
    return connection


def save(connection: sqlite3.Connection, dataset: Dataset, results: dict[str, Result]) -> None:
    run_id = connection.execute(
        "INSERT INTO runs (dataset, snapshot_id, started_at, code_version)"
        " SELECT ?, snapshot_id, ?, ? FROM snapshot",
        (dataset.name, datetime.now(UTC).isoformat(timespec="seconds"), code_version()),
    ).lastrowid
    connection.executemany(
        "INSERT INTO control_results VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                run_id,
                control.ID,
                results[control.ID].tested,
                json.dumps(results[control.ID].not_testable),
                len(results[control.ID].items),
                json.dumps(control.LIMITS),
            )
            for control in CONTROLS
        ],
    )
    connection.executemany(
        "INSERT INTO items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                run_id,
                item.item_id,
                item.control_id,
                item.match,
                item.vendor_key,
                item.record_type,
                item.record_id,
                json.dumps(item.related_ids),
                item.amount_cents,
                item.severity,
                item.reason,
                json.dumps(item.details),
            )
            for item in ranked(results)
        ],
    )


def code_version() -> str:
    """Return the Git commit, ending in -dirty if files have changed since."""
    command = ["git", "describe", "--always", "--dirty"]
    try:
        done = subprocess.run(command, cwd=PROJECT_ROOT, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return done.stdout.strip()


def ranked(results: dict[str, Result]) -> list[Item]:
    """Order the items by severity, then amount."""
    items = [item for result in results.values() for item in result.items]
    return sorted(
        items,
        key=lambda item: (-LEVELS.index(item.severity), -item.amount_cents, item.item_id),
    )


def vendor_names(connection: sqlite3.Connection) -> dict[str, str]:
    """Return each vendor's names, without those that differ only in capital letters."""
    rows = connection.execute("SELECT vendor_key, names FROM vendors")
    return {
        vendor_key: " / ".join({name.casefold(): name for name in json.loads(names)}.values())
        for vendor_key, names in rows
    }


def write_list(path: Path, items: list[Item], names: dict[str, str]) -> None:
    """Save the items as a spreadsheet file. The port's file names real vendors."""
    temporary = path.with_suffix(".tmp")
    # The signature in utf-8-sig makes Excel read accents correctly.
    with temporary.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        for item in items:
            row = [
                item.severity,
                f"{Decimal(item.amount_cents) / 100:.2f}",
                item.control_id,
                item.match,
                names[item.vendor_key],
                item.reason,
                item.record_type,
                item.record_id,
                item.item_id,
            ]
            writer.writerow(map(safe, row))
    temporary.replace(path)


def print_examples(dataset: Dataset, report: Callable[[str], None] = print) -> None:
    """Show the highest ranked item of each control in the latest list."""
    with dataset.item_list.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    for control in CONTROLS:
        for row in [row for row in rows if row["control"] == control.ID][:1]:
            amount = f"${Decimal(row['amount']):,.2f}"
            report(f"  {row['control']}  {row['severity']:<6}  {row['vendor']}, {amount}")
            report(f"         {row['reason']}")


def safe(text: str) -> str:
    """Stop a spreadsheet from running text from the source as a formula."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def print_results(results: dict[str, Result], report: Callable[[str], None]) -> None:
    line = "  {:<7}{:<46}{:>6}{:>17}{:>6}{:>8}{:>6}"
    report(line.format("", "", "Items", "Value", "High", "Medium", "Low"))
    for control in CONTROLS:
        result = results[control.ID]
        if not result.tested:
            report(f"  {control.ID:<7}{control.NAME:<46}not run, nothing could be tested")
            continue
        report(line.format(control.ID, control.NAME, *totals(result.items)))
        for match in dict.fromkeys(item.match for item in result.items if item.match):
            items = [item for item in result.items if item.match == match]
            report(line.format("", f"  {match.replace('_', ' ')}", *totals(items)))
    # No total value, because one payment can be part of several items.
    number, _, *severities = totals(ranked(results))
    report(line.format("", "Total", number, "", *severities))

    report("What was tested")
    for control in CONTROLS:
        result = results[control.ID]
        report(f"  {control.ID:<7}{result.tested:>9,}  {control.TESTS}")
        for reason, number in result.not_testable.items():
            report(f"  {'':<7}{number:>9,}  not testable: {reason}")


def totals(items: list[Item]) -> tuple[str, ...]:
    severities = Counter(item.severity for item in items)
    value = dollars(sum(item.amount_cents for item in items))
    return (f"{len(items):,}", value, *(f"{severities[level]:,}" for level in reversed(LEVELS)))
