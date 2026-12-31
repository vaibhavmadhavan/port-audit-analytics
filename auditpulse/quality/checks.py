"""Check the cleaned tables against the raw data before anything uses them.

A blocking check that fails stops the build. The others are reported for a person to look at.
"""

import json
from dataclasses import dataclass, field
from decimal import Decimal

import pandas as pd

from auditpulse.clean.vendors import ids_with_unrelated_names, similar_names

MAX_UNEXPLAINED_REPEATS = 0.01  # share of all lines


@dataclass(frozen=True)
class Check:
    check_id: str
    description: str
    issue_count: int
    population: int
    blocking: bool = False
    allowed: int = 0
    details: list = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.blocking and self.issue_count > self.allowed


def run_checks(
    raw: pd.DataFrame, lines: pd.DataFrame, tables: dict[str, pd.DataFrame], record: dict
) -> list[Check]:
    return [
        source_totals(raw, record),
        lines_accounted_for(raw, lines),
        table_totals(lines, tables),
        links(lines, tables),
        unexplained_repeats(raw, lines),
        empty_lines(raw, lines),
        repeated_lines(raw, lines),
        several_invoice_dates(lines),
        paid_before_invoice(lines),
        unusual_payments(tables["invoice_payments"]),
        review_list(
            "similar_vendor_names",
            "New vendors whose name starts with an older vendor's name (not linked)",
            similar_names(lines),
            len(tables["vendors"]),
        ),
        review_list(
            "unrelated_vendor_names",
            "Vendor IDs used with names that have no word in common",
            ids_with_unrelated_names(lines),
            lines["vendor_id"].nunique(),
        ),
    ]


def as_rows(checks: list[Check]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "check_id": check.check_id,
            "description": check.description,
            "issue_count": check.issue_count,
            "population": check.population,
            "blocking": int(check.blocking),
            "details": json.dumps(check.details),
        }
        for check in checks
    )


def review_list(check_id: str, description: str, details: list, population: int) -> Check:
    return Check(check_id, description, len(details), population, details=details)


def dollars_to_cents(values) -> int:
    """Add up amounts separately from the cleaning code, so that one checks the other."""
    return int(sum(Decimal(value or 0) for value in values) * 100)


def source_totals(raw: pd.DataFrame, record: dict) -> Check:
    actual = {
        int(year): [len(amounts), dollars_to_cents(amounts)]
        for year, amounts in raw.groupby("fiscal_year")["dollar_amount"]
    }
    expected = {
        year["fiscal_year"]: [year["row_count"], dollars_to_cents([year["total"]])]
        for year in record["years"]
    }
    wrong = [
        {"fiscal_year": year, "expected": expected.get(year), "actual": actual.get(year)}
        for year in sorted(expected.keys() | actual.keys())
        if expected.get(year) != actual.get(year)
    ]
    return Check(
        "source_totals",
        "Fiscal years whose line count or total differs from the source",
        len(wrong),
        len(expected),
        blocking=True,
        details=wrong,
    )


def lines_accounted_for(raw: pd.DataFrame, lines: pd.DataFrame) -> Check:
    left_out = raw[~raw["line_id"].isin(lines["line_id"])]
    missing = abs(len(raw) - len(lines) - len(left_out))
    missing += int((left_out["dollar_amount"] != "").sum())
    cents_off = abs(dollars_to_cents(raw["dollar_amount"]) - int(lines["amount_cents"].sum()))
    return Check(
        "lines_accounted_for",
        "Lines or cents lost or added while cleaning",
        missing + cents_off,
        len(raw),
        blocking=True,
    )


def table_totals(lines: pd.DataFrame, tables: dict[str, pd.DataFrame]) -> Check:
    total = int(lines["amount_cents"].sum())
    expected = {
        "invoices": total,
        "invoice_payments": total,
        "purchase_orders": int(lines.loc[lines["po_num"].notna(), "amount_cents"].sum()),
    }
    wrong = [
        {"table": name, "expected_cents": cents, "actual_cents": int(tables[name].net_cents.sum())}
        for name, cents in expected.items()
        if int(tables[name].net_cents.sum()) != cents
    ]
    return Check(
        "table_totals",
        "Tables whose total differs from the payment lines",
        len(wrong),
        len(expected),
        blocking=True,
        details=wrong,
    )


