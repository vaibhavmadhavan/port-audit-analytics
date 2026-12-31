"""Turn the downloaded files into payment lines, invoices, payments and purchase orders.

Nothing is corrected silently. A value that can't be read stops the build, and the only lines
left out are completely empty ones.
"""

import hashlib
import json
from pathlib import Path

import pandas as pd

# The port's new system starts here. The old one ends on 17 September 2024.
NEW_SYSTEM_FROM = "2024-10-01"
PORT_SOURCE, CITY_SOURCE = "HARBOR-ERP", "FMS"

REQUIRED = [
    "data_source",
    "vendor_id",
    "vendor_name",
    "transaction_id",
    "transaction_date",
    "dollar_amount",
    "inv_num",
    "inv_date",
]
# Filled in even when the rest of the line is empty.
ALWAYS_FILLED = ["line_id", "fiscal_year", "department_name"]


class DataError(Exception):
    """The payment files can't be used as they are."""


def read_snapshot(folder: Path) -> tuple[pd.DataFrame, dict]:
    """Read every payment file unchanged, adding only a `line_id`, and the snapshot record."""
    record_file = folder / "snapshot.json"
    if not record_file.exists():
        raise DataError(f"No payment data in {folder}. For the port, run `auditpulse download`.")
    record = json.loads(record_file.read_text(encoding="utf-8"))

    files = []
    for year in record["years"]:
        path = folder / year["file"]
        with path.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != year["sha256"]:
                raise DataError(f"{path.name} has changed since it was downloaded.")
        files.append(pd.read_csv(path, dtype=str, keep_default_na=False))
    raw = pd.concat(files, ignore_index=True)
    raw.insert(0, "line_id", line_ids(raw))
    return raw, record


def line_ids(raw: pd.DataFrame) -> pd.Series:
    """Identify each line by a hash of its content, because the source has no line number.

    Identical lines get -2, -3 and so on. IDs stay the same when the data is downloaded again.
    """
    hashes = pd.Series(
        [
            hashlib.sha256("\x1f".join(row).encode()).hexdigest()[:16]
            for row in raw.itertuples(index=False, name=None)
        ],
        index=raw.index,
        dtype=str,
    )
    copy = hashes.groupby(hashes).cumcount() + 1
    return hashes.where(copy == 1, hashes + "-" + copy.astype(str))


def clean_lines(raw: pd.DataFrame) -> pd.DataFrame:
    """Return one row per payment line, without the completely empty lines."""
    empty = (raw.drop(columns=ALWAYS_FILLED) == "").all(axis=1)
    source = raw[~empty]

    for column in REQUIRED:
        stop_if(source[column] == "", source, column, "is missing")
    known = source["data_source"].isin([PORT_SOURCE, CITY_SOURCE])
    stop_if(~known, source, "data_source", "isn't a known system")

    lines = pd.DataFrame(
        {
            "line_id": source["line_id"],
            "vendor_id": source["vendor_id"],
            "vendor_name": source["vendor_name"],
            "transaction_id": source["transaction_id"],
            "paid_on": to_date(source, "transaction_date"),
            "amount_cents": to_cents(source, "dollar_amount"),
            "invoice_number": source["inv_num"],
            "invoice_date": to_date(source, "inv_date"),
            "due_date": to_date(source, "invoice_due_date"),
            "invoice_line": source["inv_line"] + "/" + source["inv_dist_line"],
            "po_num": blank_to_none(source["po_num"]),
            "po_date": to_date(source, "po_date"),
            "description": blank_to_none(source["description"]),
            "item_code": blank_to_none(source["item_code"]),
            "unit": blank_to_none(source["unit_of_measure"]),
            "unit_price": to_number(source, "unit_price"),
            "quantity": to_number(source, "quantity"),
        }
    )
    stop_if(lines["po_num"].notna() & lines["po_date"].isna(), source, "po_date", "is missing")

    lines["system"] = "old"
    lines.loc[lines["paid_on"] >= NEW_SYSTEM_FROM, "system"] = "new"
    lines.loc[source["data_source"] == CITY_SOURCE, "system"] = "city"
    lines["invoice_key"] = (
        lines["system"] + ":" + lines["vendor_id"] + ":" + lines["invoice_number"]
    )
    return lines


