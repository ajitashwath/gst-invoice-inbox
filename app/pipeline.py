from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
from pathlib import Path

from . import config, extract, gstin
from .db import now, write_audit
from .schema import InvoiceOut
from .validate import RuleResult, summarize, validate_invoice

log = logging.getLogger(__name__)

EDITABLE_TEXT_FIELDS = (
    "supplier_name",
    "supplier_gstin",
    "invoice_number",
    "invoice_date",
    "place_of_supply",
)
EDITABLE_MONEY_FIELDS = ("taxable_value", "cgst", "sgst", "igst", "cess", "total")


def safe_name(filename: str) -> str:
    stem = Path(filename or "document").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", stem)
    return cleaned[-80:] or "document"


def create_document(
    conn: sqlite3.Connection,
    client_id: int,
    fy_id: int,
    filename: str,
    data: bytes,
    user_id: int,
) -> int:
    suffix = Path(filename).suffix.lower()
    digest = hashlib.sha256(data).hexdigest()
    stored = config.UPLOAD_DIR / f"{digest[:16]}_{safe_name(filename)}"
    stored.write_bytes(data)
    cursor = conn.execute(
        "INSERT INTO documents (client_id, fy_id, filename, stored_path, sha256, kind, status, uploaded_by, uploaded_at)"
        " VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?)",
        (client_id, fy_id, safe_name(filename), str(stored), digest, suffix.lstrip("."), user_id, now()),
    )
    document_id = int(cursor.lastrowid)
    write_audit(conn, user_id, "document", document_id, "uploaded", "filename", "", safe_name(filename))
    return document_id


def find_duplicate(conn: sqlite3.Connection, invoice_id: int, values: dict) -> sqlite3.Row | None:
    number = str(values.get("invoice_number") or "").strip()
    supplier = gstin.normalize(str(values.get("supplier_gstin") or ""))
    if not number or not supplier:
        return None
    return conn.execute(
        "SELECT id, invoice_number, invoice_date, status FROM invoices"
        " WHERE client_id = ? AND fy_id = ? AND id <> ?"
        "   AND UPPER(REPLACE(supplier_gstin, ' ', '')) = ?"
        "   AND UPPER(REPLACE(invoice_number, ' ', '')) = ?"
        " ORDER BY id LIMIT 1",
        (
            values["client_id"],
            values["fy_id"],
            invoice_id,
            supplier,
            re.sub(r"\s+", "", number).upper(),
        ),
    ).fetchone()


def run_validation(conn: sqlite3.Connection, invoice_id: int) -> list[RuleResult]:
    invoice = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if invoice is None:
        raise ValueError(f"invoice {invoice_id} does not exist")
    client = conn.execute("SELECT * FROM clients WHERE id = ?", (invoice["client_id"],)).fetchone()
    fy = conn.execute("SELECT * FROM financial_years WHERE id = ?", (invoice["fy_id"],)).fetchone()
    items = list(conn.execute("SELECT * FROM line_items WHERE invoice_id = ? ORDER BY position", (invoice_id,)))
    duplicate = find_duplicate(conn, invoice_id, dict(invoice))
    results = validate_invoice(
        dict(invoice),
        [dict(item) for item in items],
        dict(client),
        dict(fy),
        dict(duplicate) if duplicate is not None else None,
    )
    store_results(conn, invoice_id, results)
    errors, _ = summarize(results)
    status = "approved" if invoice["status"] == "approved" else ("needs_review" if errors else "ready")
    if invoice["status"] == "approved":
        status = "approved"
    conn.execute("UPDATE invoices SET status = ? WHERE id = ?", (status, invoice_id))
    return results


def store_results(conn: sqlite3.Connection, invoice_id: int, results: list[RuleResult]) -> None:
    conn.execute("DELETE FROM validation_results WHERE invoice_id = ?", (invoice_id,))
    conn.executemany(
        "INSERT INTO validation_results (invoice_id, rule_code, severity, field, message, passed)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        [
            (invoice_id, result.rule_code, result.severity, result.field, result.message, 1 if result.passed else 0)
            for result in results
        ],
    )


