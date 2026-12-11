import csv
import io
import xml.etree.ElementTree as ET

import pytest

from app import db, exports


@pytest.fixture()
def export_data():
    from app import seed

    seed.reset_database()
    with db.get_db() as conn:
        clients = seed.create_clients(conn)
        client_id = clients["sharma"]
        fy = conn.execute(
            "SELECT * FROM financial_years WHERE client_id = ? AND label = '2026-27'", (client_id,)
        ).fetchone()
        rows = [
            ("Deccan Fabrics Pvt Ltd", "27AACDE1234F1Z5", "DEC/2026-27/0001", "2026-05-10", 1000.0, 90.0, 90.0, 0.0, 1180.0),
            ("Precision Tools India", "29AAICP2345K1Z9", "PRE/2026-27/0002", "2026-05-18", 2000.0, 0.0, 0.0, 360.0, 2360.0),
        ]
        for name, gstin_value, number, day, taxable, cgst, sgst, igst, total in rows:
            conn.execute(
                "INSERT INTO invoices (client_id, fy_id, supplier_name, supplier_gstin, invoice_number,"
                " invoice_date, place_of_supply, taxable_value, cgst, sgst, igst, cess, total, status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, '27-Maharashtra', ?, ?, ?, ?, 0, ?, 'approved', '2026-06-01')",
                (client_id, fy["id"], name, gstin_value, number, day, taxable, cgst, sgst, igst, total),
            )
        conn.execute(
            "INSERT INTO invoices (client_id, fy_id, supplier_name, supplier_gstin, invoice_number,"
            " invoice_date, place_of_supply, taxable_value, cgst, sgst, igst, cess, total, status, created_at)"
            " VALUES (?, ?, 'Pending Supplier', '27AACDE1234F1Z5', 'PEN/2026-27/0003', '2026-05-20',"
            " '27-Maharashtra', 500, 45, 45, 0, 0, 590, 'needs_review', '2026-06-01')",
            (client_id, fy["id"]),
        )
    return client_id, fy["id"]


def test_csv_has_only_approved_rows(export_data):
    client_id, fy_id = export_data
    with db.get_db() as conn:
        rows = exports.fetch_approved(conn, client_id, fy_id)
    body = exports.invoices_to_csv(rows)
    parsed = list(csv.DictReader(io.StringIO(body)))
    assert len(parsed) == 2
    assert parsed[0]["Invoice No"] == "DEC/2026-27/0001"
    assert parsed[0]["Invoice Total"] == "1180.00"
    assert all(row["Status"] == "approved" for row in parsed)
    assert "Pending Supplier" not in body


def test_register_totals_match_invoices(export_data):
    client_id, fy_id = export_data
    with db.get_db() as conn:
        data = exports.purchase_register(conn, client_id, fy_id)
    assert data["totals"]["count"] == 2
    assert data["totals"]["taxable"] == pytest.approx(3000.0)
    assert data["totals"]["cgst"] == pytest.approx(90.0)
    assert data["totals"]["igst"] == pytest.approx(360.0)
    assert data["totals"]["total"] == pytest.approx(3540.0)
    assert sum(month["total"] for month in data["months"]) == pytest.approx(data["totals"]["total"])


def test_register_month_filter(export_data):
    client_id, fy_id = export_data
    with db.get_db() as conn:
        data = exports.purchase_register(conn, client_id, fy_id, month="2026-05")
        empty = exports.purchase_register(conn, client_id, fy_id, month="2026-07")
    assert data["totals"]["count"] == 2
    assert empty["totals"]["count"] == 0


def test_tally_xml_structure_and_balance(export_data):
    client_id, fy_id = export_data
    with db.get_db() as conn:
        rows = exports.fetch_approved(conn, client_id, fy_id)
    body = exports.invoices_to_tally_xml(rows, "Sharma Textiles Pvt Ltd")
    root = ET.fromstring(body)
    assert root.tag == "ENVELOPE"
    vouchers = root.findall("./BODY/IMPORTDATA/REQUESTDATA/TALLYMESSAGE/VOUCHER")
    assert len(vouchers) == 2
    for voucher in vouchers:
        assert voucher.get("VCHTYPE") == "Purchase"
        assert voucher.get("ACTION") == "Create"
        assert voucher.findtext("VOUCHERTYPENAME") == "Purchase"
        assert voucher.findtext("DATE") and len(voucher.findtext("DATE")) == 8
        assert voucher.findtext("PARTYGSTIN")
        amounts = [float(entry.findtext("AMOUNT")) for entry in voucher.findall("LEDGERENTRIES.LIST")]
        assert sum(amounts) == pytest.approx(0.0, abs=0.01), "voucher must balance to zero"
        credit = [entry for entry in voucher.findall("LEDGERENTRIES.LIST") if entry.findtext("ISDEEMEDPOSITIVE") == "No"]
        assert len(credit) == 1, "exactly one supplier credit line"


def test_tally_xml_escapes_names(export_data):
    client_id, fy_id = export_data
    with db.get_db() as conn:
        conn.execute("UPDATE invoices SET supplier_name = 'Ram & Sons <Textiles>' WHERE invoice_number = 'DEC/2026-27/0001'")
        rows = exports.fetch_approved(conn, client_id, fy_id)
    body = exports.invoices_to_tally_xml(rows, "Firm & Co")
    assert "Ram &amp; Sons &lt;Textiles&gt;" in body
    ET.fromstring(body)
