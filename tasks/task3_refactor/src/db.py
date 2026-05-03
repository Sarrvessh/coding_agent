"""Raw SQLite connection module."""

import sqlite3
import os

_DB_PATH = os.environ.get("DB_PATH", ":memory:")
_connection: sqlite3.Connection | None = None


def get_connection() -> sqlite3.Connection:
    """Return a module-level SQLite connection (create if needed)."""
    global _connection
    if _connection is None:
        _connection = sqlite3.connect(_DB_PATH, check_same_thread=False)
        _connection.row_factory = sqlite3.Row
        _init_schema(_connection)
    return _connection


def reset_connection(db_path: str = ":memory:"):
    """Reset the connection (used in tests to get a fresh in-memory DB)."""
    global _connection, _DB_PATH
    if _connection is not None:
        _connection.close()
    _DB_PATH = db_path
    _connection = None


def _init_schema(conn: sqlite3.Connection):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product TEXT NOT NULL,
            amount REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    """)
    conn.commit()
