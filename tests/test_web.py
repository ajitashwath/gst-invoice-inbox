from __future__ import annotations

import json
from pathlib import Path

from app import db


def login(client, email="admin@firm.local", password="Admin@2026"):
    return client.post("/login", data={"email": email, "password": password, "next": "/dashboard"}, follow_redirects=False)


def fy_id(client_key_index: int, label: str = "2026-27") -> int:
    with db.get_db() as conn:
        row = conn.execute(
            "SELECT f.id FROM financial_years f JOIN clients c ON c.id = f.client_id WHERE c.id = ? AND f.label = ?",
            (client_key_index, label),
        ).fetchone()
    return int(row["id"])


def upload(web_client, client_id: int, filename: str, data: bytes, label: str = "2026-27"):
    return web_client.post(
        "/upload",
        data={"client_id": str(client_id), "fy_id": str(fy_id(client_id, label))},
        files=[("files", (filename, data, "application/pdf"))],
        follow_redirects=False,
    )


def test_health_endpoint(web_client):
    response = web_client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_pages_require_login(web_client):
    response = web_client.get("/dashboard", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_login_rejects_wrong_password(web_client):
    response = login(web_client, password="wrong-password")
    assert response.status_code == 401
    assert "do not match" in response.text


def test_login_and_dashboard(web_client):
    response = login(web_client)
    assert response.status_code == 303
    dashboard = web_client.get("/dashboard")
    assert dashboard.status_code == 200
    assert "Processing dashboard" in dashboard.text
    assert "Sharma Textiles Pvt Ltd" in dashboard.text


def test_upload_extract_review_approve_export(web_client, sample_dir, empty_app):
    assert login(web_client).status_code == 303
    client_id = empty_app["sharma"]
    pdf = Path(sample_dir) / "pdf" / "INV-0001.pdf"
    response = upload(web_client, client_id, pdf.name, pdf.read_bytes(), label="2025-26")
    assert response.status_code == 303

    manifest = json.loads((Path(sample_dir) / "manifest.json").read_text(encoding="utf-8"))
    expected = next(entry for entry in manifest["invoices"] if entry["file"] == "pdf/INV-0001.pdf")
    with db.get_db() as conn:
        invoice = conn.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 1").fetchone()
        results = list(conn.execute("SELECT * FROM validation_results WHERE invoice_id = ?", (invoice["id"],)))
    assert invoice is not None
    assert invoice["supplier_name"] == expected["document_fields"]["supplier_name"]
    assert invoice["invoice_number"] == expected["document_fields"]["invoice_number"]
    assert invoice["taxable_value"] == expected["document_fields"]["taxable_value"]
    assert invoice["taxable_value"] > 0
    assert invoice["status"] in {"ready", "needs_review"}
    assert any(rule["rule_code"] == "R02" and rule["passed"] for rule in results)

    review = web_client.get(f"/invoices/{invoice['id']}/review")
    assert review.status_code == 200
    assert "Validation rules" in review.text
    assert "Approve for export" in review.text

    approve = web_client.post(f"/invoices/{invoice['id']}/approve", data={"override_note": ""}, follow_redirects=False)
    assert approve.status_code == 303
    with db.get_db() as conn:
        status = conn.execute("SELECT status FROM invoices WHERE id = ?", (invoice["id"],)).fetchone()["status"]
    assert status == "approved"

    csv_export = web_client.get(f"/exports/csv?client_id={client_id}&fy_id={fy_id(client_id, '2025-26')}")
    assert csv_export.status_code == 200
    assert expected["document_fields"]["supplier_name"] in csv_export.text
    assert "Invoice No" in csv_export.text

    xml_export = web_client.get(f"/exports/tally.xml?client_id={client_id}&fy_id={fy_id(client_id, '2025-26')}")
    assert xml_export.status_code == 200
    assert "<TALLYMESSAGE" in xml_export.text
    assert "VCHTYPE=\"Purchase\"" in xml_export.text


def test_duplicate_upload_is_flagged(web_client, sample_dir, empty_app):
    assert login(web_client).status_code == 303
    client_id = empty_app["sharma"]
    pdf = Path(sample_dir) / "pdf" / "INV-0001.pdf"
    upload(web_client, client_id, pdf.name, pdf.read_bytes(), label="2025-26")
    upload(web_client, client_id, "copy-of-invoice.pdf", pdf.read_bytes(), label="2025-26")

    with db.get_db() as conn:
        latest = conn.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 1").fetchone()
        duplicate_rule = conn.execute(
            "SELECT * FROM validation_results WHERE invoice_id = ? AND rule_code = 'R14'", (latest["id"],)
        ).fetchone()
    assert duplicate_rule["passed"] == 0
    assert latest["status"] == "needs_review"
    assert "already recorded" in duplicate_rule["message"]


def test_wrong_total_sample_is_caught(web_client, sample_dir, empty_app):
    assert login(web_client).status_code == 303
    client_id = empty_app["sharma"]
    pdf = Path(sample_dir) / "pdf" / "INV-0008.pdf"
    upload(web_client, client_id, pdf.name, pdf.read_bytes(), label="2025-26")
    with db.get_db() as conn:
        invoice = conn.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 1").fetchone()
        rule = conn.execute(
            "SELECT * FROM validation_results WHERE invoice_id = ? AND rule_code = 'R10'", (invoice["id"],)
        ).fetchone()
    assert rule["passed"] == 0
    assert invoice["status"] == "needs_review"


def test_approval_blocked_until_error_fixed_or_overridden(web_client, sample_dir, empty_app):
    assert login(web_client).status_code == 303
    client_id = empty_app["sharma"]
    pdf = Path(sample_dir) / "pdf" / "INV-0008.pdf"
    upload(web_client, client_id, pdf.name, pdf.read_bytes(), label="2025-26")
    with db.get_db() as conn:
        invoice = conn.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 1").fetchone()

    blocked = web_client.post(f"/invoices/{invoice['id']}/approve", data={"override_note": "short"}, follow_redirects=True)
    assert "must be fixed first" in blocked.text
    with db.get_db() as conn:
        assert conn.execute("SELECT status FROM invoices WHERE id = ?", (invoice["id"],)).fetchone()["status"] != "approved"

    allowed = web_client.post(
        f"/invoices/{invoice['id']}/approve",
        data={"override_note": "Supplier confirmed the total by email on 10-12-2026"},
        follow_redirects=True,
    )
    assert "approved" in allowed.text.lower()
    with db.get_db() as conn:
        row = conn.execute("SELECT status, override_note FROM invoices WHERE id = ?", (invoice["id"],)).fetchone()
        audit = conn.execute(
            "SELECT * FROM audit_log WHERE entity = 'invoice' AND entity_id = ? AND action = 'approved'",
            (invoice["id"],),
        ).fetchone()
    assert row["status"] == "approved"
    assert "email" in row["override_note"]
    assert audit is not None and "override" in audit["new_value"]


def test_field_edit_is_audited_and_revalidated(web_client, sample_dir, empty_app):
    assert login(web_client).status_code == 303
    client_id = empty_app["sharma"]
    pdf = Path(sample_dir) / "pdf" / "INV-0008.pdf"
    upload(web_client, client_id, pdf.name, pdf.read_bytes(), label="2025-26")
    with db.get_db() as conn:
        invoice = conn.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 1").fetchone()
        correct_total = round(invoice["taxable_value"] + invoice["cgst"] + invoice["sgst"] + invoice["igst"] + invoice["cess"], 2)

    response = web_client.post(
        f"/invoices/{invoice['id']}/review",
        data={
            "supplier_name": invoice["supplier_name"],
            "supplier_gstin": invoice["supplier_gstin"],
            "invoice_number": invoice["invoice_number"],
            "invoice_date": invoice["invoice_date"],
            "place_of_supply": invoice["place_of_supply"],
            "taxable_value": f"{invoice['taxable_value']:.2f}",
            "cgst": f"{invoice['cgst']:.2f}",
            "sgst": f"{invoice['sgst']:.2f}",
            "igst": f"{invoice['igst']:.2f}",
            "cess": f"{invoice['cess']:.2f}",
            "total": f"{correct_total:.2f}",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with db.get_db() as conn:
        updated = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice["id"],)).fetchone()
        audit = conn.execute(
            "SELECT * FROM audit_log WHERE entity = 'invoice' AND entity_id = ? AND field = 'total'"
            " AND action = 'field_edited'",
            (invoice["id"],),
        ).fetchone()
        open_errors = conn.execute(
            "SELECT COUNT(*) c FROM validation_results WHERE invoice_id = ? AND passed = 0 AND severity = 'error'",
            (invoice["id"],),
        ).fetchone()["c"]
    assert updated["total"] == correct_total
    assert audit is not None
    assert open_errors == 0
    assert updated["status"] == "ready"


def test_staff_cannot_open_another_clients_invoice(web_client, sample_dir, empty_app):
    assert login(web_client).status_code == 303
    pdf = Path(sample_dir) / "pdf" / "INV-0001.pdf"
    upload(web_client, empty_app["sharma"], pdf.name, pdf.read_bytes())
    with db.get_db() as conn:
        invoice_id = conn.execute("SELECT id FROM invoices ORDER BY id DESC LIMIT 1").fetchone()["id"]
    web_client.post("/logout")
    assert login(web_client, "meera@firm.local", "Staff@2026").status_code == 303

    blocked = web_client.get(f"/invoices/{invoice_id}/review", follow_redirects=False)
    assert blocked.status_code == 404
    assert web_client.get("/invoices").text.count("Sharma Textiles") == 0


def test_bad_file_type_is_rejected(web_client, empty_app):
    assert login(web_client).status_code == 303
    response = web_client.post(
        "/upload",
        data={"client_id": str(empty_app["sharma"]), "fy_id": str(fy_id(empty_app["sharma"]))},
        files=[("files", ("notes.exe", b"MZ", "application/octet-stream"))],
        follow_redirects=True,
    )
    assert "not allowed" in response.text
    with db.get_db() as conn:
        assert conn.execute("SELECT COUNT(*) c FROM documents").fetchone()["c"] == 0


def test_manual_entry_creates_invoice(web_client, empty_app, sample_dir):
    assert login(web_client).status_code == 303
    client_id = empty_app["sharma"]
    with db.get_db() as conn:
        document_id = int(
            conn.execute(
                "INSERT INTO documents (client_id, fy_id, filename, stored_path, sha256, kind, status, uploaded_by, uploaded_at)"
                " VALUES (?, ?, 'scan.jpg', ?, 'x', 'jpg', 'failed', 1, '2026-12-11T10:00:00+00:00')",
                (client_id, fy_id(client_id), str(Path(sample_dir) / "pdf" / "INV-0001.pdf")),
            ).lastrowid
        )
    response = web_client.post(
        f"/documents/{document_id}/manual",
        data={
            "supplier_name": "Deccan Fabrics Pvt Ltd",
            "supplier_gstin": "27AACDE1234F1Z5",
            "invoice_number": "MAN/1",
            "invoice_date": "2026-05-11",
            "place_of_supply": "27-Maharashtra",
            "taxable_value": "1000",
            "cgst": "90",
            "sgst": "90",
            "igst": "0",
            "cess": "0",
            "total": "1180",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with db.get_db() as conn:
        invoice = conn.execute("SELECT * FROM invoices WHERE invoice_number = 'MAN/1'").fetchone()
    assert invoice is not None
    assert invoice["extraction_method"] == "manual"
