"""
Make synthetic Indian bank statements (all names, accounts and UPI IDs are invented).

python sample_statements.py OUT_FOLDER

Writes four layouts of statements so the reader can be tested:
  sample_A_sbi_style.xlsx      header block + Txn Date / Value Date / Description / Ref / Debit / Credit / Balance
  sample_B_hdfc_style.csv      Date / Narration / Chq./Ref.No. / Value Dt / Withdrawal Amt. / Deposit Amt. /
                               Closing Balance, newest first, dd/mm/yy, one edited balance (tamper test)
  sample_C_icici_style.pdf     PDF table with wrapped remarks, password "TEST1234"
  sample_D_amount_drcr.xlsx    single Amount + Dr/Cr column, date with time (night activity)

Planted in sample A (a trading account that turns into a collection / mule account):
  * Oct-Nov 2025: normal feed / poultry trade via NEFT / RTGS, salary-like and EMI (NACH) entries
  * 68 quiet days, then Feb-Mar 2026: ~400 small UPI credits from ~300 payers with code-like
    remarks and gaming words, paid out the same day by IMPS / RTGS to 3 accounts
  * cash deposits of ₹49,000-49,900, split cash days, repeated amounts (499.49, 999.99)
  * self transfers to own account XXXXXXX0011, a cheque bounce with charges
"""
from __future__ import annotations

import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

R = random.Random(42)
FIRST = ["RAVI", "SURESH", "PRIYA", "ANIL", "KAVYA", "RAHUL", "DEEPA", "MANOJ", "SNEHA", "VIJAY", "ARJUN", "LAKSHMI",
         "KIRAN", "POOJA", "SANTOSH", "MEENA", "NAVEEN", "DIVYA", "RAJESH", "SWATHI", "GANESH", "ANJALI", "MAHESH",
         "REKHA", "SRINIVAS", "BHAVANA", "PRAKASH", "HARITHA", "VENKAT", "USHA"]
LAST = ["KUMAR", "REDDY", "RAO", "SHARMA", "NAIDU", "PATEL", "SINGH", "VARMA", "GUPTA", "NAIR", "IYER", "YADAV"]
HANDLES = ["ybl", "ybl", "ibl", "okaxis", "okhdfcbank", "oksbi", "okicici", "paytm", "ptyes", "axl", "apl", "upi",
           "naviaxis", "superyes"]
BANKS = [("SBIN0004321", "STATE BANK OF INDIA"), ("HDFC0001234", "HDFC BANK"), ("ICIC0000104", "ICICI BANK"),
         ("UTIB0000567", "AXIS BANK"), ("CNRB0002345", "CANARA BANK"), ("UBIN0812345", "UNION BANK OF INDIA"),
         ("KKBK0007461", "KOTAK MAHINDRA BANK"), ("APGB0001234", "ANDHRA PRAGATHI GRAMEENA BANK")]
SUPPLIERS = ["SRI VENKATESWARA FEEDS PVT LTD", "LAKSHMI POULTRY FARMS", "KANAKA DURGA TRADERS",
             "ANNAPURNA RICE MILLS", "SAI KRISHNA STEEL AND IRON", "GODAVARI AGRO TRADERS"]
BUYERS = ["SURYA HATCHERIES", "BALAJI CHICKEN CENTRE", "NANDI FEED AGENCIES", "SRI RAMA TRADING CO"]
MULE_PAYEES = [("PRADEEP ENTERPRISES", "UTIB0000567", "917020045566781"), ("MK GLOBAL SOLUTIONS", "KKBK0007461", "4512776601"),
               ("SHIV SHAKTI TRADERS", "APGB0001234", "62145578213")]
REMARK_WORDS = ["payment", "rummy add cash", "aviator", "game recharge", "colour prediction", "deposit", "NA",
                "why not adding recharge in my game", "Sent using Paytm UPI", "Paid via Navi UPI", "Payment from PhonePe"]


def code(n=7):
    s = "zZk3" if R.random() < 0.5 else "zZ7v"
    return s + "".join(R.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(n - 4))


