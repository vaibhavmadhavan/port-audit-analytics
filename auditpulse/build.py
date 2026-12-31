"""Build a dataset's database from its payment files.

The database is written to a temporary file and only replaces the current one if every blocking
check passes.
"""

import tempfile
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pandas as pd

from auditpulse import db
from auditpulse.clean import payments, vendors
from auditpulse.clean.payments import DataError
from auditpulse.config import Dataset
from auditpulse.quality import checks


def build(dataset: Dataset, report: Callable[[str], None] = print) -> None:
    raw, record = payments.read_snapshot(dataset.snapshot)
    lines, tables = make_tables(raw)
    results = checks.run_checks(raw, lines, tables, record)

    for name, rows in tables.items():
        report(f"  {name:<18}{len(rows):>9,} rows")
    report("Quality checks")
    for check in results:
        mark = "FAILED" if check.failed else "ok" if check.blocking else "note"
        report(f"  {mark:<7}{check.issue_count:>6,}  {check.description}")

    failed = [check.check_id for check in results if check.failed]
    if failed:
        raise DataError(f"Quality checks failed: {', '.join(failed)}. The database is unchanged.")
    save(dataset.database, raw, tables, record, results)


def make_tables(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Return the payment lines with their working columns, and every table to be saved."""
    lines = payments.clean_lines(raw)
    lines["vendor_key"] = vendors.link_vendors(lines)
    lines["po_key"] = lines["system"] + ":" + lines["po_num"] + ":" + lines["vendor_key"]
    return lines, {
        "vendors": vendors.build_vendors(lines),
        "invoices": payments.build_invoices(lines),
        "invoice_payments": payments.build_invoice_payments(lines),
        "purchase_orders": payments.build_purchase_orders(lines),
        "payment_lines": lines,
    }


def save(
    path: Path,
    raw: pd.DataFrame,
    tables: dict[str, pd.DataFrame],
    record: dict,
    results: list[checks.Check],
) -> None:
    snapshot = pd.DataFrame(
        {
            "snapshot_id": [record["sha256"]],
            "downloaded_at": [record["downloaded_at"]],
            "row_count": [record["row_count"]],
            "total_cents": [checks.dollars_to_cents([record["total"]])],
        }
    )
    with tempfile.TemporaryDirectory(dir=path.parent, prefix="build-") as temporary:
        new = Path(temporary) / path.name
        with closing(db.create(new)) as connection, connection:
            raw.to_sql("raw_payments", connection, index=False)
            connection.execute("CREATE UNIQUE INDEX raw_payments_line ON raw_payments (line_id)")
            db.fill(connection, "snapshot", snapshot)
            for name, rows in tables.items():
                db.fill(connection, name, rows)
            db.fill(connection, "quality_results", checks.as_rows(results))
            broken = connection.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise DataError(f"{len(broken):,} rows refer to a record that doesn't exist.")
        new.replace(path)
