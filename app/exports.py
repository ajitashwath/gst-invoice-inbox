from __future__ import annotations

import csv
import io
import sqlite3
from calendar import month_name
from typing import Iterable
from xml.sax.saxutils import escape

HEADERS = [
    "Client",
    "Client GSTIN",
    "Supplier",
    "Supplier GSTIN",
    "Invoice No",
    "Invoice Date",
    "Place of Supply",
    "Taxable Value",
    "CGST",
    "SGST",
    "IGST",
    "Cess",
    "Invoice Total",
    "Status",
    "Approved By",
    "Approved At",
]


def fetch_approved(
    conn: sqlite3.Connection,
    client_id: int,
    fy_id: int,
    month: str = "",
) -> list[sqlite3.Row]:
    query = (
        "SELECT i.*, c.name AS client_name, c.gstin AS client_gstin, u.name AS reviewer_name"
        " FROM invoices i"
        " JOIN clients c ON c.id = i.client_id"
        " LEFT JOIN users u ON u.id = i.reviewed_by"
        " WHERE i.status = 'approved' AND i.client_id = ? AND i.fy_id = ?"
    )
    params: list[object] = [client_id, fy_id]
    if month:
        query += " AND substr(i.invoice_date, 1, 7) = ?"
        params.append(month)
    query += " ORDER BY i.invoice_date, i.invoice_number"
    return list(conn.execute(query, params))