def person():
    f, l = R.choice(FIRST), R.choice(LAST)
    h = R.choice(HANDLES)
    vpa = f"{f.lower()}{R.randint(1, 9999)}@{h}" if R.random() < .7 else f"{R.randint(6000000000, 9999999999)}@{h}"
    return f"{f} {l}", vpa


def utr():
    return str(R.randint(500000000000, 599999999999))


class Book:
    def __init__(self, opening):
        self.bal = opening
        self.opening = opening
        self.rows = []

    def add(self, dt, narr, dr=0.0, cr=0.0, ref="", kind=None):
        dr, cr = round(dr, 2), round(cr, 2)
        self.bal = round(self.bal + cr - dr, 2)
        self.rows.append({"dt": dt, "narr": narr, "dr": dr, "cr": cr, "bal": self.bal, "ref": ref, "kind": kind})


def upi_cr(b, dt, amt, name, vpa, remark, style):
    if style == "sbi":
        b.add(dt, f"BY TRANSFER-UPI/CR/{utr()}/{name}/{R.choice(BANKS)[0][:4]}/{vpa}/{remark}--", cr=amt)
    elif style == "hdfc":
        b.add(dt, f"UPI-{name}-{vpa}-{R.choice(BANKS)[0]}-{utr()}-{remark.upper()}", cr=amt, ref=utr())
    else:
        b.add(dt, f"UPI/{utr()}/{remark}/{vpa}/{R.choice(BANKS)[1].title()}/ICI{R.randint(10**9, 10**10)}", cr=amt)


def upi_dr(b, dt, amt, name, vpa, remark, style):
    if style == "sbi":
        b.add(dt, f"TO TRANSFER-UPI/DR/{utr()}/{name}/{R.choice(BANKS)[0][:4]}/{vpa}/{remark}--", dr=amt)
    elif style == "hdfc":
        b.add(dt, f"UPI-{name}-{vpa}-{R.choice(BANKS)[0]}-{utr()}-{remark.upper()}", dr=amt, ref=utr())
    else:
        b.add(dt, f"UPI/{utr()}/{remark}/{vpa}/{R.choice(BANKS)[1].title()}/ICI{R.randint(10**9, 10**10)}", dr=amt)


def neft(b, dt, amt, party, side, style, rail="NEFT"):
    ifsc = R.choice(BANKS)[0]
    ref = ("N" if rail == "NEFT" else "R") + str(R.randint(10**12, 10**13))
    if style == "sbi":
        narr = f"{'BY' if side == 'CR' else 'TO'} TRANSFER-{rail}*{ifsc}*{ref}*{party}--"
    elif style == "hdfc":
        narr = f"{rail} {'CR' if side == 'CR' else 'DR'}-{ifsc}-{party}-{ref}"
    else:
        narr = f"{rail}-{ref}-{party}-{ifsc}"
    b.add(dt, narr, cr=amt if side == "CR" else 0, dr=amt if side == "DR" else 0, ref=ref)


