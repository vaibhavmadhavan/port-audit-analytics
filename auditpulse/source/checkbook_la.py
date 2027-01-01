"""Download the port's payments from Checkbook L.A. and record a snapshot.

Each fiscal year is saved as its own CSV, exactly as the source sends it, except that columns
identifying private people are never requested. A snapshot is only
kept when every year matches the row count and total that the source reports.
"""

import csv
import gzip
import hashlib
import json
import shutil
import ssl
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from http.client import HTTPException
from pathlib import Path

import certifi

DATASET_URL = "https://controllerdata.lacity.org/d/pggv-e4fn"
API_URL = "https://controllerdata.lacity.org/resource/pggv-e4fn"
PORT_FILTER = "department_name='HARBOR'"
LICENCE = "CC BY 4.0, Los Angeles City Controller"

# Never requested. Some tax IDs are in social security number format.
PRIVATE_COLUMNS = ("btrc", "zip", "buyer_name")

# Every other column the source publishes. A missing or renamed one stops the download.
COLUMNS = tuple(
    """
    fiscal_year department_name vendor_name transaction_date dollar_amount authority
    government_activity fund_group_name fund_type fund_name fund account_name account_code
    transaction_id expenditure_type settlement_judgment fiscal_month_number fiscal_year_month
    fiscal_year_quarter calendar_month_number calendar_month_year calendar_month data_source
    authority_name authority_link department_number program vendor_id payment_method
    payment_status inv_num invoice_due_date invoice_discount_due_date inv_date inv_line
    inv_dist_line po_num description detailed_item_description unit_price unit_of_measure
    quantity sales_tax_percent sales_tax discount receiver_id po_date po_line_number
    procurement_organization supplier_city supplier_country bu_name site_location
    item_code item_code_name currency value_of_spend vendor_num
    """.split()
)

ROW_LIMIT = 1_000_000  # far above any year; the source returns only 1,000 rows by default
PARALLEL_REQUESTS = 3
ATTEMPTS = 3
TIMEOUT_SECONDS = 120
CHUNK_BYTES = 1024 * 1024


class DownloadError(Exception):
    """The download could not be completed or did not match the source."""


@dataclass(frozen=True)
class Totals:
    row_count: int
    total: Decimal


@dataclass(frozen=True)
class YearFile:
    fiscal_year: int
    file: str
    row_count: int
    total: str
    size_bytes: int
    sha256: str


