from __future__ import annotations

import re

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

STATE_NAMES = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
}


def normalize(gstin: str | None) -> str:
    return re.sub(r"\s+", "", (gstin or "")).upper()


def checksum_char(first14: str) -> str:
    if len(first14) != 14:
        raise ValueError("checksum needs exactly 14 characters")
    total = 0
    for position, char in enumerate(first14):
        value = ALPHABET.index(char)
        factor = 2 if position % 2 else 1
        product = value * factor
        total += product // 36 + product % 36
    return ALPHABET[(36 - total % 36) % 36]


def make_gstin(first14: str) -> str:
    first14 = normalize(first14)
    return first14 + checksum_char(first14)


def has_valid_format(gstin: str | None) -> bool:
    return bool(GSTIN_RE.match(normalize(gstin)))


def checksum_ok(gstin: str | None) -> bool:
    value = normalize(gstin)
    if not has_valid_format(value):
        return False
    return checksum_char(value[:14]) == value[14]


def state_code(gstin: str | None) -> str | None:
    value = normalize(gstin)
    if len(value) < 2 or not value[:2].isdigit():
        return None
    code = value[:2]
    return code if code in STATE_NAMES else None


def state_label(code: str | None) -> str:
    if not code:
        return ""
    return f"{code}-{STATE_NAMES.get(code, 'Unknown')}"


def parse_state(text: str | None) -> str | None:
    value = (text or "").strip()
    match = re.match(r"^(\d{2})\b", value)
    if match and match.group(1) in STATE_NAMES:
        return match.group(1)
    lowered = value.lower()
    if not lowered:
        return None
    for code, name in STATE_NAMES.items():
        if name.lower() == lowered:
            return code
    return None