def _insert_line_items(conn: sqlite3.Connection, invoice_id: int, items: list[dict]) -> None:
    conn.execute("DELETE FROM line_items WHERE invoice_id = ?", (invoice_id,))
    for position, item in enumerate(items, start=1):
        conn.execute(
            "INSERT INTO line_items (invoice_id, position, description, hsn_sac, quantity, rate,"
            " taxable_value, gst_rate, cgst, sgst, igst) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                invoice_id,
                position,
                str(item.get("description") or "")[:200],
                str(item.get("hsn_sac") or "")[:20],
                float(item.get("quantity") or 0),
                float(item.get("rate") or 0),
                float(item.get("taxable_value") or 0),
                float(item.get("gst_rate") or 0),
                float(item.get("cgst") or 0),
                float(item.get("sgst") or 0),
                float(item.get("igst") or 0),
            ),
        )


def store_invoice(
    conn: sqlite3.Connection,
    document_id: int,
    user_id: int,
    invoice: InvoiceOut,
) -> int:
    document = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
    if document is None:
        raise ValueError(f"document {document_id} does not exist")
    existing = conn.execute("SELECT id FROM invoices WHERE document_id = ?", (document_id,)).fetchone()
    values = invoice.model_dump()
    payload = (
        invoice.supplier_name,
        gstin.normalize(invoice.supplier_gstin),
        invoice.invoice_number,
        invoice.invoice_date,
        invoice.place_of_supply,
        invoice.taxable_value,
        invoice.cgst,
        invoice.sgst,
        invoice.igst,
        invoice.cess,
        invoice.total,
        invoice.extraction_method,
    )
    if existing:
        invoice_id = int(existing["id"])
        conn.execute(
            "UPDATE invoices SET supplier_name = ?, supplier_gstin = ?, invoice_number = ?, invoice_date = ?,"
            " place_of_supply = ?, taxable_value = ?, cgst = ?, sgst = ?, igst = ?, cess = ?, total = ?,"
            " extraction_method = ? WHERE id = ?",
            (*payload, invoice_id),
        )
        write_audit(conn, user_id, "invoice", invoice_id, "re-extracted", "document", "", str(document_id))
    else:
        cursor = conn.execute(
            "INSERT INTO invoices (supplier_name, supplier_gstin, invoice_number, invoice_date, place_of_supply,"
            " taxable_value, cgst, sgst, igst, cess, total, extraction_method, status, created_at,"
            " client_id, fy_id, document_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'needs_review', ?, ?, ?, ?)",
            (*payload, now(), document["client_id"], document["fy_id"], document_id),
        )
        invoice_id = int(cursor.lastrowid)
        write_audit(conn, user_id, "invoice", invoice_id, "created", "document", "", str(document_id))
    _insert_line_items(conn, invoice_id, [item for item in values["line_items"]])
    run_validation(conn, invoice_id)
    conn.execute(
        "UPDATE documents SET status = 'processed', error = NULL WHERE id = ?",
        (document_id,),
    )
    return invoice_id


def process_document(conn: sqlite3.Connection, document_id: int, user_id: int) -> dict:
    document = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
    if document is None:
        return {"ok": False, "message": "The document does not exist."}
    path = Path(document["stored_path"])
    try:
        invoice = extract.extract_invoice(path)
    except extract.ExtractionError as exc:
        conn.execute("UPDATE documents SET status = 'failed', error = ? WHERE id = ?", (str(exc), document_id))
        write_audit(conn, user_id, "document", document_id, "extraction_failed", "error", "", str(exc))
        return {"ok": False, "message": str(exc)}
    except Exception as exc:
        log.exception("extraction crashed for document %s", document_id)
        conn.execute("UPDATE documents SET status = 'failed', error = ? WHERE id = ?", (f"Extraction error: {exc}", document_id))
        write_audit(conn, user_id, "document", document_id, "extraction_failed", "error", "", str(exc))
        return {"ok": False, "message": f"Extraction error: {exc}"}
    invoice_id = store_invoice(conn, document_id, user_id, invoice)
    errors, warnings = summarize(run_validation(conn, invoice_id))
    return {
        "ok": True,
        "invoice_id": invoice_id,
        "message": f"Extracted invoice #{invoice_id}: {errors} error(s), {warnings} warning(s).",
    }


