from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

from . import auth, config, db, gstin, pipeline, samples

USERS = [
    {"email": "admin@firm.local", "name": "Ajit Ashwath (admin)", "password": "Admin@2026", "admin": True, "clients": None},
    {"email": "arjun@firm.local", "name": "Arjun Nair", "password": "Staff@2026", "admin": False, "clients": ["sharma", "nexa"]},
    {"email": "meera@firm.local", "name": "Meera Iyer", "password": "Staff@2026", "admin": False, "clients": ["kaveri"]},
]


def _unlink_with_retry(path: Path, attempts: int = 20) -> None:
    for attempt in range(attempts):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1)


def reset_database() -> None:
    config.ensure_dirs()
    for suffix in ("", "-wal", "-shm"):
        _unlink_with_retry(Path(str(config.db_path()) + suffix))
    shutil.rmtree(config.UPLOAD_DIR, ignore_errors=True)
    config.ensure_dirs()
    db.init_db()


def create_clients(conn) -> dict[str, int]:
    created: dict[str, int] = {}
    for spec in samples.CLIENTS:
        gstin_value = gstin.make_gstin(spec["prefix"])
        cursor = conn.execute(
            "INSERT INTO clients (name, gstin, state_code, created_at) VALUES (?, ?, ?, datetime('now'))",
            (spec["name"], gstin_value, spec["state"]),
        )
        client_id = int(cursor.lastrowid)
        created[spec["key"]] = client_id
        for label, (start, end) in samples.FY_WINDOWS.items():
            conn.execute(
                "INSERT INTO financial_years (client_id, label, start_date, end_date) VALUES (?, ?, ?, ?)",
                (client_id, label, start.isoformat(), end.isoformat()),
            )
    return created


def create_users(conn, clients: dict[str, int]) -> None:
    for spec in USERS:
        client_ids = [clients[key] for key in spec["clients"]] if spec["clients"] else []
        auth.create_user(conn, spec["email"], spec["name"], spec["password"], spec["admin"], client_ids)


def fy_id_for(conn, client_id: int, label: str) -> int:
    row = conn.execute(
        "SELECT id FROM financial_years WHERE client_id = ? AND label = ?", (client_id, label)
    ).fetchone()
    if row is None:
        start, end = samples.FY_WINDOWS[label]
        cursor = conn.execute(
            "INSERT INTO financial_years (client_id, label, start_date, end_date) VALUES (?, ?, ?, ?)",
            (client_id, label, start.isoformat(), end.isoformat()),
        )
        return int(cursor.lastrowid)
    return int(row["id"])


def load_samples(conn, clients: dict[str, int], admin_id: int, include_images: bool = False) -> dict:
    manifest_path = config.SAMPLES_DIR / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(
            f"No sample invoices found at {manifest_path}. Run 'python -m app.samples' first."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    imported = skipped_bad = 0
    failed = []
    planted_found = 0
    planted_total = 0
    for entry in manifest["invoices"]:
        if entry["kind"] == "image" and not include_images:
            continue
        client_id = clients[entry["client_key"]]
        fy_id = fy_id_for(conn, client_id, entry["fy_label"])
        path = config.SAMPLES_DIR / entry["file"]
        document_id = pipeline.create_document(
            conn, client_id, fy_id, path.name, path.read_bytes(), admin_id
        )
        outcome = pipeline.process_document(conn, document_id, admin_id)
        if outcome["ok"]:
            imported += 1
            if entry["planted"]:
                planted_total += 1
                failed_rules = conn.execute(
                    "SELECT COUNT(*) c FROM validation_results WHERE invoice_id = ? AND passed = 0",
                    (outcome["invoice_id"],),
                ).fetchone()["c"]
                if failed_rules:
                    planted_found += 1
        else:
            failed.append((path.name, outcome["message"]))
    return {
        "imported": imported,
        "failed": failed,
        "planted_total": planted_total,
        "planted_found": planted_found,
        "skipped": skipped_bad,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up the sample workspace.")
    parser.add_argument("--reset", action="store_true", help="delete the database and uploads first")
    parser.add_argument("--include-images", action="store_true", help="also import the photographed invoices")
    args = parser.parse_args()

    reset_database()
    with db.get_db() as conn:
        clients = create_clients(conn)
        create_users(conn, clients)
        admin = conn.execute("SELECT id FROM users WHERE email = 'admin@firm.local'").fetchone()
        result = load_samples(conn, clients, int(admin["id"]), args.include_images)
        counts = {
            status: conn.execute("SELECT COUNT(*) c FROM invoices WHERE status = ?", (status,)).fetchone()["c"]
            for status in ("needs_review", "ready", "approved", "rejected")
        }

    print("Sample workspace ready.")
    print(f"  database : {config.db_path()}")
    print(f"  clients  : {len(clients)}")
    print("  logins   : admin@firm.local / Admin@2026  (all clients)")
    print("             arjun@firm.local / Staff@2026  (Sharma Textiles, Nexa Components)")
    print("             meera@firm.local / Staff@2026  (Kaveri Foods)")
    print(f"  invoices : {result['imported']} imported")
    print(f"     needs review {counts['needs_review']}, ready {counts['ready']}, "
          f"approved {counts['approved']}, rejected {counts['rejected']}")
    print(f"  planted errors caught by validation: {result['planted_found']} of {result['planted_total']}")
    if result["failed"]:
        print(f"  files with no data: {len(result['failed'])} (open them in the app to enter fields by hand)")
        for name, reason in result["failed"][:5]:
            print(f"     {name}: {reason}")
    print("Start the app:  python run.py    then open http://127.0.0.1:8000")


if __name__ == "__main__":
    main()
