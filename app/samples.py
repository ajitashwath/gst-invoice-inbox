from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from . import gstin

CLIENTS = [
    {"key": "sharma", "name": "Sharma Textiles Pvt Ltd", "state": "27", "prefix": "27AABCS1234A1Z"},
    {"key": "nexa", "name": "Nexa Components LLP", "state": "29", "prefix": "29AACFN5678B1Z"},
    {"key": "kaveri", "name": "Kaveri Foods Pvt Ltd", "state": "33", "prefix": "33AAFCK9012C1Z"},
]

SUPPLIERS = [
    {"name": "Deccan Fabrics Pvt Ltd", "city": "Pune", "state": "27", "pan": "AACDE1234F"},
    {"name": "Sunrise Threads", "city": "Surat", "state": "24", "pan": "AAGCS4567H"},
    {"name": "Bharat Dyes and Chemicals", "city": "Ahmedabad", "state": "24", "pan": "AAHCB6789J"},
    {"name": "Precision Tools India", "city": "Bengaluru", "state": "29", "pan": "AAICP2345K"},
    {"name": "Coimbatore Spinners", "city": "Coimbatore", "state": "33", "pan": "AAJCC7890L"},
    {"name": "North Star Packaging", "city": "Delhi", "state": "07", "pan": "AAKCN3456M"},
    {"name": "Ganga Paper Mills", "city": "Kanpur", "state": "09", "pan": "AALCG8901N"},
    {"name": "Konkan Logistics", "city": "Mumbai", "state": "27", "pan": "AAMCK2345P"},
    {"name": "Telangana Polymers", "city": "Hyderabad", "state": "36", "pan": "AANCT6789Q"},
    {"name": "Rajasthan Prints", "city": "Jaipur", "state": "08", "pan": "AAPCR1234R"},
    {"name": "Kolkata Jute Works", "city": "Kolkata", "state": "19", "pan": "AAQCK5678S"},
    {"name": "Madurai Rubber Co", "city": "Madurai", "state": "33", "pan": "AARCM9012T"},
]

ITEMS = [
    ("Cotton fabric roll 40s", "5208", 850.0),
    ("Polyester yarn cone", "5402", 420.0),
    ("Reactive dye drum", "3204", 1850.0),
    ("Carton box 5 ply", "4819", 65.0),
    ("Machine spare bearing", "8482", 240.0),
    ("Packing tape roll", "3919", 40.0),
    ("Shipping carton label", "4821", 12.0),
    ("Industrial grease 1 kg", "3403", 320.0),
    ("Stitching thread spool", "5401", 95.0),
    ("Fabric inspection service", "9987", 1500.0),
]

GST_RATES = [5, 12, 18, 28]

BAD_GSTIN = [3, 11, 17, 25, 31, 39, 45, 53, 59, 67, 73, 87]
TAX_SPLIT = [5, 19, 21, 37, 51, 65, 79, 93]
WRONG_TOTAL = [7, 23, 27, 41, 55, 69, 83, 95]
DUPLICATE = [9, 33, 47, 63, 75, 89]
FOREIGN_POS = [13, 35, 57, 71]
ROUNDING = [15, 43, 77, 91]

FIRST_IMAGE_INDEX = 100
FY_WINDOWS = {
    "2025-26": (date(2025, 4, 1), date(2026, 3, 31)),
    "2026-27": (date(2026, 4, 1), date(2026, 12, 10)),
}


@dataclass
class Invoice:
    index: int
    client: dict
    fy: str
    supplier: dict
    number: str
    invoice_date: date
    place_of_supply: str
    taxable: float
    cgst: float
    sgst: float
    igst: float
    cess: float
    total: float
    items: list[dict] = field(default_factory=list)
    planted: str | None = None

    def fields(self) -> dict:
        return {
            "supplier_name": self.supplier["name"],
            "supplier_gstin": self.supplier["gstin"],
            "invoice_number": self.number,
            "invoice_date": self.invoice_date.strftime("%d-%m-%Y"),
            "place_of_supply": self.place_of_supply,
            "taxable_value": round(self.taxable, 2),
            "cgst": round(self.cgst, 2),
            "sgst": round(self.sgst, 2),
            "igst": round(self.igst, 2),
            "cess": round(self.cess, 2),
            "total": round(self.total, 2),
        }


def _round(value: float) -> float:
    return round(value + 1e-9, 2)


def _supplier_gstin(supplier: dict) -> str:
    return gstin.make_gstin(supplier["state"] + supplier["pan"] + "1Z")


