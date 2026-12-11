from __future__ import annotations

import logging
import re
from pathlib import Path

from pypdf import PdfReader

from . import config
from .schema import InvoiceOut, LineItemOut

log = logging.getLogger(__name__)

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
OCR_MISSING_MESSAGE = (
    "No text layer found and the OCR engine (Tesseract) is not installed on this "
    "computer. Install Tesseract (see README) and set TESSERACT_CMD, or enter the "
    "invoice fields by hand with 'Enter fields by hand'."
)


class ExtractionError(Exception):


    pass
def read_text(path: Path) -> tuple[str, str]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        text = _pdf_text(path)
        if len(text.strip()) < 40:
            raise ExtractionError(
                "This PDF has no readable text layer (it is probably a scan). "
                "Upload the page as an image, or install Tesseract for OCR, or "
                "enter the fields by hand."
            )
        return text, "pdf-text"
    if suffix in IMAGE_SUFFIXES:
        return _ocr_text(path), "ocr"
    raise ExtractionError(f"Unsupported file type: {suffix}")


def _pdf_text(path: Path) -> str:
    try:
        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise ExtractionError(f"Could not read the PDF: {exc}") from exc
    return "\n".join(pages)


def ocr_available() -> bool:
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return False
    if config.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
    try:
        pytesseract.get_tesseract_version()
    except Exception:
        return False
    return True


def _ocr_text(path: Path) -> str:
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise ExtractionError(OCR_MISSING_MESSAGE) from exc
    if config.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
    try:
        with Image.open(path) as image:
            text = pytesseract.image_to_string(image, config="--psm 6")
    except Exception as exc:
        raise ExtractionError(OCR_MISSING_MESSAGE + f" ({exc})") from exc
    if len(text.strip()) < 20:
        raise ExtractionError("OCR found almost no text on this image. Try a clearer scan.")
    return text


def to_float(value: str | None) -> float:
    cleaned = re.sub(r"[^\d.\-]", "", (value or "").replace(",", ""))
    if not cleaned or cleaned in {"-", ".", "-."}:
        return 0.0
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return 0.0


def _search(patterns: list[str], text: str, flags: int = re.IGNORECASE | re.MULTILINE) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, flags)
        if match and match.group(1):
            return match.group(1).strip()
    return ""


ITEM_PREFIXES = {
    "HSN": "hsn_sac",
    "SAC": "hsn_sac",
    "QTY": "quantity",
    "RATE": "rate",
    "TAXABLE": "taxable_value",
    "GST": "gst_rate",
    "CGST%": "cgst_rate",
    "SGST%": "sgst_rate",
    "IGST%": "igst_rate",
    "CGST": "cgst",
    "SGST": "sgst",
    "IGST": "igst",
}


def _parse_line_item(raw: str) -> LineItemOut | None:
    fields: dict[str, object] = {}
    description = ""
    for token in [part.strip() for part in raw.split("|")]:
        if not token:
            continue
        key, _, value = token.partition(" ")
        key = key.upper().rstrip(":")
        if key.startswith("ITEM"):
            continue
        if key in ("DESC", "DESCRIPTION"):
            description = value.strip()
        elif key in ITEM_PREFIXES:
            target = ITEM_PREFIXES[key]
            if target in ("hsn_sac",):
                fields[target] = value.strip()
            elif target.endswith("_rate"):
                fields[target] = to_float(value)
            else:
                fields[target] = to_float(value)
        elif not description:
            description = token
    if not description and not fields:
        return None
    data = {key: value for key, value in fields.items() if not key.endswith("_rate")}
    rates = {key: float(value) for key, value in fields.items() if key.endswith("_rate")}
    gst_rate = float(fields.get("gst_rate", 0) or 0) or (
        rates.get("cgst_rate", 0) + rates.get("sgst_rate", 0) + rates.get("igst_rate", 0)
    )
    return LineItemOut(
        description=description[:200],
        hsn_sac=str(fields.get("hsn_sac", ""))[:20],
        quantity=float(fields.get("quantity", 0) or 0),
        rate=float(fields.get("rate", 0) or 0),
        taxable_value=float(fields.get("taxable_value", 0) or 0),
        gst_rate=min(gst_rate, 100),
        cgst=float(fields.get("cgst", 0) or 0),
        sgst=float(fields.get("sgst", 0) or 0),
        igst=float(fields.get("igst", 0) or 0),
    )


