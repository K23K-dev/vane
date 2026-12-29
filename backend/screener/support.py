"""Reviewed guarantees and green-bond designations for individual LQD issues."""
FIELDS = {
    "B059": ("text", "Named parent guarantor in the final offering document. The guarantee may be released later.", "Parent guarantor at issue"),
    "B089": ("flag", "Positive only for an express guarantee at issuance. Unknown for other bonds.", "Guaranteed at issue"),
    "B090": ("text", "Type of guarantee at issuance, subject to the release provisions in the filing.", "Guarantee type at issue"),
    "B103": ("flag", "These notes were expressly excluded from the cited 101% change-of-control repurchase provision. See the prospectus.", "101% change-of-control put at issue"),
    "B109": ("text", "Issuer designation for this specific tranche, not a general ESG assessment.", "Green bond designation"),
    "B937": ("text", "Issuer impact report for this issue.", "Green bond report"),
}
_OCT = "https://www.sec.gov/Archives/edgar/data/2083984/000114036125037705/ny20056240x3_424b5.htm"
_JAN = "https://www.sec.gov/Archives/edgar/data/1578084/000119312526009012/d13130d424b5.htm"
_REPORT = "https://www.verizon.com/about/sites/default/files/Verizon-green-bond-impact-report-"
GUARANTEES = {
    ("T-MOBILE USA INC", "2025-10-09", 4.95, "2035-11-15"): (_OCT, "2035-08-15", 15.0),
    ("T-MOBILE USA INC", "2025-10-09", 5.7, "2056-01-15"): (_OCT, "2055-07-15", 15.0),
    ("T-MOBILE USA INC", "2026-01-12", 5.0, "2036-02-15"): (_JAN, "2035-11-15", 15.0),
    ("T-MOBILE USA INC", "2026-01-12", 5.85, "2056-02-15"): (_JAN, "2055-08-15", 20.0),
}
_GREEN = {
    ("VERIZON COMMUNICATIONS INC", "2024-02-23", 5.5, "2054-02-23"): _REPORT + "december-2025.pdf",
    ("VERIZON COMMUNICATIONS INC", "2023-05-09", 5.05, "2033-05-09"): _REPORT + "february-2024.pdf",
}


def support_terms(key: tuple) -> dict:
    """Called only for unique USD holdings matched on name, date, coupon and maturity."""
    if key in GUARANTEES:
        return {"B059": "T-Mobile US, Inc.", "B089": 1, "B090": "Parent and subsidiary guarantees",
                "B102": 0, "B103": 0, "B106": "Senior", "B108": 0}
    if key in _GREEN:
        return {"B109": "Green bond", "B937": _GREEN[key]}
    return {}
