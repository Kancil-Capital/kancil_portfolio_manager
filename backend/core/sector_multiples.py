"""
core/sector_multiples.py
Default target multiples per Yahoo sector, prefilled in the valuation workbook.

Draft for the CIO to review: Damodaran's US industry data, January 2026 (EV/EBITDA for firms
with positive EBITDA, EV/Sales, and market cap / net income for profitable firms). Each sector
uses one representative industry, named on its line.
"""

SECTOR_MULTIPLES: dict[str, dict[str, float]] = {
    "Basic Materials": {"ev_ebitda": 13.36, "ev_sales": 2.65, "pe": 23.18},  # Chemical (Specialty)
    "Communication Services": {"ev_ebitda": 6.54, "ev_sales": 2.61, "pe": 8.02},  # Telecom
    "Consumer Cyclical": {"ev_ebitda": 17.38, "ev_sales": 2.11, "pe": 33.49},  # Retail (General)
    "Consumer Defensive": {"ev_ebitda": 10.01, "ev_sales": 1.47, "pe": 16.50},  # Food Processing
    "Energy": {"ev_ebitda": 8.16, "ev_sales": 1.75, "pe": 19.02},  # Oil/Gas (Integrated)
    "Financial Services": {"pe": 14.17},  # Bank (Money Center)
    "Healthcare": {"ev_ebitda": 15.25, "ev_sales": 6.24, "pe": 24.95},  # Drugs (Pharmaceutical)
    "Industrials": {"ev_ebitda": 16.22, "ev_sales": 3.43, "pe": 26.64},  # Machinery
    "Real Estate": {"ev_ebitda": 19.87, "ev_sales": 10.65, "pe": 28.10},  # R.E.I.T.
    "Technology": {"ev_ebitda": 24.48, "ev_sales": 11.41, "pe": 37.52},  # Software (Sys. & App.)
    "Utilities": {"ev_ebitda": 13.73, "ev_sales": 5.25, "pe": 20.48},  # Utility (General)
}
FALLBACK = {"ev_ebitda": 16.95, "ev_sales": 3.46, "pe": 28.86}  # Total market excl. financials


def default_multiples(sector: str | None, pe_only: bool) -> dict[str, float]:
    m = SECTOR_MULTIPLES.get(sector or "", FALLBACK)
    return {"pe": m["pe"]} if pe_only else m