def parse_text(text: str) -> dict:
    supplier_gstin = _search(
        [r"supplier\s*gstin\s*[:\-]\s*([0-9A-Za-z]{15})", r"(?:seller|vendor)\s*gstin\s*[:\-]\s*([0-9A-Za-z]{15})"],
        text,
    ) or _search([r"gstin\s*[:\-]\s*([0-9A-Za-z]{15})"], text)

    items: list[LineItemOut] = []
    for match in re.finditer(r"^[ \t]*item\s*\d*\s*\|.*$", text, re.IGNORECASE | re.MULTILINE):
        item = _parse_line_item(match.group(0))
        if item is not None:
            items.append(item)

    data = {
        "supplier_name": _search(
            [r"supplier\s*name\s*[:\-]\s*(.+)", r"(?:seller|vendor)\s*name\s*[:\-]\s*(.+)", r"^m/s\.?\s*(.+)$"], text
        ),
        "supplier_gstin": supplier_gstin,
        "invoice_number": _search(
            [r"invoice\s*(?:no|number|#)\.?\s*[:\-]\s*([A-Za-z0-9][A-Za-z0-9/\-_\.]*)", r"bill\s*no\.?\s*[:\-]\s*(\S+)"],
            text,
        ),
        "invoice_date": _search(
            [
                r"invoice\s*date\s*[:\-]\s*([0-9]{1,2}[-/.][0-9]{1,2}[-/.][0-9]{4})",
                r"invoice\s*date\s*[:\-]\s*([0-9]{1,2}[-/. ][A-Za-z]{3,9}[-/. ][0-9]{4})",
                r"invoice\s*date\s*[:\-]\s*([0-9]{4}-[0-9]{2}-[0-9]{2})",
                r"date\s*[:\-]\s*([0-9]{1,2}[-/.][0-9]{1,2}[-/.][0-9]{4})",
            ],
            text,
        ),
        "place_of_supply": _search(
            [r"place\s*of\s*supply\s*[:\-]\s*([0-9]{2}\s*[-–]\s*[A-Za-z .&]+)", r"place\s*of\s*supply\s*[:\-]\s*(.+)", r"\bpos\s*[:\-]\s*(.+)", r"state\s*[:\-]\s*(\d{2}\s*[-–]\s*[A-Za-z .&]+)"],
            text,
        ),
        "taxable_value": _search(
            [r"taxable\s*value\s*[:\-]\s*(?:rs\.?|inr|₹)?\s*([\d,]+\.?\d*)", r"total\s*taxable\s*[:\-]\s*([\d,]+\.?\d*)"],
            text,
        ),
        "cgst": _search([r"^\s*(?:total\s*)?cgst\s*(?:@[^:\n]*)?[:\-]\s*(?:rs\.?|inr|₹)?\s*([\d,]+\.?\d*)"], text),
        "sgst": _search([r"^\s*(?:total\s*)?sgst\s*(?:@[^:\n]*)?[:\-]\s*(?:rs\.?|inr|₹)?\s*([\d,]+\.?\d*)"], text),
        "igst": _search([r"^\s*(?:total\s*)?igst\s*(?:@[^:\n]*)?[:\-]\s*(?:rs\.?|inr|₹)?\s*([\d,]+\.?\d*)"], text),
        "cess": _search([r"^\s*cess\s*(?:@[^:\n]*)?[:\-]\s*(?:rs\.?|inr|₹)?\s*([\d,]+\.?\d*)"], text),
        "total": _search(
            [
                r"invoice\s*total\s*[:\-]\s*(?:rs\.?|inr|₹)?\s*([\d,]+\.?\d*)",
                r"(?:grand\s*)?total\s*(?:amount)?\s*[:\-]\s*(?:rs\.?|inr|₹)?\s*([\d,]+\.?\d*)",
            ],
            text,
        ),
        "line_items": [item.model_dump() for item in items],
        "notes": [],
    }
    for key in ("taxable_value", "cgst", "sgst", "igst", "cess", "total"):
        data[key] = to_float(str(data[key]))
    data["place_of_supply"] = re.sub(r"\s*[-–]\s*", "-", data["place_of_supply"]).strip()
    return data


def extract_invoice(path: Path) -> InvoiceOut:
    text, method = read_text(path)
    if config.LLM_EXTRACTION and config.OPENAI_API_KEY:
        from .llm_extract import llm_extract

        try:
            return llm_extract(text, method)
        except Exception as exc:
            log.warning("LLM extraction failed for %s, falling back to rules: %s", path.name, exc)
    data = parse_text(text)
    data["extraction_method"] = method
    return InvoiceOut.model_validate(data)
