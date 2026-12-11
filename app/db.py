from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    gstin       TEXT NOT NULL,
    state_code  TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS financial_years (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id   INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    label       TEXT NOT NULL,
    start_date  TEXT NOT NULL,
    end_date    TEXT NOT NULL,
    UNIQUE (client_id, label)
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_clients (
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, client_id)
);

CREATE TABLE IF NOT EXISTS documents (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id    INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    fy_id        INTEGER NOT NULL REFERENCES financial_years(id) ON DELETE CASCADE,
    filename     TEXT NOT NULL,
    stored_path  TEXT NOT NULL,
    sha256       TEXT NOT NULL,
    kind         TEXT NOT NULL,
    status       TEXT NOT NULL,
    error        TEXT,
    uploaded_by  INTEGER REFERENCES users(id),
    uploaded_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invoices (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id      INTEGER UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
    client_id        INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    fy_id            INTEGER NOT NULL REFERENCES financial_years(id) ON DELETE CASCADE,
    supplier_name    TEXT NOT NULL DEFAULT '',
    supplier_gstin   TEXT NOT NULL DEFAULT '',
    invoice_number   TEXT NOT NULL DEFAULT '',
    invoice_date     TEXT NOT NULL DEFAULT '',
    place_of_supply  TEXT NOT NULL DEFAULT '',
    taxable_value    REAL NOT NULL DEFAULT 0,
    cgst             REAL NOT NULL DEFAULT 0,
    sgst             REAL NOT NULL DEFAULT 0,
    igst             REAL NOT NULL DEFAULT 0,
    cess             REAL NOT NULL DEFAULT 0,
    total            REAL NOT NULL DEFAULT 0,
    extraction_method TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'needs_review',
    reviewed_by      INTEGER REFERENCES users(id),
    reviewed_at      TEXT,
    override_note    TEXT,
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS line_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id    INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    position      INTEGER NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    hsn_sac       TEXT NOT NULL DEFAULT '',
    quantity      REAL NOT NULL DEFAULT 0,
    rate          REAL NOT NULL DEFAULT 0,
    taxable_value REAL NOT NULL DEFAULT 0,
    gst_rate      REAL NOT NULL DEFAULT 0,
    cgst          REAL NOT NULL DEFAULT 0,
    sgst          REAL NOT NULL DEFAULT 0,
    igst          REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS validation_results (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    rule_code  TEXT NOT NULL,
    severity   TEXT NOT NULL,
    field      TEXT NOT NULL,
    message    TEXT NOT NULL,
    passed     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL,
    user_id    INTEGER REFERENCES users(id),
    entity     TEXT NOT NULL,
    entity_id  INTEGER NOT NULL,
    action     TEXT NOT NULL,
    field      TEXT NOT NULL DEFAULT '',
    old_value  TEXT NOT NULL DEFAULT '',
    new_value  TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_documents_client ON documents(client_id, status);
CREATE INDEX IF NOT EXISTS idx_invoices_client ON invoices(client_id, fy_id, status);
CREATE INDEX IF NOT EXISTS idx_invoices_number ON invoices(client_id, supplier_gstin, invoice_number);
CREATE INDEX IF NOT EXISTS idx_validation_invoice ON validation_results(invoice_id);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity, entity_id);
"""


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect() -> sqlite3.Connection:
    config.ensure_dirs()
    conn = sqlite3.connect(config.db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db() -> None:
    config.ensure_dirs()
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def write_audit(
    conn: sqlite3.Connection,
    user_id: int | None,
    entity: str,
    entity_id: int,
    action: str,
    field: str = "",
    old_value: str = "",
    new_value: str = "",
) -> None:
    conn.execute(
        "INSERT INTO audit_log (at, user_id, entity, entity_id, action, field, old_value, new_value)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (now(), user_id, entity, entity_id, action, field, old_value, new_value),
    )