def _build_invoice(index: int, rng: random.Random, saved: list[Invoice]) -> Invoice:
    client = CLIENTS[index % len(CLIENTS)]
    fy = "2025-26" if index < FIRST_IMAGE_INDEX - 40 else "2026-27"
    start, end = FY_WINDOWS[fy]
    if index in TAX_SPLIT or index in FOREIGN_POS:
        candidates = [entry for entry in SUPPLIERS if entry["state"] == client["state"]]
        supplier = dict(rng.choice(candidates))
    else:
        supplier = dict(rng.choice(SUPPLIERS))
    supplier["gstin"] = _supplier_gstin(supplier)
    invoice_date = start + timedelta(days=rng.randint(0, (end - start).days))

    line_count = rng.randint(1, 3)
    items: list[dict] = []
    taxable_total = 0.0
    cgst_total = sgst_total = igst_total = 0.0
    for _ in range(line_count):
        description, hsn, base_rate = rng.choice(ITEMS)
        quantity = rng.choice([1, 2, 3, 5, 8, 10, 12, 25, 40])
        rate = round(base_rate * rng.choice([1, 1, 1, 1.15]), 2)
        taxable = _round(quantity * rate)
        gst_rate = rng.choice(GST_RATES)
        intra = supplier["state"] == client["state"]
        cgst = _round(taxable * gst_rate / 200) if intra else 0.0
        sgst = cgst
        igst = 0.0 if intra else _round(taxable * gst_rate / 100)
        items.append(
            {
                "description": description,
                "hsn_sac": hsn,
                "quantity": quantity,
                "rate": rate,
                "taxable_value": taxable,
                "gst_rate": gst_rate,
                "cgst_rate": gst_rate / 2 if intra else 0,
                "sgst_rate": gst_rate / 2 if intra else 0,
                "igst_rate": 0 if intra else gst_rate,
                "cgst": cgst,
                "sgst": sgst,
                "igst": igst,
            }
        )
        taxable_total += taxable
        cgst_total += cgst
        sgst_total += sgst
        igst_total += igst

    number = f"{supplier['name'][:3].upper()}/{fy}/{index + 1:04d}"
    pos = gstin.state_label(client["state"])
    invoice = Invoice(
        index=index,
        client=client,
        fy=fy,
        supplier=supplier,
        number=number,
        invoice_date=invoice_date,
        place_of_supply=pos,
        taxable=_round(taxable_total),
        cgst=_round(cgst_total),
        sgst=_round(sgst_total),
        igst=_round(igst_total),
        cess=0.0,
        total=0.0,
        items=items,
    )
    invoice.total = _round(invoice.taxable + invoice.cgst + invoice.sgst + invoice.igst + invoice.cess)

    if index in BAD_GSTIN:
        prefix = supplier["gstin"][:14]
        replacement = gstin.ALPHABET[(gstin.ALPHABET.index(supplier["gstin"][14]) + 7) % 36]
        supplier["gstin"] = prefix + replacement
        invoice.planted = "bad_gstin_checksum"
    elif index in TAX_SPLIT:
        intra = supplier["state"] == client["state"]
        if intra:
            full = _round(invoice.taxable * 0.18)
            invoice.cgst = invoice.sgst = 0.0
            invoice.igst = full
            invoice.total = _round(invoice.taxable + full)
            invoice.planted = "tax_split_mismatch"
            invoice.items = [dict(item) for item in items]
    elif index in WRONG_TOTAL:
        invoice.total = _round(invoice.total + 50)
        invoice.planted = "wrong_total"
    elif index in DUPLICATE:
        candidates = [prev for prev in saved if prev.client["key"] == client["key"] and prev.fy == fy]
        if candidates:
            previous = candidates[0]
            invoice.supplier = previous.supplier
            invoice.number = previous.number
            invoice.taxable = previous.taxable
            invoice.cgst, invoice.sgst, invoice.igst = previous.cgst, previous.sgst, previous.igst
            invoice.total = previous.total
            invoice.items = [dict(item) for item in previous.items]
            invoice.planted = "duplicate"
    elif index in FOREIGN_POS:
        other = next(code for code in ("29", "27", "24", "33") if code != supplier["state"])
        invoice.place_of_supply = gstin.state_label(other)
        invoice.planted = "place_of_supply_mismatch"
    elif index in ROUNDING:
        invoice.taxable = _round(invoice.taxable + 0.35)
        invoice.total = _round(invoice.taxable + invoice.cgst + invoice.sgst + invoice.igst + invoice.cess)
        invoice.planted = "rounding_paise"
    return invoice


def _line_item_text(position: int, item: dict) -> str:
    return (
        f"Item {position} | Desc {item['description']} | HSN {item['hsn_sac']} | Qty {item['quantity']:g} | "
        f"Rate {item['rate']:.2f} | Taxable {item['taxable_value']:.2f} | GST {item['gst_rate']:g} | "
        f"CGST% {item['cgst_rate']:g} | SGST% {item['sgst_rate']:g} | IGST% {item['igst_rate']:g} | "
        f"CGST {item['cgst']:.2f} | SGST {item['sgst']:.2f} | IGST {item['igst']:.2f}"
    )


