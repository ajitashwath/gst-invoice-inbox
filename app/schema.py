from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y", "%d %b %Y", "%d-%b-%Y")


def parse_date(text: str) -> str:
    cleaned = (text or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"'{text}' is not a date we can read")


class LineItemOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    description: str = Field(default="", max_length=200)
    hsn_sac: str = Field(default="", max_length=20)
    quantity: float = Field(default=0, ge=-1_000_000, le=1_000_000)
    rate: float = Field(default=0, ge=-1_000_000, le=100_000_000)
    taxable_value: float = Field(default=0, ge=-100_000_000, le=100_000_000)
    gst_rate: float = Field(default=0, ge=0, le=100)
    cgst: float = Field(default=0, ge=-100_000_000, le=100_000_000)
    sgst: float = Field(default=0, ge=-100_000_000, le=100_000_000)
    igst: float = Field(default=0, ge=-100_000_000, le=100_000_000)


class InvoiceOut(BaseModel):

    model_config = ConfigDict(str_strip_whitespace=True)

    supplier_name: str = Field(default="", max_length=200)
    supplier_gstin: str = Field(default="", max_length=20)
    invoice_number: str = Field(default="", max_length=60)
    invoice_date: str = Field(default="", max_length=20)
    place_of_supply: str = Field(default="", max_length=80)
    taxable_value: float = Field(default=0, ge=-100_000_000, le=1_000_000_000)
    cgst: float = Field(default=0, ge=-100_000_000, le=1_000_000_000)
    sgst: float = Field(default=0, ge=-100_000_000, le=1_000_000_000)
    igst: float = Field(default=0, ge=-100_000_000, le=1_000_000_000)
    cess: float = Field(default=0, ge=-100_000_000, le=1_000_000_000)
    total: float = Field(default=0, ge=-100_000_000, le=1_000_000_000)
    line_items: list[LineItemOut] = Field(default_factory=list)
    extraction_method: Literal["pdf-text", "ocr", "llm", "manual"] = "pdf-text"
    notes: list[str] = Field(default_factory=list)

    @field_validator("supplier_gstin")
    @classmethod
    def clean_gstin(cls, value: str) -> str:
        cleaned = "".join(ch for ch in value.upper() if ch.isalnum())
        if cleaned and len(cleaned) > 15:
            raise ValueError("GSTIN is longer than 15 characters")
        return cleaned

    @field_validator("invoice_date")
    @classmethod
    def clean_date(cls, value: str) -> str:
        if not value:
            return ""
        try:
            return parse_date(value)
        except ValueError:
            return value


def today_iso() -> str:
    return date.today().isoformat()
