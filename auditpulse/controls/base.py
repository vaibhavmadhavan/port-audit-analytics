"""What every control returns, and how an item gets its ID and severity.

A control is a module with these names:

    ID, NAME        such as "CT003" and "Purchase orders dated long after the invoice"
    TESTS           what it counts as tested, such as "purchase orders"
    LIMITS          every number and date in its rule, which its SQL uses by name
    RULES           its rule in words for each `match`, which is "" if it has only one rule
    EXPLANATIONS    what could innocently explain an item
    run             run(connection, limits) -> Result

docs/controls.md explains the rules in full. A test keeps its wording and the one here the same.
"""

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

LEVELS = ("LOW", "MEDIUM", "HIGH")
RAISE_FROM_CENTS = 10_000_000
LOWER_BELOW_CENTS = 500_000

type Limits = dict[str, int | str]


@dataclass(frozen=True)
class Item:
    """One record for a person to review. It doesn't mean that anything improper happened."""

    control_id: str
    match: str  # which of the control's rules found it, or "" if the control has only one
    vendor_key: str
    record_type: str
    record_id: str
    related_ids: tuple[str, ...]  # the earlier records it was compared with
    amount_cents: int
    base_severity: str
    reason: str
    details: dict

    @property
    def item_id(self) -> str:
        """Stay the same in every run, so that memos and reviews keep their item."""
        record = "\x1f".join((self.control_id, self.match, self.record_id))
        return f"{self.control_id}-{hashlib.sha256(record.encode()).hexdigest()[:10]}"

    @property
    def severity(self) -> str:
        """Raise the base severity by one level for a large amount, and lower it for a small one."""
        level = LEVELS.index(self.base_severity)
        if self.amount_cents >= RAISE_FROM_CENTS:
            level += 1
        elif self.amount_cents < LOWER_BELOW_CENTS:
            level -= 1
        return LEVELS[min(max(level, 0), len(LEVELS) - 1)]


@dataclass(frozen=True)
class Result:
    tested: int
    not_testable: dict[str, int]  # reason and number of records
    items: list[Item]


def select(connection: sqlite3.Connection, sql: str, limits: Limits) -> list[dict]:
    cursor = connection.execute(sql, limits)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor]


def count(connection: sqlite3.Connection, sql: str, limits: Limits) -> int:
    return connection.execute(sql, limits).fetchone()[0]


def dollars(cents: int) -> str:
    return f"${Decimal(cents) / 100:,.2f}"


def long_date(text: str) -> str:
    """Write 2022-03-01 as 1 March 2022."""
    day = date.fromisoformat(text)
    return f"{day.day} {day:%B %Y}"
