from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

from . import gstin

TOLERANCE = 0.5
TOTAL_TOLERANCE = 1.0
CGST_SGST_RATES = {0.0, 2.5, 6.0, 9.0, 14.0}
IGST_RATES = {0.0, 5.0, 12.0, 18.0, 28.0}

RULE_CATALOG: dict[str, tuple[str, str]] = {
    "R01": ("error", "Supplier GSTIN must be 15 characters with a valid format."),
    "R02": ("error", "The GSTIN check character must match the checksum rule."),
    "R03": ("warning", "The supplier name is empty."),
    "R04": ("error", "The invoice number is missing."),
    "R05": ("error", "The invoice date is missing or cannot be read."),
    "R06": ("error", "The invoice date must fall inside the selected financial year."),
    "R07": ("error", "The place of supply is missing."),
    "R08": ("error", "Inter-state supply must charge IGST only; intra-state must charge CGST and SGST only."),
    "R09": ("error", "CGST and SGST must be equal for an intra-state supply."),
    "R10": ("error", "Taxable value plus taxes must equal the invoice total."),
    "R11": ("warning", "Line item taxable values must add up to the invoice taxable value."),
    "R12": ("warning", "GST rates must be a standard rate and CGST must match SGST."),
    "R13": ("warning", "The invoice total has paise; tax invoices are normally rounded to the rupee."),
    "R14": ("error", "The same supplier invoice number already exists for this client and year."),
    "R15": ("error", "Amounts must not be negative on a purchase invoice."),
    "R16": ("warning", "A line item has no HSN or SAC code."),
}


@dataclass
class RuleResult:
    rule_code: str
    severity: str
    field: str
    message: str
    passed: bool

    @property
    def failed(self) -> bool:
        return not self.passed


def _money(value: float) -> str:
    return f"{value:,.2f}"


def _result(code: str, passed: bool, detail: str = "", field: str = "") -> RuleResult:
    severity = RULE_CATALOG[code][0]
    base = RULE_CATALOG[code][1]
    message = base if passed else (f"{base} {detail}".strip())
    return RuleResult(rule_code=code, severity=severity, field=field, message=message, passed=passed)