def build_trader(style="sbi", start=datetime(2025, 10, 1), seed=42):
    R.seed(seed)
    b = Book(184_532.40)
    day = start
    payers = [person() for _ in range(320)]
    # ---- phase 1: normal trade, Oct-Nov 2025
    end1 = start + timedelta(days=60)
    while day < end1:
        n = R.choice([0, 1, 2, 2, 3, 4])
        for _ in range(n):
            t = day + timedelta(hours=R.randint(9, 19), minutes=R.randint(0, 59))
            r = R.random()
            if r < .28:
                neft(b, t, R.choice([125000, 248600, 312450, 98000, 185300]) + R.randint(0, 999), R.choice(BUYERS), "CR", style,
                     rail="RTGS" if R.random() < .3 else "NEFT")
            elif r < .5:
                neft(b, t, R.choice([110000, 220000, 95400, 140000]) + R.randint(0, 500), R.choice(SUPPLIERS), "DR", style,
                     rail="RTGS" if R.random() < .3 else "NEFT")
            elif r < .7:
                nm, v = person()
                upi_dr(b, t, R.choice([250, 480, 1200, 2300, 640, 99, 1500]), nm, v, R.choice(["tea", "diesel", "labour", "NA"]), style)
            elif r < .8:
                b.add(t, "ATM WDL ATM CASH 4521 HYDERABAD" if style != "icici" else "ATM/CASH WDL/S1AW4521/HYDERABAD", dr=R.choice([5000, 10000, 20000]))
            else:
                nm, v = person()
                upi_cr(b, t, R.choice([1500, 3200, 8000, 650]), nm, v, "feed bag", style)
        if day.day == 1:
            b.add(day + timedelta(hours=10), "BY TRANSFER-SALARY OCT GODAVARI AGRO TRADERS" if style == "sbi" else
                  "NEFT CR-SALARY-GODAVARI AGRO TRADERS", cr=45000)
        if day.day == 5:
            b.add(day + timedelta(hours=6), "ACH DR NACH-BAJAJ FINANCE LTD-EMI 4471", dr=12850)
            b.add(day + timedelta(hours=7), "NACH-SIP-ICICI PRU MUTUAL FUND", dr=5000)
        if day.day == 20:
            b.add(day + timedelta(hours=11), "MB-OWN TRANSFER TO A/C XXXXXXX0011 SELF", dr=50000)
        if day.day == 28:
            b.add(day + timedelta(hours=12), "SMS ALERT CHARGES QTR", dr=17.70)
        day += timedelta(days=1)
    # cheque bounce
    t = start + timedelta(days=33, hours=11)
    b.add(t, "TO CLG CHQ NO 004512 KANAKA DURGA TRADERS", dr=150000)
    b.add(t + timedelta(minutes=5), "CHQ RETURN 004512 FUNDS INSUFFICIENT", cr=150000)
    b.add(t + timedelta(minutes=6), "CHQ RTN CHG INSUFF FUNDS", dr=590)
    # ---- dormant 68 days
    day = end1 + timedelta(days=68)
    # ---- phase 2: collection / mule, ~45 days
    end2 = day + timedelta(days=45)
    while day < end2:
        incoming = 0.0
        for _ in range(R.randint(5, 14)):
            t = day + timedelta(hours=R.choice([0, 1, 2, 10, 13, 15, 19, 21, 22, 23]), minutes=R.randint(0, 59))
            nm, v = R.choice(payers)
            amt = R.choice([499.49, 499.99, 999.99, 999.49, 1999.49, 500, 1000, 2000, 3000.03, 4999, 2500, 1499.49])
            rem = code() if R.random() < .55 else R.choice(REMARK_WORDS)
            upi_cr(b, t, amt, nm, v, rem, style)
            incoming += amt
        if R.random() < .35:
            dep = R.choice([49000, 49500, 49900, 48500])
            b.add(day + timedelta(hours=11), "CASH DEPOSIT SELF BRANCH 21345" if style != "icici" else "BY CASH DEPOSIT-CDM 1123", cr=dep)
            incoming += dep
            if R.random() < .4:
                dep2 = R.choice([45000, 47500, 49000])
                b.add(day + timedelta(hours=15), "CASH DEPOSIT SELF BRANCH 21345" if style != "icici" else "BY CASH DEPOSIT-CDM 1123", cr=dep2)
                incoming += dep2
        if R.random() < .25:
            big = R.choice([300000, 450000, 520000, 375000])
            neft(b, day + timedelta(hours=10), big, R.choice(["ESHA PAYMENT SOLUTIONS", "RAZORPAY PAYOUT NODAL"]), "CR", style, rail="IMPS" if big < 500000 else "RTGS")
            incoming += big
        # pay out nearly everything the same day
        out = incoming * R.uniform(.9, .99)
        while out > 1000:
            nm, ifsc, acct = R.choice(MULE_PAYEES)
            amt = min(out, R.choice([200000, 100000, 49000, 150000, out]))
            amt = round(amt, 0)
            t = day + timedelta(hours=23, minutes=R.randint(0, 50))
            rail = "IMPS" if amt <= 200000 else "RTGS"
            if style == "sbi":
                b.add(t, f"TO TRANSFER-{rail}/P2A/{utr()}/{nm}/{ifsc[:4]}/A/C {acct}--", dr=amt)
            elif style == "hdfc":
                b.add(t, f"{rail}-{utr()}-{nm}-{ifsc}-{acct}-PAYMENT", dr=amt, ref=utr())
            else:
                b.add(t, f"MMT/{rail}/{utr()}/{nm}/{ifsc}", dr=amt)
            out -= amt
        if R.random() < .3:
            b.add(day + timedelta(hours=20), "IMPS CHG INCL GST", dr=5.90)
        day += timedelta(days=1)
    # a few gaming / crypto debits
    for i, n in enumerate(["DREAM11", "WAZIRX USDT P2P", "RUMMYCIRCLE ADD CASH"]):
        nm, v = person()
        upi_dr(b, end2 - timedelta(days=5 - i, hours=-2), [1500, 25000, 5000][i], n, f"{n.split()[0].lower()}@ybl", n.lower(), style)
    b.rows.sort(key=lambda r: r["dt"])
    # rebuild balances after the sort
    bal = b.opening
    for r in b.rows:
        bal = round(bal + r["cr"] - r["dr"], 2)
        r["bal"] = bal
    return b


