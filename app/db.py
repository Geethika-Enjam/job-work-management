from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DATABASE_PATH = Path(__file__).resolve().parent.parent / "job_work.db"

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_number TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    subcontractor TEXT NOT NULL,
    total_quantity INTEGER NOT NULL CHECK(total_quantity > 0),
    due_date TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dispatch_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    challan_number TEXT NOT NULL UNIQUE,
    quantity INTEGER NOT NULL CHECK(quantity <> 0),
    entry_type TEXT NOT NULL CHECK(entry_type IN ('dispatch', 'reversal', 'adjustment')),
    original_entry_id INTEGER REFERENCES dispatch_entries(id),
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS return_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    accepted_quantity INTEGER NOT NULL,
    rejected_quantity INTEGER NOT NULL,
    rework_quantity INTEGER NOT NULL,
    scrap_quantity INTEGER NOT NULL,
    entry_type TEXT NOT NULL CHECK(entry_type IN ('return', 'reversal', 'adjustment')),
    original_entry_id INTEGER REFERENCES return_entries(id),
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK(accepted_quantity + rejected_quantity + rework_quantity + scrap_quantity <> 0)
);
CREATE INDEX IF NOT EXISTS idx_dispatch_order ON dispatch_entries(order_id);
CREATE INDEX IF NOT EXISTS idx_return_order ON return_entries(order_id);
"""


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    connection = sqlite3.connect(path or DATABASE_PATH, timeout=30, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def initialize(path: str | Path | None = None) -> None:
    with connect(path) as connection:
        connection.executescript(SCHEMA)


@contextmanager
def immediate_transaction(path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    connection = connect(path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
