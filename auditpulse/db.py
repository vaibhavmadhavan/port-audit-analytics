"""Create the database. Its tables are defined in schema.sql."""

import sqlite3
from pathlib import Path

import pandas as pd

SCHEMA = Path(__file__).with_name("schema.sql")


def create(path: Path) -> sqlite3.Connection:
    """Create an empty database at `path`, which must not exist yet."""
    if path.exists():
        raise FileExistsError(path)
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA.read_text(encoding="utf-8"))
    return connection


def columns(connection: sqlite3.Connection, table: str) -> list[str]:
    return [row[0] for row in connection.execute("SELECT name FROM pragma_table_info(?)", (table,))]


def fill(connection: sqlite3.Connection, table: str, rows: pd.DataFrame) -> None:
    """Write the table's own columns from `rows`, ignoring any working columns."""
    rows[columns(connection, table)].to_sql(table, connection, if_exists="append", index=False)