def validate_invoice(
    invoice: Mapping[str, object],
    line_items: Sequence[Mapping[str, object]],
    client: Mapping[str, object],
    fy: Mapping[str, object],
    duplicate: Mapping[str, object] | None = None,
) -> list[RuleResult]:
    results: list[RuleResult] = []

    supplier_gstin = str(invoice.get("supplier_gstin") or "")
    taxable = float(invoice.get("taxable_value") or 0)
    cgst = float(invoice.get("cgst") or 0)
    sgst = float(invoice.get("sgst") or 0)
    igst = float(invoice.get("igst") or 0)
    cess = float(invoice.get("cess") or 0)
    total = float(invoice.get("total") or 0)

    if not supplier_gstin:
        results.append(_result("R01", False, "No GSTIN was found on the document.", "supplier_gstin"))
    elif not gstin.has_valid_format(supplier_gstin):
        results.append(
            _result("R01", False, f"Found '{supplier_gstin}'.", "supplier_gstin")
        )
    else:
        results.append(_result("R01", True))

    if gstin.has_valid_format(supplier_gstin):
        expected = gstin.checksum_char(supplier_gstin[:14])
        ok = gstin.checksum_ok(supplier_gstin)
        detail = (
            f"Found '{supplier_gstin}', the check character should be '{expected}'."
            if not ok
            else ""
        )
        results.append(_result("R02", ok, detail, "supplier_gstin"))
    else:
        results.append(_result("R02", False, "The GSTIN format must be fixed before the checksum can be tested.", "supplier_gstin"))

    results.append(_result("R03", bool(str(invoice.get("supplier_name") or "").strip()), "", "supplier_name"))

    number = str(invoice.get("invoice_number") or "").strip()
    results.append(_result("R04", bool(number), "", "invoice_number"))

    raw_date = str(invoice.get("invoice_date") or "").strip()
    date_ok = len(raw_date) == 10 and raw_date[4] == "-" and raw_date[7] == "-"
    results.append(
        _result("R05", date_ok, f"Found '{raw_date}'." if raw_date else "No date was found.", "invoice_date")
    )

    start = str(fy.get("start_date") or "")
    end = str(fy.get("end_date") or "")
    if date_ok and start and end:
        in_fy = start <= raw_date <= end
        results.append(
            _result(
                "R06",
                in_fy,
                f"The date {raw_date} is outside {fy.get('label')} ({start} to {end}).",
                "invoice_date",
            )
        )

    pos_raw = str(invoice.get("place_of_supply") or "").strip()
    pos_state = gstin.parse_state(pos_raw)
    results.append(
        _result("R07", bool(pos_state), f"Found '{pos_raw}'." if pos_raw else "No place of supply was found.", "place_of_supply")
    )

    supplier_state = gstin.state_code(supplier_gstin)
    if pos_state and supplier_state:
        intra = pos_state == supplier_state
        if intra:
            split_ok = igst <= TOLERANCE and cgst > 0
            detail = (
                f"This is an intra-state supply ({gstin.state_label(supplier_state)} to itself), "
                f"so IGST must be zero, but IGST is {_money(igst)}."
            )
            results.append(_result("R08", split_ok, detail, "igst"))
            equal_ok = abs(cgst - sgst) <= TOLERANCE
            results.append(
                _result(
                    "R09",
                    equal_ok,
                    f"CGST {_money(cgst)} differs from SGST {_money(sgst)}.",
                    "cgst",
                )
            )
        else:
            cross_ok = cgst <= TOLERANCE and sgst <= TOLERANCE and igst > 0
            detail = (
                f"This is an inter-state supply ({gstin.state_label(supplier_state)} to "
                f"{gstin.state_label(pos_state)}), so IGST is required, but CGST is "
                f"{_money(cgst)} and SGST is {_money(sgst)}."
            )
            results.append(_result("R08", cross_ok, detail, "igst"))
            results.append(_result("R09", True))
    else:
        results.append(_result("R08", False, "The state codes cannot be compared until the GSTIN and place of supply are correct.", "place_of_supply"))
        results.append(_result("R09", False, "CGST and SGST cannot be compared yet.", "cgst"))

    computed_total = taxable + cgst + sgst + igst + cess
    total_ok = abs(computed_total - total) <= TOTAL_TOLERANCE
    results.append(
        _result(
            "R10",
            total_ok,
            f"Taxable {_money(taxable)} + CGST {_money(cgst)} + SGST {_money(sgst)} + "
            f"IGST {_money(igst)} + Cess {_money(cess)} = {_money(computed_total)}, "
            f"but the document total is {_money(total)}.",
            "total",
        )
    )

    if line_items:
        line_sum = sum(float(item.get("taxable_value") or 0) for item in line_items)
        line_ok = abs(line_sum - taxable) <= TOTAL_TOLERANCE
        results.append(
            _result(
                "R11",
                line_ok,
                f"Line items add up to {_money(line_sum)} but the taxable value is {_money(taxable)}.",
                "taxable_value",
            )
        )
        missing_hsn = [item for item in line_items if not str(item.get("hsn_sac") or "").strip()]
        results.append(
            _result(
                "R16",
                not missing_hsn,
                f"{len(missing_hsn)} of {len(line_items)} line items have no HSN or SAC code.",
                "line_items",
            )
        )

    rate_problems: list[str] = []
    for index, item in enumerate(line_items, start=1):
        cgst_rate = float(item.get("cgst_rate") or 0)
        sgst_rate = float(item.get("sgst_rate") or 0)
        igst_rate = float(item.get("igst_rate") or 0)
        if cgst_rate and cgst_rate not in CGST_SGST_RATES:
            rate_problems.append(f"line {index} CGST rate {cgst_rate:g}% is not a standard rate")
        if igst_rate and igst_rate not in IGST_RATES:
            rate_problems.append(f"line {index} IGST rate {igst_rate:g}% is not a standard rate")
        if abs(cgst_rate - sgst_rate) > 0.01:
            rate_problems.append(f"line {index} CGST {cgst_rate:g}% does not match SGST {sgst_rate:g}%")
    results.append(_result("R12", not rate_problems, "; ".join(rate_problems) + ".", "line_items"))

    rounded_ok = abs(total - round(total)) < 0.005
    results.append(
        _result("R13", rounded_ok, f"The total is {_money(total)}.", "total")
    )

    if duplicate is not None:
        results.append(
            _result(
                "R14",
                False,
                f"Invoice {number} from this supplier is already recorded as invoice #{duplicate.get('id')} "
                f"({duplicate.get('invoice_date')}). Reject this copy unless it is a revised invoice.",
                "invoice_number",
            )
        )
    else:
        results.append(_result("R14", True))

    positives = [taxable, cgst, sgst, igst, cess, total]
    negative_issues = [name for name, value in zip(("taxable_value", "cgst", "sgst", "igst", "cess", "total"), positives) if value < 0]
    results.append(
        _result("R15", not negative_issues, f"Negative values found in: {', '.join(negative_issues)}.", ",".join(negative_issues))
    )
    return results


def summarize(results: Sequence[RuleResult]) -> tuple[int, int]:
    errors = sum(1 for r in results if r.failed and r.severity == "error")
    warnings = sum(1 for r in results if r.failed and r.severity == "warning")
    return errors, warnings