HOLDER = {"name": "MR. KRISHNA MOHAN GUDIVADA", "acct": "XXXXXXXX0420", "cif": "XXXXX8812",
          "addr": "H NO 4-12, MAIN ROAD, ELURU, WEST GODAVARI, ANDHRA PRADESH 534001"}


def write_A(out: Path):
    b = build_trader("sbi")
    rows = [["STATE BANK OF INDIA"], [],
            ["Account Name", ":", HOLDER["name"]], ["Address", ":", HOLDER["addr"]], ["Date", ":", "09 Dec 2026"],
            ["Account Number", ":", "'" + HOLDER["acct"]], ["Account Description", ":", "CURRENT ACCOUNT-BUSINESS"],
            ["Branch", ":", "ELURU MAIN BRANCH"], ["Drawing Power", ":", "0.00"], ["Interest Rate(% p.a.)", ":", "0"],
            ["MOD Balance", ":", "0.00"], ["CIF No.", ":", HOLDER["cif"]], ["IFS Code", ":", "SBIN0004321"],
            ["MICR Code", ":", "534002001"], ["Nomination Registered", ":", "YES"],
            ["A/C Status", ":", "ACCOUNT OPEN REGULAR"],
            ["Balance as on 1 Oct 2025", ":", f"{b.opening:,.2f}"], [],
            [f"Account Statement from 1 Oct 2025 to 31 Mar 2026"], [],
            ["Txn Date", "Value Date", "Description", "Ref No./Cheque No.", "Debit", "Credit", "Balance"]]
    for r in b.rows:
        rows.append([r["dt"].strftime("%d %b %Y"), r["dt"].strftime("%d %b %Y"), r["narr"], r["ref"],
                     f"{r['dr']:,.2f}" if r["dr"] else "", f"{r['cr']:,.2f}" if r["cr"] else "", f"{r['bal']:,.2f}"])
    rows += [[], ["**This is a computer generated statement and does not require a signature."]]
    pd.DataFrame(rows).to_excel(out / "sample_A_sbi_style.xlsx", header=False, index=False)
    return b


