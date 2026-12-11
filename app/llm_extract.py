from __future__ import annotations

import json
import logging
from pathlib import Path

import httpx

from . import config
from .schema import InvoiceOut

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You read Indian GST purchase invoices and return JSON only. "
    "Use exactly these keys: supplier_name, supplier_gstin, invoice_number, "
    "invoice_date (YYYY-MM-DD), place_of_supply (for example '27-Maharashtra'), "
    "taxable_value, cgst, sgst, igst, cess, total (numbers, no currency symbols), "
    "line_items (list of objects with description, hsn_sac, quantity, rate, "
    "taxable_value, gst_rate, cgst, sgst, igst). "
    "Copy values as printed on the invoice. Do not correct them, do not compute "
    "missing values, and use empty values when a field is not printed."
)


def llm_extract(text: str, method: str) -> InvoiceOut:
    if not config.OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is not set")
    payload = {
        "model": config.LLM_MODEL,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text[:12000]},
        ],
    }
    with httpx.Client(timeout=60) as client:
        response = client.post(
            f"{config.OPENAI_BASE_URL.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
            json=payload,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
    data = json.loads(content)
    data["extraction_method"] = "llm"
    data.pop("notes", None)
    invoice = InvoiceOut.model_validate(data)
    invoice.notes = [f"Read by LLM ({config.LLM_MODEL}) from {method} text"]
    return invoice