def download(folder: Path, refresh: bool = False, report: Callable[[str], None] = print) -> dict:
    """Save a checked snapshot in `folder/snapshot` and return its record.

    An existing snapshot is only replaced with `refresh`, and is then kept under a dated name.
    """
    snapshot = folder / "snapshot"
    if snapshot.exists() and not refresh:
        raise DownloadError(f"{snapshot} already exists. Use --refresh to fetch a new one.")

    expected, source_updated = source_totals()
    report(f"Source last updated {source_updated}. Fetching {len(expected)} fiscal years.")

    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix="download-") as temporary:
        new = Path(temporary) / "snapshot"
        new.mkdir()

        def fetch(year: int) -> YearFile:
            year_file = download_year(year, new, expected[year], source_updated)
            report(f"  {year}: {year_file.row_count:>7,} lines  ${Decimal(year_file.total):>17,}")
            return year_file

        with ThreadPoolExecutor(PARALLEL_REQUESTS) as pool:
            try:
                years = list(pool.map(fetch, sorted(expected)))
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise

        record = snapshot_record(
            years,
            source=DATASET_URL,
            filter=PORT_FILTER,
            licence=LICENCE,
            downloaded_at=datetime.now(UTC).isoformat(timespec="seconds"),
            source_updated_at=source_updated,
        )
        (new / "snapshot.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        if snapshot.exists():
            snapshot.rename(unused_name(folder, snapshot))
        new.rename(snapshot)

    return record


def source_totals() -> tuple[dict[int, Totals], str]:
    """Return the source's own row count and total for each year, and when it last changed."""
    query = {
        "$select": "fiscal_year, count(*) as row_count, sum(dollar_amount) as total",
        "$where": PORT_FILTER,
        "$group": "fiscal_year",
    }

    def read() -> tuple[list[dict], str]:
        with open_url(build_url("json", query)) as response:
            return json.loads(body(response).read()), last_updated(response)

    rows, updated = with_retries(read)
    if not rows:
        raise DownloadError("The source returned no fiscal years.")
    if any("fiscal_year" not in row for row in rows):
        raise DownloadError("The source has lines without a fiscal year.")
    totals = {
        int(row["fiscal_year"]): Totals(int(row["row_count"]), Decimal(row["total"]))
        for row in rows
    }
    return totals, updated


def download_year(year: int, folder: Path, expected: Totals, source_updated: str) -> YearFile:
    path = folder / f"payments_{year}.csv"
    query = {
        "$select": ",".join(COLUMNS),
        "$where": f"{PORT_FILTER} AND fiscal_year={year}",
        "$order": ":id",
        "$limit": str(ROW_LIMIT),
    }

    def save() -> str:
        with open_url(build_url("csv", query)) as response, path.open("wb") as file:
            shutil.copyfileobj(body(response), file, CHUNK_BYTES)
            return last_updated(response)

    if with_retries(save) != source_updated:
        raise DownloadError("The source changed during the download. Run it again.")

    year_file = describe_file(year, path)
    if Totals(year_file.row_count, Decimal(year_file.total)) != expected:
        raise DownloadError(
            f"Fiscal year {year} does not match the source: "
            f"got {year_file.row_count:,} lines and ${Decimal(year_file.total):,}, "
            f"expected {expected.row_count:,} lines and ${expected.total:,}."
        )
    return year_file


def describe_file(year: int, path: Path) -> YearFile:
    counted = count_file(path)
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    return YearFile(
        year, path.name, counted.row_count, str(counted.total), path.stat().st_size, digest
    )


def count_file(path: Path) -> Totals:
    """Count and add up a saved file, after checking that its columns are the expected ones."""
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.reader(file)
        header = tuple(next(reader, ()))
        if header != COLUMNS:
            changed = sorted(set(header) ^ set(COLUMNS)) or "their order"
            raise DownloadError(f"The source's columns have changed: {changed}")
        amount = COLUMNS.index("dollar_amount")
        row_count, total = 0, Decimal(0)
        for row in reader:
            row_count += 1
            total += Decimal(row[amount] or 0)
    return Totals(row_count, total)


def snapshot_record(years: list[YearFile], **about: str) -> dict:
    """Describe a set of files. `about` says where they came from and when."""
    fingerprint = "\n".join(f"{year.file} {year.sha256}" for year in years)
    return {
        **about,
        "row_count": sum(year.row_count for year in years),
        "total": str(sum(Decimal(year.total) for year in years)),
        "sha256": hashlib.sha256(fingerprint.encode()).hexdigest(),
        "years": [asdict(year) for year in years],
    }


def unused_name(folder: Path, snapshot: Path) -> Path:
    """Return a dated name for an old snapshot, so a refresh never deletes one."""
    taken = json.loads((snapshot / "snapshot.json").read_text(encoding="utf-8"))["downloaded_at"]
    return folder / f"snapshot-{datetime.fromisoformat(taken):%Y%m%dT%H%M%SZ}"


def build_url(extension: str, query: dict[str, str]) -> str:
    return f"{API_URL}.{extension}?{urllib.parse.urlencode(query)}"


def open_url(url: str):
    request = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})
    context = ssl.create_default_context(cafile=certifi.where())
    return urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=context)


def body(response):
    """Return the response as a readable file, unpacked if the source compressed it."""
    if response.headers.get("Content-Encoding") == "gzip":
        return gzip.GzipFile(fileobj=response)
    return response


def last_updated(response) -> str:
    updated = response.headers.get("X-SODA2-Truth-Last-Modified")
    if not updated:
        raise DownloadError("The source did not say when it last changed.")
    return updated


def with_retries[T](action: Callable[[], T]) -> T:
    """Repeat a request after a dropped connection or a server error, but not after a bad one."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return action()
        except (OSError, HTTPException, EOFError) as error:
            refused = isinstance(error, urllib.error.HTTPError) and (
                error.code < 500 and error.code != 429
            )
            if refused or attempt == ATTEMPTS:
                raise DownloadError(f"The request to the source failed: {error}") from error
            time.sleep(2**attempt)
    raise AssertionError("unreachable")