def write_B(out: Path):
    b = build_trader("hdfc", seed=7)
    lines = ["HDFC BANK Ltd.", "", f"{HOLDER['name']}", HOLDER["addr"], "",
             "Account Branch : ELURU", "Account No : 50100XXXX1187   OTHER", "Cust ID : 88XXXX21",
             "A/C Open Date : 12/06/2019", "Account Status : Regular", "RTGS/NEFT IFSC : HDFC0001234   MICR : 534240002",
             "Product Code : 101 - SAVINGS REGULAR", "Currency : INR", "Email : k***@gmail.com",
             "Statement From : 01/10/2025  To : 31/03/2026", ""]
    hdr = ["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]
    recs = []
    for i, r in enumerate(b.rows):
        bal = r["bal"]
        if i == 150:
            bal += 25000  # edited balance (tamper test)
        recs.append([r["dt"].strftime("%d/%m/%y"), r["narr"], r["ref"] or "0000000000000000", r["dt"].strftime("%d/%m/%y"),
                     f"{r['dr']:.2f}" if r["dr"] else "", f"{r['cr']:.2f}" if r["cr"] else "", f"{bal:.2f}"])
    recs.reverse()  # newest first
    import csv, io
    s = io.StringIO()
    w = csv.writer(s)
    for l in lines:
        w.writerow([l])
    w.writerow(hdr)
    w.writerows(recs)
    w.writerow([])
    w.writerow(["STATEMENT SUMMARY :-"])
    (out / "sample_B_hdfc_style.csv").write_text(s.getvalue(), encoding="utf-8")
    return b


def write_C(out: Path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.lib.pdfencrypt import StandardEncryption
    b = build_trader("icici", start=datetime(2025, 10, 1), seed=11)
    rows = b.rows[:420]
    st = getSampleStyleSheet()
    small = st["BodyText"].clone("s", fontSize=7, leading=8)
    story = [Paragraph("ICICI Bank Limited - Detailed Statement", st["Heading2"]),
             Paragraph(f"Name: {HOLDER['name']}", small),
             Paragraph("A/C No: XXXXXXXX3391    Customer ID: XXXX5521", small),
             Paragraph("IFSC Code: ICIC0000104    Branch: Vijayawada", small),
             Paragraph("Account Type: Savings Account", small),
             Paragraph("Transaction Period: From 01/10/2025 To 31/03/2026", small), Spacer(1, 8)]
    data = [[Paragraph(h, small) for h in ["S No.", "Value Date", "Transaction Date", "Cheque Number", "Transaction Remarks",
             "Withdrawal Amount (INR )", "Deposit Amount (INR )", "Balance (INR )"]]]
    for i, r in enumerate(rows, 1):
        d = r["dt"].strftime("%d/%m/%Y")
        data.append([str(i), d, d, r["ref"][:12] if r["ref"] else "", Paragraph(r["narr"], small),
                     f"{r['dr']:,.2f}" if r["dr"] else "0.00", f"{r['cr']:,.2f}" if r["cr"] else "0.00", f"{r['bal']:,.2f}"])
    t = Table(data, colWidths=[30, 55, 60, 60, 300, 75, 75, 80], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 7),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(t)
    doc = SimpleDocTemplate(str(out / "sample_C_icici_style.pdf"), pagesize=landscape(A4),
                            encrypt=StandardEncryption("TEST1234", canPrint=1), leftMargin=20, rightMargin=20)
    doc.build(story)
    return rows


def write_D(out: Path):
    R.seed(99)
    b = Book(2_350.00)
    day = datetime(2026, 5, 13)
    payers = [person() for _ in range(80)]
    for k in range(70):
        for _ in range(R.randint(0, 18) if k > 30 else R.randint(0, 2)):
            t = day + timedelta(hours=R.choice([0, 1, 2, 3, 22, 23, 14, 18]), minutes=R.randint(0, 59))
            nm, v = R.choice(payers)
            upi_cr(b, t, R.choice([499.49, 499.98, 999.49, 999.99, 1999.49, 599.99]), nm, v, code(), "kotak")
            if R.random() < .5:
                upi_dr(b, t + timedelta(minutes=R.randint(2, 40)), R.choice([1000, 500, 3000.03, 3000.07, 4000.06]),
                       "AJAY TRADERS", "ajaytraders77@ybl", code(), "kotak")
        day += timedelta(days=1)
    rows = [["Kotak Mahindra Bank"], ["Account Statement"], ["Account No.", "XXXXXX7764"],
            ["Customer Name", "MS. SWAPNA DEVI"], ["Period", "13-05-2026 to 21-07-2026"], ["IFSC", "KKBK0007461"], [],
            ["Sl. No.", "Date", "Description", "Chq / Ref number", "Amount", "Dr / Cr", "Balance", "Dr / Cr"]]
    for i, r in enumerate(b.rows, 1):
        amt, side = (r["dr"], "DR") if r["dr"] else (r["cr"], "CR")
        rows.append([i, r["dt"].strftime("%d-%m-%Y %H:%M"), r["narr"], utr(), f"{amt:,.2f}", side, f"{r['bal']:,.2f}", "CR"])
    pd.DataFrame(rows).to_excel(out / "sample_D_amount_drcr.xlsx", header=False, index=False)
    return b


def write_E(out: Path):
    """A normal salaried account (control sample: should score LOW)."""
    R.seed(5)
    b = Book(38_420.15)
    day = datetime(2026, 1, 1)
    shops = [("DMART AVENUE", "dmart.avenue@hdfcbank"), ("ZOMATO", "zomato.payu@axisbank"), ("RELIANCE FRESH", "paytmqr281005@paytm"),
             ("APOLLO PHARMACY", "apollo.pharmacy@icici"), ("UBER INDIA", "uber.payu@hdfcbank"), ("SWIGGY", "swiggy.rzp@icici")]
    while day < datetime(2026, 7, 1):
        if day.day == 1:
            b.add(day + timedelta(hours=9), "NEFT CR-CITI0100000-INFOSYS LIMITED-SALARY JAN-CITIN26001", cr=R.choice([86500, 86500, 86500]) + (0 if day.month < 4 else 4200))
        if day.day == 3:
            b.add(day + timedelta(hours=8), "ACH D- HDFC BANK LTD-HOME LOAN EMI 88213", dr=31250)
            b.add(day + timedelta(hours=9), "UPI-RAMESH OWNER-ramesh.rent@oksbi-SBIN0001111-512233445566-RENT", dr=18000)
        if day.day == 7:
            b.add(day + timedelta(hours=7), "ACH D- ICICI PRU MF-SIP 4471", dr=10000)
            b.add(day + timedelta(hours=11), "BBPS/TSSPDCL ELECTRICITY BILL/2231", dr=R.randint(1400, 2600))
        if day.day == 15:
            b.add(day + timedelta(hours=10), "LIC PREMIUM ACH D-LIFE INSURANCE CORP", dr=4300) if day.month in (1, 4) else None
        for _ in range(R.choice([0, 1, 1, 2])):
            nm, v = R.choice(shops)
            b.add(day + timedelta(hours=R.randint(9, 21)), f"UPI-{nm}-{v}-HDFC0000001-{utr()}-UPI", dr=round(R.uniform(80, 1400), 2))
        if day.day in (10, 24):
            b.add(day + timedelta(hours=18), "ATM WDL-NWD-S1CN2231-HYDERABAD", dr=R.choice([2000, 3000, 5000]))
        if day.day == 28 and day.month % 2 == 0:
            nm, v = person()
            b.add(day + timedelta(hours=20), f"UPI-{nm}-{v}-SBIN0001234-{utr()}-DINNER SPLIT", cr=round(R.uniform(300, 1200), 0))
        if day.day == 30 and day.month in (3, 6):
            b.add(day + timedelta(hours=23), "CREDIT INTEREST CAPITALISED", cr=round(max(b.bal, 0) * 0.0075 + 1, 2))
        day += timedelta(days=1)
    rows = [["HDFC BANK Ltd."], ["MR. ARUN PRASAD VEMULA"], ["Account No : 50100XXXX6612"], ["Cust ID : 77XXXX09"],
            ["RTGS/NEFT IFSC : HDFC0000001"], ["Account Type : SAVINGS - SALARY"], ["Statement From : 01/01/2026 To : 30/06/2026"], [],
            ["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]]
    for r in b.rows:
        rows.append([r["dt"].strftime("%d/%m/%y"), r["narr"], "0000" + utr(), r["dt"].strftime("%d/%m/%y"),
                     r["dr"] or "", r["cr"] or "", r["bal"]])
    pd.DataFrame(rows).to_excel(out / "sample_E_normal_salaried.xlsx", header=False, index=False)
    return b


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "sample-data")
    out.mkdir(parents=True, exist_ok=True)
    a = write_A(out); print("A", len(a.rows))
    bb = write_B(out); print("B", len(bb.rows))
    c = write_C(out); print("C", len(c))
    d = write_D(out); print("D", len(d.rows))
    e = write_E(out); print("E", len(e.rows))