def document_lines(invoice: Invoice) -> list[tuple[str, int, bool]]:
    fields = invoice.fields()
    lines: list[tuple[str, int, bool]] = [
        ("TAX INVOICE", 16, True),
        ("Original for Recipient", 8, False),
        (f"Supplier Name: {fields['supplier_name']}", 10, True),
        (f"Supplier Address: {invoice.supplier['city']}, {gstin.STATE_NAMES[invoice.supplier['state']]}", 9, False),
        (f"Supplier GSTIN: {fields['supplier_gstin']}", 10, False),
        (f"Recipient Name: {invoice.client['name']}", 10, False),
        (f"Recipient GSTIN: {gstin.make_gstin(invoice.client['prefix'])}", 10, False),
        (f"Invoice No: {fields['invoice_number']}", 10, True),
        (f"Invoice Date: {fields['invoice_date']}", 10, False),
        (f"Place of Supply: {fields['place_of_supply']}", 10, False),
        ("Payment Terms: 30 days from invoice date", 9, False),
        ("", 6, False),
    ]
    for position, item in enumerate(invoice.items, start=1):
        lines.append((_line_item_text(position, item), 8, False))
    lines.extend(
        [
            ("", 6, False),
            (f"Taxable Value: {fields['taxable_value']:.2f}", 10, False),
            (f"CGST: {fields['cgst']:.2f}", 10, False),
            (f"SGST: {fields['sgst']:.2f}", 10, False),
            (f"IGST: {fields['igst']:.2f}", 10, False),
            (f"Cess: {fields['cess']:.2f}", 10, False),
            (f"Invoice Total: {fields['total']:.2f}", 12, True),
            ("", 6, False),
            ("Declaration: We declare that this invoice shows the actual price of the goods", 8, False),
            ("described and that all particulars are true and correct.", 8, False),
            ("This is a computer generated invoice.", 8, False),
        ]
    )
    return lines


def write_pdf(path: Path, invoice: Invoice) -> None:
    page_width, page_height = A4
    pdf = canvas.Canvas(str(path), pagesize=A4)
    y = page_height - 55
    for text, size, bold in document_lines(invoice):
        if y < 60:
            pdf.showPage()
            y = page_height - 60
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        pdf.drawString(45, y, text)
        y -= size + 7
    pdf.setTitle(f"Invoice {invoice.number}")
    pdf.showPage()
    pdf.save()


def _font(size: int):
    from PIL import ImageFont

    for candidate in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def write_image(path: Path, invoice: Invoice, rng: random.Random) -> None:
    from PIL import Image, ImageDraw, ImageEnhance

    width, height = 1000, 1300
    image = Image.new("RGB", (width, height), (252, 250, 245))
    draw = ImageDraw.Draw(image)
    y = 40
    for text, size, bold in document_lines(invoice):
        font = _font(max(11, size + 5) if bold else max(10, size + 4))
        draw.text((40, y), text, fill=(25, 25, 30), font=font)
        y += size + 12 if text else 8
    noise = ImageDraw.Draw(image)
    for _ in range(1200):
        x, y0 = rng.randint(0, width - 1), rng.randint(0, height - 1)
        shade = rng.randint(215, 245)
        noise.point((x, y0), fill=(shade, shade, shade))
    gradient = Image.new("L", (width, 1))
    for x in range(width):
        gradient.putpixel((x, 0), int(255 - 40 * (x / width)))
    gradient = gradient.resize((width, height))
    image = Image.composite(image, ImageEnhance.Brightness(image).enhance(0.85), gradient.point(lambda v: 255 - v))
    image = image.rotate(-1.4, expand=True, fillcolor=(250, 248, 243))
    image = ImageEnhance.Contrast(image).enhance(0.95)
    image.save(path, "JPEG", quality=72)


def generate_all(output_dir: Path, count: int = 150, seed: int = 20261207) -> dict:
    rng = random.Random(seed)
    pdf_dir = output_dir / "pdf"
    image_dir = output_dir / "images"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    image_dir.mkdir(parents=True, exist_ok=True)
    manifest: list[dict] = []
    saved: list[Invoice] = []

    for index in range(count):
        invoice = _build_invoice(index, rng, saved)
        if index >= FIRST_IMAGE_INDEX:
            name = f"SCAN-{index + 1:04d}.jpg"
            write_image(image_dir / name, invoice, rng)
            relative = f"images/{name}"
            kind = "image"
        else:
            name = f"INV-{index + 1:04d}.pdf"
            write_pdf(pdf_dir / name, invoice)
            relative = f"pdf/{name}"
            kind = "pdf"
        saved.append(invoice)
        manifest.append(
            {
                "file": relative,
                "kind": kind,
                "client_key": invoice.client["key"],
                "fy_label": invoice.fy,
                "planted": invoice.planted,
                "document_fields": invoice.fields(),
                "line_item_count": len(invoice.items),
            }
        )

    data = {
        "generated_with_seed": seed,
        "count": len(manifest),
        "planted_errors": {
            "total": sum(1 for entry in manifest if entry["planted"]),
            "by_type": {},
        },
        "invoices": manifest,
    }
    for entry in manifest:
        if entry["planted"]:
            bucket = data["planted_errors"]["by_type"]
            bucket[entry["planted"]] = bucket.get(entry["planted"], 0) + 1
    (output_dir / "manifest.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Generate synthetic GST invoices.")
    parser.add_argument("--out", default="samples", help="output folder")
    parser.add_argument("--count", type=int, default=150)
    args = parser.parse_args()
    result = generate_all(Path(args.out), args.count)
    print(f"Wrote {result['count']} invoices to {args.out}")
    print(f"Planted errors: {result['planted_errors']}")
