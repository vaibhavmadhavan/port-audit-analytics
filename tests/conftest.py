import csv
import json
import shutil

import pytest

from auditpulse.build import build
from auditpulse.config import PORT, PRACTICE, PROJECT_ROOT
from auditpulse.source import checkbook_la
from auditpulse.source.checkbook_la import COLUMNS


def line(**changes) -> dict[str, str]:
    """A valid payment line from the port's new system."""
    values = dict.fromkeys(COLUMNS, "") | {
        "fiscal_year": "2025",
        "department_name": "HARBOR",
        "data_source": "HARBOR-ERP",
        "vendor_id": "100",
        "vendor_name": "Rope Supply, Inc.",
        "transaction_id": "9001",
        "transaction_date": "2025-04-17",
        "dollar_amount": "100",
        "inv_num": "A-1",
        "inv_date": "2025-04-01",
        "inv_line": "1",
        "inv_dist_line": "1",
        "payment_status": "Paid",
    }
    values |= changes
    for column in ("transaction_date", "inv_date", "invoice_due_date", "po_date"):
        if len(values[column]) == 10:
            values[column] += "T00:00:00.000"
    return values


EMPTY_LINE = dict.fromkeys(COLUMNS, "") | {"fiscal_year": "2025", "department_name": "HARBOR"}


@pytest.fixture
def port(tmp_path, monkeypatch):
    """The port dataset, moved to a temporary folder."""
    monkeypatch.setattr("auditpulse.config.DATA_DIR", tmp_path)
    return PORT


@pytest.fixture
def save_snapshot(port):
    """Save lines the way the download does, with a record that matches them."""

    def save(lines: list[dict[str, str]]) -> None:
        port.snapshot.mkdir(parents=True, exist_ok=True)
        years = []
        for year in sorted({line["fiscal_year"] for line in lines}):
            path = port.snapshot / f"payments_{year}.csv"
            with path.open("w", encoding="utf-8", newline="") as file:
                writer = csv.DictWriter(file, COLUMNS, quoting=csv.QUOTE_ALL)
                writer.writeheader()
                writer.writerows(line for line in lines if line["fiscal_year"] == year)
            years.append(checkbook_la.describe_file(int(year), path))
        record = checkbook_la.snapshot_record(years, downloaded_at="2026-12-31T08:00:00+00:00")
        (port.snapshot / "snapshot.json").write_text(json.dumps(record), encoding="utf-8")

    return save


@pytest.fixture(scope="session")
def practice_database(tmp_path_factory):
    """Build the committed practice files in a temporary folder. Tests must not change it."""
    folder = tmp_path_factory.mktemp("data")
    (folder / "practice").mkdir()
    committed = PROJECT_ROOT / "data" / "practice" / "snapshot"
    (folder / "practice" / "snapshot").symlink_to(committed)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("auditpulse.config.DATA_DIR", folder)
        build(PRACTICE, report=lambda text: None)
        return PRACTICE.database


@pytest.fixture
def practice(practice_database, tmp_path, monkeypatch):
    """The practice set in a temporary folder, with a database that a test can change."""
    committed = PROJECT_ROOT / "data" / "practice"
    monkeypatch.setattr("auditpulse.config.DATA_DIR", tmp_path)
    PRACTICE.folder.mkdir()
    for name in ("snapshot", "answer_key.csv"):
        (PRACTICE.folder / name).symlink_to(committed / name)
    shutil.copy(practice_database, PRACTICE.database)
    return PRACTICE