def invoices_to_csv(rows: Iterable[sqlite3.Row]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(HEADERS)
    for row in rows:
        writer.writerow(
            [
                row["client_name"],
                row["client_gstin"],
                row["supplier_name"],
                row["supplier_gstin"],
                row["invoice_number"],
                row["invoice_date"],
                row["place_of_supply"],
                f"{row['taxable_value']:.2f}",
                f"{row['cgst']:.2f}",
                f"{row['sgst']:.2f}",
                f"{row['igst']:.2f}",
                f"{row['cess']:.2f}",
                f"{row['total']:.2f}",
                row["status"],
                row["reviewer_name"] or "",
                row["reviewed_at"] or "",
            ]
        )
    return buffer.getvalue()


def _ledger(name: str, amount: float, debit: bool) -> str:
    sign = "-" if debit else ""
    return (
        "      <LEDGERENTRIES.LIST>\n"
        f"        <LEDGERNAME>{escape(name)}</LEDGERNAME>\n"
        "        <ISDEEMEDPOSITIVE>" + ("Yes" if debit else "No") + "</ISDEEMEDPOSITIVE>\n"
        f"        <AMOUNT>{sign}{amount:.2f}</AMOUNT>\n"
        "      </LEDGERENTRIES.LIST>\n"
    )


def invoices_to_tally_xml(rows: Iterable[sqlite3.Row], company_name: str) -> str:
    vouchers: list[str] = []
    for row in rows:
        vouchers.append(
            "    <TALLYMESSAGE xmlns:UDF=\"TallyUDF\">\n"
            "      <VOUCHER VCHTYPE=\"Purchase\" ACTION=\"Create\" OBJVIEW=\"Invoice Voucher View\">\n"
            f"        <DATE>{row['invoice_date'].replace('-', '')}</DATE>\n"
            "        <VOUCHERTYPENAME>Purchase</VOUCHERTYPENAME>\n"
            f"        <VOUCHERNUMBER>{escape(row['invoice_number'])}</VOUCHERNUMBER>\n"
            f"        <REFERENCE>{escape(row['invoice_number'])}</REFERENCE>\n"
            f"        <PARTYLEDGERNAME>{escape(row['supplier_name'])}</PARTYLEDGERNAME>\n"
            f"        <NARRATION>GSTIN {escape(row['supplier_gstin'])}; POS {escape(row['place_of_supply'])}</NARRATION>\n"
            f"        <GSTREGISTRATIONTYPE>Regular</GSTREGISTRATIONTYPE>\n"
            f"        <PARTYGSTIN>{escape(row['supplier_gstin'])}</PARTYGSTIN>\n"
            + _ledger("Purchase - GST", float(row["taxable_value"]), True)
            + (_ledger("CGST", float(row["cgst"]), True) if float(row["cgst"]) else "")
            + (_ledger("SGST", float(row["sgst"]), True) if float(row["sgst"]) else "")
            + (_ledger("IGST", float(row["igst"]), True) if float(row["igst"]) else "")
            + (_ledger("Cess", float(row["cess"]), True) if float(row["cess"]) else "")
            + _ledger(str(row["supplier_name"]), float(row["total"]), False)
            + "      </VOUCHER>\n"
            "    </TALLYMESSAGE>\n"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<ENVELOPE>\n"
        "  <HEADER>\n"
        "    <TALLYREQUEST>Import Data</TALLYREQUEST>\n"
        "  </HEADER>\n"
        "  <BODY>\n"
        "    <IMPORTDATA>\n"
        "      <REQUESTDESC>\n"
        "        <REPORTNAME>Vouchers</REPORTNAME>\n"
        "        <STATICVARIABLES>\n"
        f"          <SVCURRENTCOMPANY>{escape(company_name)}</SVCURRENTCOMPANY>\n"
        "        </STATICVARIABLES>\n"
        "      </REQUESTDESC>\n"
        "      <REQUESTDATA>\n"
        + "".join(vouchers)
        + "      </REQUESTDATA>\n"
        "    </IMPORTDATA>\n"
        "  </BODY>\n"
        "</ENVELOPE>\n"
    )


def month_label(year_month: str) -> str:
    try:
        year, month = year_month.split("-")
        return f"{month_name[int(month)]} {year}"
    except (ValueError, IndexError):
        return year_month


def purchase_register(
    conn: sqlite3.Connection,
    client_id: int,
    fy_id: int,
    month: str = "",
    status: str = "approved",
) -> dict:
    query = (
        "SELECT i.*, substr(i.invoice_date, 1, 7) AS ym FROM invoices i"
        " WHERE i.client_id = ? AND i.fy_id = ?"
    )
    params: list[object] = [client_id, fy_id]
    if status:
        query += " AND i.status = ?"
        params.append(status)
    if month:
        query += " AND substr(i.invoice_date, 1, 7) = ?"
        params.append(month)
    query += " ORDER BY i.invoice_date, i.invoice_number"
    rows = [row for row in conn.execute(query, params)]

    months: dict[str, dict] = {}
    suppliers: dict[str, dict] = {}
    for row in rows:
        bucket = months.setdefault(
            row["ym"], {"label": month_label(row["ym"]), "count": 0, "taxable": 0.0, "tax": 0.0, "total": 0.0}
        )
        bucket["count"] += 1
        bucket["taxable"] += float(row["taxable_value"])
        bucket["tax"] += float(row["cgst"]) + float(row["sgst"]) + float(row["igst"]) + float(row["cess"])
        bucket["total"] += float(row["total"])

        supplier = suppliers.setdefault(
            row["supplier_gstin"], {"name": row["supplier_name"], "gstin": row["supplier_gstin"], "count": 0, "taxable": 0.0, "total": 0.0}
        )
        supplier["count"] += 1
        supplier["taxable"] += float(row["taxable_value"])
        supplier["total"] += float(row["total"])

    totals = {
        "count": len(rows),
        "taxable": round(sum(float(row["taxable_value"]) for row in rows), 2),
        "cgst": round(sum(float(row["cgst"]) for row in rows), 2),
        "sgst": round(sum(float(row["sgst"]) for row in rows), 2),
        "igst": round(sum(float(row["igst"]) for row in rows), 2),
        "cess": round(sum(float(row["cess"]) for row in rows), 2),
        "total": round(sum(float(row["total"]) for row in rows), 2),
    }
    return {
        "rows": rows,
        "months": [months[key] for key in sorted(months)],
        "suppliers": sorted(suppliers.values(), key=lambda item: item["name"].lower()),
        "totals": totals,
    }
