from app import gstin
from app.validate import RuleResult, summarize, validate_invoice

CLIENT = {"id": 1, "name": "Sharma Textiles Pvt Ltd", "gstin": gstin.make_gstin("27AABCS1234A1Z"), "state_code": "27"}
FY = {"id": 1, "label": "2026-27", "start_date": "2026-04-01", "end_date": "2027-03-31"}
SUPPLIER_GSTIN = gstin.make_gstin("27AACDE1234F1Z")


def base_invoice(**overrides) -> dict:
    invoice = {
        "client_id": 1,
        "fy_id": 1,
        "supplier_name": "Deccan Fabrics Pvt Ltd",
        "supplier_gstin": SUPPLIER_GSTIN,
        "invoice_number": "DEC/2026-27/0001",
        "invoice_date": "2026-05-10",
        "place_of_supply": "27-Maharashtra",
        "taxable_value": 1000.0,
        "cgst": 90.0,
        "sgst": 90.0,
        "igst": 0.0,
        "cess": 0.0,
        "total": 1180.0,
    }
    invoice.update(overrides)
    return invoice


LINE_ITEMS = [
    {
        "description": "Cotton fabric",
        "hsn_sac": "5208",
        "quantity": 2,
        "rate": 500.0,
        "taxable_value": 1000.0,
        "gst_rate": 18,
        "cgst": 90.0,
        "sgst": 90.0,
        "igst": 0.0,
    }
]


def codes(results: list[RuleResult]) -> set[str]:
    return {result.rule_code for result in results if result.failed}


def test_clean_intra_state_invoice_passes():
    results = validate_invoice(base_invoice(), LINE_ITEMS, CLIENT, FY)
    assert codes(results) == set()
    assert summarize(results) == (0, 0)


def test_clean_inter_state_invoice_passes():
    supplier = gstin.make_gstin("29AAICP2345K1Z")
    invoice = base_invoice(
        supplier_gstin=supplier,
        place_of_supply="27-Maharashtra",
        cgst=0.0,
        sgst=0.0,
        igst=180.0,
        total=1180.0,
    )
    items = [dict(LINE_ITEMS[0], cgst=0.0, sgst=0.0, igst=180.0)]
    assert codes(validate_invoice(invoice, items, CLIENT, FY)) == set()


def test_wrong_gstin_checksum_is_an_error():
    bad = SUPPLIER_GSTIN[:14] + ("A" if SUPPLIER_GSTIN[14] != "A" else "B")
    results = validate_invoice(base_invoice(supplier_gstin=bad), LINE_ITEMS, CLIENT, FY)
    assert "R02" in codes(results)
    assert "check character should be" in next(r.message for r in results if r.rule_code == "R02")


def test_malformed_gstin_is_an_error():
    results = validate_invoice(base_invoice(supplier_gstin="27ABC"), LINE_ITEMS, CLIENT, FY)
    assert {"R01", "R02"} <= codes(results)


def test_intra_state_with_igst_is_flagged():
    invoice = base_invoice(cgst=0.0, sgst=0.0, igst=180.0, total=1180.0)
    results = validate_invoice(invoice, [dict(LINE_ITEMS[0], cgst=0.0, sgst=0.0, igst=180.0)], CLIENT, FY)
    assert "R08" in codes(results)


def test_inter_state_with_cgst_sgst_is_flagged():
    supplier = gstin.make_gstin("33AAJCC7890L1Z")
    invoice = base_invoice(supplier_gstin=supplier, place_of_supply="27-Maharashtra")
    results = validate_invoice(invoice, LINE_ITEMS, CLIENT, FY)
    assert "R08" in codes(results)


def test_unequal_cgst_sgst_is_flagged():
    invoice = base_invoice(cgst=90.0, sgst=45.0, total=1135.0)
    assert "R09" in codes(validate_invoice(invoice, [], CLIENT, FY))


def test_total_mismatch_is_flagged_with_numbers():
    invoice = base_invoice(total=1230.0)
    results = validate_invoice(invoice, LINE_ITEMS, CLIENT, FY)
    message = next(r.message for r in results if r.rule_code == "R10")
    assert "R10" in codes(results)
    assert "1,230.00" in message and "1,180.00" in message


def test_line_item_sum_mismatch_warns():
    items = [dict(LINE_ITEMS[0], taxable_value=900.0)]
    assert "R11" in codes(validate_invoice(base_invoice(), items, CLIENT, FY))


def test_invoice_date_outside_financial_year_is_an_error():
    results = validate_invoice(base_invoice(invoice_date="2025-06-01"), LINE_ITEMS, CLIENT, FY)
    assert "R06" in codes(results)


def test_missing_place_of_supply_is_an_error():
    assert "R07" in codes(validate_invoice(base_invoice(place_of_supply=""), LINE_ITEMS, CLIENT, FY))


def test_duplicate_is_an_error():
    duplicate = {"id": 7, "invoice_date": "2026-05-01"}
    results = validate_invoice(base_invoice(), LINE_ITEMS, CLIENT, FY, duplicate)
    assert "R14" in codes(results)


def test_paise_total_warns_but_does_not_block():
    invoice = base_invoice(taxable_value=1000.35, total=1180.42)
    results = validate_invoice(invoice, [], CLIENT, FY)
    errors, warnings = summarize(results)
    assert errors == 0 and warnings >= 1
    assert "R13" in codes(results)


def test_missing_hsn_warns():
    items = [dict(LINE_ITEMS[0], hsn_sac="")]
    assert "R16" in codes(validate_invoice(base_invoice(), items, CLIENT, FY))


def test_negative_amounts_are_errors():
    results = validate_invoice(base_invoice(cgst=-90.0), [], CLIENT, FY)
    assert "R15" in codes(results)