def save_manual_entry(conn: sqlite3.Connection, document_id: int, user_id: int, values: dict) -> int:
    invoice = InvoiceOut(
        supplier_name=values.get("supplier_name", ""),
        supplier_gstin=values.get("supplier_gstin", ""),
        invoice_number=values.get("invoice_number", ""),
        invoice_date=values.get("invoice_date", ""),
        place_of_supply=values.get("place_of_supply", ""),
        taxable_value=float(values.get("taxable_value") or 0),
        cgst=float(values.get("cgst") or 0),
        sgst=float(values.get("sgst") or 0),
        igst=float(values.get("igst") or 0),
        cess=float(values.get("cess") or 0),
        total=float(values.get("total") or 0),
        extraction_method="manual",
    )
    invoice_id = store_invoice(conn, document_id, user_id, invoice)
    write_audit(conn, user_id, "invoice", invoice_id, "manual_entry", "fields", "", "entered by hand")
    return invoice_id


def coerce_money(raw: str) -> float:
    cleaned = re.sub(r"[^\d.\-]", "", (raw or "").replace(",", ""))
    if not cleaned:
        return 0.0
    try:
        return round(float(cleaned), 2)
    except ValueError:
        raise ValueError(f"'{raw}' is not a number")


def update_invoice(conn: sqlite3.Connection, invoice_id: int, user_id: int, form: dict) -> list[str]:
    invoice = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if invoice is None:
        raise ValueError("The invoice does not exist.")
    updates: dict[str, object] = {}
    changes: list[str] = []
    for field in EDITABLE_TEXT_FIELDS:
        if field not in form:
            continue
        new_value = (form.get(field) or "").strip()
        if field == "supplier_gstin":
            new_value = gstin.normalize(new_value)
        if field == "place_of_supply":
            code = gstin.parse_state(new_value)
            if code:
                new_value = f"{code}-{gstin.STATE_NAMES[code]}"
        old_value = str(invoice[field] or "")
        if new_value != old_value:
            updates[field] = new_value
            changes.append(f"{field}: '{old_value}' to '{new_value}'")
            write_audit(conn, user_id, "invoice", invoice_id, "field_edited", field, old_value, new_value)
    for field in EDITABLE_MONEY_FIELDS:
        if field not in form:
            continue
        new_value = coerce_money(form.get(field, ""))
        old_value = float(invoice[field] or 0)
        if abs(new_value - old_value) > 0.001:
            updates[field] = new_value
            changes.append(f"{field}: {old_value:.2f} to {new_value:.2f}")
            write_audit(conn, user_id, "invoice", invoice_id, "field_edited", field, f"{old_value:.2f}", f"{new_value:.2f}")
    if updates:
        assignments = ", ".join(f"{field} = ?" for field in updates)
        conn.execute(f"UPDATE invoices SET {assignments} WHERE id = ?", (*updates.values(), invoice_id))
        run_validation(conn, invoice_id)
    return changes


def approve_invoice(conn: sqlite3.Connection, invoice_id: int, user_id: int, override_note: str = "") -> tuple[bool, str]:
    results = run_validation(conn, invoice_id)
    errors, warnings = summarize(results)
    failures = [r for r in results if r.failed and r.severity == "error"]
    note = override_note.strip()
    if errors and len(note) < 10:
        first = failures[0].message if failures else "see the rule list"
        return False, (
            f"Cannot approve: {errors} validation error(s) must be fixed first. {first} "
            "Fix the fields, or write an override reason of at least 10 characters."
        )
    conn.execute(
        "UPDATE invoices SET status = 'approved', reviewed_by = ?, reviewed_at = ?, override_note = ? WHERE id = ?",
        (user_id, now(), note, invoice_id),
    )
    write_audit(
        conn,
        user_id,
        "invoice",
        invoice_id,
        "approved",
        "status",
        "needs_review",
        "approved" + (f" (override: {note})" if note else ""),
    )
    message = f"Invoice approved with {warnings} warning(s)." if warnings else "Invoice approved."
    if note:
        message += " The override reason is in the audit log."
    return True, message


def reject_invoice(conn: sqlite3.Connection, invoice_id: int, user_id: int, reason: str) -> tuple[bool, str]:
    if len(reason.strip()) < 5:
        return False, "Write a short reason for rejecting the invoice."
    conn.execute(
        "UPDATE invoices SET status = 'rejected', reviewed_by = ?, reviewed_at = ? WHERE id = ?",
        (user_id, now(), invoice_id),
    )
    write_audit(conn, user_id, "invoice", invoice_id, "rejected", "status", "needs_review", f"rejected: {reason.strip()}")
    return True, "Invoice rejected."
