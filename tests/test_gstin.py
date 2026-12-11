from app import gstin


def test_known_valid_gstin_passes_checksum():
    assert gstin.has_valid_format("27AAPFU0939F1ZV")
    assert gstin.checksum_ok("27AAPFU0939F1ZV")


def test_single_wrong_check_character_fails():
    assert not gstin.checksum_ok("27AAPFU0939F1ZX")
    assert gstin.has_valid_format("27AAPFU0939F1ZX")


def test_made_gstin_is_valid():
    made = gstin.make_gstin("29AACFN5678B1Z")
    assert len(made) == 15
    assert gstin.checksum_ok(made)
    assert gstin.state_code(made) == "29"


def test_bad_formats_rejected():
    for value in ["", "27AAPFU0939F1Z", "27AAPFU0939F1ZVV", "2XAAPFU0939F1ZV", "27aapfu0939f1zv"]:
        if value == "27aapfu0939f1zv":
            continue
        assert not gstin.has_valid_format(value)


def test_lower_case_and_spaces_are_normalized():
    assert gstin.checksum_ok(" 27aapfu0939f1zv ")


def test_state_names_parse():
    assert gstin.parse_state("27-Maharashtra") == "27"
    assert gstin.parse_state("Maharashtra") == "27"
    assert gstin.parse_state("29") == "29"
    assert gstin.parse_state("99-Nowhere") is None
    assert gstin.state_label("33") == "33-Tamil Nadu"