def links(lines: pd.DataFrame, tables: dict[str, pd.DataFrame]) -> Check:
    broken = ~lines["vendor_key"].isin(tables["vendors"]["vendor_key"])
    broken |= ~lines["invoice_key"].isin(tables["invoices"]["invoice_key"])
    broken |= lines.groupby("invoice_key")["vendor_key"].transform("nunique") != 1
    return Check(
        "links",
        "Lines that don't belong to exactly one vendor and one invoice",
        int(broken.sum()),
        len(lines),
        blocking=True,
        details=lines.loc[broken, "line_id"].tolist(),
    )


def repeats(raw: pd.DataFrame, lines: pd.DataFrame) -> pd.DataFrame:
    """Return the payment lines that are identical to an earlier one in every raw column."""
    identical = raw.duplicated([column for column in raw.columns if column != "line_id"])
    return lines[lines["line_id"].isin(raw.loc[identical, "line_id"])]


def unexplained_repeats(raw: pd.DataFrame, lines: pd.DataFrame) -> Check:
    """Find identical lines with no matching reversal.

    On 30 April 2025 the port reversed payments and posted them again, which leaves identical
    lines beside an opposite one. Removing those would cancel real payments, so they are kept.
    Identical lines without a reversal could be a publishing fault that counts money twice.
    """
    key = ["invoice_key", "transaction_id", "invoice_line", "amount_cents"]
    copies = repeats(raw, lines)
    opposite = lines[key].assign(amount_cents=-lines["amount_cents"]).drop_duplicates()
    matched = copies[["line_id", *key]].merge(opposite, on=key, how="left", indicator=True)
    unmatched = matched.loc[matched["_merge"] == "left_only", "line_id"].tolist()
    return Check(
        "unexplained_repeats",
        "Identical lines with no matching reversal",
        len(unmatched),
        len(lines),
        blocking=True,
        allowed=int(len(lines) * MAX_UNEXPLAINED_REPEATS),
        details=unmatched,
    )


def empty_lines(raw: pd.DataFrame, lines: pd.DataFrame) -> Check:
    left_out = raw.loc[~raw["line_id"].isin(lines["line_id"]), "line_id"].tolist()
    return review_list("empty_lines", "Empty lines left out", left_out, len(raw))


def repeated_lines(raw: pd.DataFrame, lines: pd.DataFrame) -> Check:
    found = repeats(raw, lines)["line_id"].tolist()
    return review_list(
        "repeated_lines", "Lines identical to an earlier one (kept)", found, len(lines)
    )


def several_invoice_dates(lines: pd.DataFrame) -> Check:
    dates = lines.groupby("invoice_key")["invoice_date"].nunique()
    return review_list(
        "several_invoice_dates",
        "Invoices with more than one invoice date (the earliest is used)",
        dates.index[dates > 1].tolist(),
        len(dates),
    )


def paid_before_invoice(lines: pd.DataFrame) -> Check:
    early = lines.loc[lines["paid_on"] < lines["invoice_date"], "line_id"].tolist()
    return review_list("paid_before_invoice", "Lines paid before the invoice", early, len(lines))


def unusual_payments(payments: pd.DataFrame) -> Check:
    """A payment normally ends at its first amount, or at zero if it was cancelled.

    Some old payments were posted twice in full, weeks or years apart, with no reversal. The data
    doesn't say why, so they are listed and not changed.
    """
    net = payments["net_cents"]
    odd = payments[(net != 0) & (net != payments["first_posted_cents"])]
    return review_list(
        "changed_payments",
        "Payments that ended at a different amount than first posted",
        odd[["invoice_key", "transaction_id"]].to_dict("records"),
        len(payments),
    )
