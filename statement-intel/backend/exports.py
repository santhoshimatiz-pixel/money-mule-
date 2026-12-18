"""Excel workbook and self-contained HTML report for one analysed statement."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pandas as pd

FRONT = Path(__file__).resolve().parent.parent / "frontend"


def _df(rows, cols=None):
    d = pd.DataFrame(rows or [])
    if cols and len(d):
        d = d[[c for c in cols if c in d.columns]]
    return d


def to_excel(rep: dict, df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    m, k = rep["meta"], rep["kpis"]
    summary = [("Account holder", m.get("account_holder")), ("Account number", m.get("account_number")),
               ("Bank", m.get("bank")), ("IFSC", m.get("ifsc")), ("Branch", m.get("branch")),
               ("Account type", m.get("account_type")), ("Account status", m.get("account_status")),
               ("Customer ID", m.get("customer_id")), ("Period (statement)", f"{m.get('period_from')} to {m.get('period_to')}"),
               ("Period (data)", f"{k['first_date']} to {k['last_date']}"),
               ("Risk score", f"{rep['risk']['score']} ({rep['risk']['level']})"), ("", "")]
    summary += [(key.replace("_", " ").capitalize(), v) for key, v in k.items()]
    sheets = {
        "Summary": pd.DataFrame(summary, columns=["Item", "Value"]),
        "Red flags": _df(rep["flags"], ["severity", "title", "detail", "module"]),
        "Header fields": pd.DataFrame(list(rep["header_fields"].items()), columns=["Field", "Value"]),
        "Channels": _df(rep["channels"]),
        "Monthly": _df(rep["monthly"]),
        "Daily": _df(rep["daily"]),
        "Benford": _df(rep["benford"]["rows"]),
        "Holding time": _df(rep["pass_through"]["buckets"]),
        "Rapid in-out": _df(rep["pass_through"]["rapid_events"]),
        "Business keywords": _df(rep["business"]["keywords"]),
        "Risk keywords": _df(rep["risk_keywords"]["keywords"]),
        "UPI apps": _df(rep["narration"]["apps"]),
        "UPI remarks CR": _df(rep["narration"]["remarks_cr"]),
        "UPI remarks DR": _df(rep["narration"]["remarks_dr"]),
        "Counterparties": _df(rep["counterparties"]["table"]),
        "Accounts in narration": _df([{**a, "narrations": " | ".join(a["narrations"])} for a in rep["relationships"]["accounts_in_narration"]]),
        "Repeated amounts DR": _df(rep["structuring"]["repeated_dr"]),
        "Repeated amounts CR": _df(rep["structuring"]["repeated_cr"]),
        "Threshold bands": _df(rep["structuring"]["bands"]),
        "Cash by month": _df(rep["structuring"]["cash_by_month"]),
        "Recurring debits": _df(rep["financial"]["recurring_debits"]),
        "Recurring credits": _df(rep["financial"]["recurring_credits"]),
        "Balance breaks": _df(rep["integrity"].get("break_rows")),
    }
    mtx = rep["pass_through"]["matrix"]
    sheets["Inflow-outflow matrix"] = pd.DataFrame(mtx["values"], index=mtx["from"], columns=mtx["to"]).reset_index() \
        .rename(columns={"index": "Money in via \\ out via"}) if mtx["from"] else pd.DataFrame()
    tx = df.copy()
    tx["date"] = tx["date"].dt.strftime("%d-%m-%Y")
    keep = ["date", "narration", "ref", "channel", "direction", "debit", "credit", "balance", "cp_name", "vpa", "upi_app",
            "upi_remark", "cp_ifsc", "cp_bank", "accounts_in_narration", "is_reversal", "is_bounce", "is_self",
            "is_merchant", "remark_machine", "risk_kw", "rapid_in_out", "near_threshold"]
    sheets["Transactions"] = tx[[c for c in keep if c in tx.columns]]
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, d in sheets.items():
            if d is None or not len(d):
                d = pd.DataFrame({"(none)": []})
            d.to_excel(xw, sheet_name=name[:31], index=False)
            ws = xw.sheets[name[:31]]
            from openpyxl.styles import Font, PatternFill
            for c in ws[1]:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="1F2A3C")
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in list(col)[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 70)
                for c in list(col)[1:]:
                    if isinstance(c.value, float):
                        c.number_format = "#,##0.00"
            ws.freeze_panes = "A2"
    return buf.getvalue()


def to_html(rep: dict) -> str:
    html = (FRONT / "index.html").read_text(encoding="utf-8")
    css = (FRONT / "style.css").read_text(encoding="utf-8")
    js = (FRONT / "app.js").read_text(encoding="utf-8")
    chart = (FRONT / "vendor" / "chart.umd.js").read_text(encoding="utf-8")
    data = json.dumps(rep, ensure_ascii=False).replace("</", "<\\/")
    html = html.replace('<link rel="stylesheet" href="style.css">', f"<style>{css}</style>")
    html = html.replace('<script src="vendor/chart.umd.js"></script>', f"<script>{chart}</script>")
    html = html.replace('<script src="app.js"></script>',
                        f"<script>window.__REPORT__ = {data};</script>\n<script>{js}</script>")
    return html
