"""
services/workbook_service.py
Fills the valuation template with one stock's financials and returns the .xlsx bytes.
"""

from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import PatternFill

from core.row_map import COLUMNS, HEADER_ROWS, ROW_MAP
from db.financials_models import Financials

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "simple_valuation.xlsx"
INPUT = PatternFill("solid", fgColor="FFFF99")
LAST_FY = {s.key: f"'{s.sheet}'!{COLUMNS[-1]}{s.row}" for s in ROW_MAP}
MULTIPLES = (("EV/EBITDA", "=B7", "ev_ebitda"), ("EV/Sales", "=B6", "ev_sales"),
             ("P/E", "=B8", "pe"))


def build_workbook(fin: Financials, targets: dict[str, float] | None = None) -> bytes:
    targets = targets or {}
    c = fin.company
    stmt, px = c.reporting_currency, c.price_currency
    wb = load_workbook(TEMPLATE)

    cols = COLUMNS[-len(fin.years):]
    for spec in ROW_MAP:
        ws = wb[spec.sheet]
        if (ws.cell(spec.row, 1).value or "").strip() != spec.capiq_label:
            raise ValueError(f"Template changed: {spec.sheet}!A{spec.row} is not "
                             f"{spec.capiq_label!r}")
        ws["A10"] = f"Currency: {stmt}"
        for col, year, value in zip(cols, fin.years, fin.rows[spec.key]):
            ws[f"{col}{HEADER_ROWS[0]}"] = year.label
            ws[f"{col}{HEADER_ROWS[2]}"] = year.period_end
            ws[f"{col}{spec.row}"] = value

    dcf = wb["DCF"]
    dcf["B3"] = f"({stmt} in Millions Except Per Share Amounts)"
    dcf["E9"], dcf["F10"] = c.name, c.ticker
    # DCF works in the statement currency; Multiples!B5 holds the FX rate
    dcf["F11"] = c.price if stmt == px or c.price is None else (
        f'=IF(Multiples!B5="",NA(),{c.price}/Multiples!B5)')
    dcf["F12"] = c.shares_outstanding / 1e6 if c.shares_outstanding else None
    dcf["F18"] = fin.years[-1].period_end
    r = LAST_FY
    dcf["F23"] = f"=-{r['cash']}/1000"
    dcf["F25"] = f"={r['total_debt']}/1000"
    # Ratios over a missing year or a zero show NA instead of #DIV/0!
    for block in ("G38:I80", "H86:J114", "H124:J125"):
        for row in dcf[block]:
            for cell in row:
                f = cell.value
                if isinstance(f, str) and f.startswith("=") and "/" in f and f[1] != "'":
                    cell.value = f'=IFERROR({f[1:]},"NA")'

    m = wb.create_sheet("Multiples", wb.sheetnames.index("DCF") + 1)
    for row in [
        [f"{stmt} millions, last fiscal year {fin.years[-1].label}"],
        [],
        [f"Share price ({px})", c.price],
        ["Shares (m)", "=Shares"],
        [f"FX ({px} per 1 {stmt})", 1 if stmt == px else None],
        ["Revenue", f"={r['revenue']}/1000"],
        # D&A cell follows row_map, so moving it to CF row 24 needs no change here
        ["EBITDA", f"=({r['revenue']}-{r['cost_of_revenue']}-{r['sga']}-{r['rd']}"
                   f"+{r['depreciation_amortization']})/1000"],
        [f"Diluted EPS ({stmt})", f"={r['diluted_eps']}"],
        ["Net debt", f"=({r['total_debt']}-{r['cash']})/1000"],
        [],
        ["Method", "Last FY", "Target multiple", f"Implied EV ({stmt}m)",
         f"Implied equity ({stmt}m)", f"Implied price ({px})", "Upside"],
    ]:
        m.append(row)

    for i, (name, metric, key) in enumerate(MULTIPLES, start=12):
        ev = f'=IF(N(B{i})*N(C{i})<=0,"NA",B{i}*C{i})'
        equity = f'=IFERROR(IF(D{i}-B$9>0,D{i}-B$9,"NA"),"NA")'
        if key == "pe":
            ev, equity = f'=IFERROR(E{i}+B$9,"NA")', f'=IF(N(B{i})*N(C{i})<=0,"NA",B{i}*C{i}*B$4)'
        price = f'=IF(B$5="","NA",IFERROR(E{i}/B$4*B$5,"NA"))'
        m.append([name, metric, targets.get(key), ev, equity, price, f'=IFERROR(F{i}/B$3-1,"NA")'])
        m[f"C{i}"].fill = INPUT
    m["B5"].fill = INPUT

    notes = wb.create_sheet("Data notes")
    notes.append(["Field", "Year", "Issue", "Detail"])
    if fin.model_fit:
        notes.append(["model", None, fin.model_fit, "a free-cash-flow DCF does not suit it"])
    for n in fin.notes:
        notes.append([n.field, n.period, n.kind, n.detail])

    wb.calculation.fullCalcOnLoad = True
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
