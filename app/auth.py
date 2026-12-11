from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3

from .db import now

ITERATIONS = 240_000


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("The password must have at least 8 characters.")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    expected = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iterations)
    ).hex()
    return hmac.compare_digest(expected, digest)


def create_user(
    conn: sqlite3.Connection,
    email: str,
    name: str,
    password: str,
    is_admin: bool = False,
    client_ids: list[int] | None = None,
) -> int:
    cursor = conn.execute(
        "INSERT INTO users (email, name, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?, ?)",
        (email.strip().lower(), name.strip(), hash_password(password), 1 if is_admin else 0, now()),
    )
    user_id = int(cursor.lastrowid)
    for client_id in client_ids or []:
        conn.execute("INSERT INTO user_clients (user_id, client_id) VALUES (?, ?)", (user_id, client_id))
    return user_id


def authenticate(conn: sqlite3.Connection, email: str, password: str) -> sqlite3.Row | None:
    row = conn.execute("SELECT * FROM users WHERE email = ?", ((email or "").strip().lower(),)).fetchone()
    if row and verify_password(password, row["password_hash"]):
        return row
    return None


def user_client_ids(conn: sqlite3.Connection, user: sqlite3.Row | dict) -> list[int]:
    if int(user["is_admin"]):
        return [row["id"] for row in conn.execute("SELECT id FROM clients ORDER BY id")]
    return [row["client_id"] for row in conn.execute("SELECT client_id FROM user_clients WHERE user_id = ?", (user["id"],))]


def visible_clients(conn: sqlite3.Connection, user: sqlite3.Row | dict) -> list[sqlite3.Row]:
    ids = user_client_ids(conn, user)
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    return list(conn.execute(f"SELECT * FROM clients WHERE id IN ({placeholders}) ORDER BY name", ids))


def can_access_client(conn: sqlite3.Connection, user: sqlite3.Row | dict, client_id: int) -> bool:
    return int(client_id) in user_client_ids(conn, user)