def build_invoices(lines: pd.DataFrame) -> pd.DataFrame:
    """One row per invoice number, vendor ID and system.

    Vendor IDs are kept apart here even when they belong to one vendor. Otherwise the same
    invoice paid under two IDs, which CT001 looks for, would disappear into one row.
    """
    invoices = lines.groupby("invoice_key", as_index=False, sort=False).agg(
        vendor_key=("vendor_key", "first"),
        system=("system", "first"),
        invoice_number=("invoice_number", "first"),
        invoice_date=("invoice_date", "min"),
        due_date=("due_date", "min"),
        net_cents=("amount_cents", "sum"),
        first_paid_on=("paid_on", "min"),
    )
    invoices["number_cleaned"] = clean_number(invoices["invoice_number"])
    return invoices


def build_invoice_payments(lines: pd.DataFrame) -> pd.DataFrame:
    """One row per invoice and payment, with reversals netted off.

    The source's own `CANCELLED` label isn't used: since September 2025 it is on every negative
    line, including small deductions. A payment counts as cancelled when it adds up to zero.
    """
    key = ["invoice_key", "transaction_id"]
    payments = lines.groupby(key, as_index=False, sort=False).agg(
        vendor_key=("vendor_key", "first"),
        first_paid_on=("paid_on", "min"),
        net_cents=("amount_cents", "sum"),
    )
    by_day = lines.groupby([*key, "paid_on"], as_index=False)["amount_cents"].sum()
    first_day = by_day.drop_duplicates(key).rename(columns={"amount_cents": "first_posted_cents"})
    payments = payments.merge(first_day[[*key, "first_posted_cents"]], on=key, validate="1:1")

    payments["status"] = "paid"
    payments.loc[payments["net_cents"] == 0, "status"] = "cancelled"
    payments.loc[payments["net_cents"] < 0, "status"] = "credit"
    return payments


def build_purchase_orders(lines: pd.DataFrame) -> pd.DataFrame:
    """One row per order number, vendor and system, dated by its earliest order date."""
    return (
        lines[lines["po_num"].notna()]
        .groupby("po_key", as_index=False, sort=False)
        .agg(
            po_num=("po_num", "first"),
            vendor_key=("vendor_key", "first"),
            system=("system", "first"),
            po_date=("po_date", "min"),
            first_invoice_date=("invoice_date", "min"),
            net_cents=("amount_cents", "sum"),
        )
    )


def clean_number(numbers: pd.Series) -> pd.Series:
    """Drop case, punctuation, spaces and leading zeros, unless nothing would be left."""
    cleaned = numbers.str.upper().str.replace(r"[^A-Z0-9]", "", regex=True).str.lstrip("0")
    return cleaned.where(cleaned != "", numbers)


def to_cents(source: pd.DataFrame, column: str) -> pd.Series:
    """Convert text such as -12.5 to -1250 without going through a rounded decimal."""
    parts = source[column].str.extract(r"^(-?)(\d+)(?:\.(\d{1,2}))?$")
    stop_if(parts[1].isna(), source, column, "isn't an amount in dollars and cents")
    cents = parts[1].astype("int64") * 100
    cents += parts[2].fillna("0").str.ljust(2, "0").astype("int64")
    return cents.where(parts[0] != "-", -cents)


def to_date(source: pd.DataFrame, column: str) -> pd.Series:
    values = source[column]
    parsed = pd.to_datetime(values, format="%Y-%m-%dT%H:%M:%S.%f", errors="coerce")
    stop_if(parsed.isna() & (values != ""), source, column, "isn't a date")
    return blank_to_none(values.str[:10])


def to_number(source: pd.DataFrame, column: str) -> pd.Series:
    parsed = pd.to_numeric(source[column], errors="coerce")
    stop_if(parsed.isna() & (source[column] != ""), source, column, "isn't a number")
    return parsed.astype("float64")


def blank_to_none(values: pd.Series) -> pd.Series:
    return values.where(values != "", None)


def stop_if(bad: pd.Series, source: pd.DataFrame, column: str, problem: str) -> None:
    if bad.any():
        examples = ", ".join(source.loc[bad, "line_id"].head(3))
        raise DataError(f"{column} {problem} on {bad.sum():,} lines, such as {examples}.")
