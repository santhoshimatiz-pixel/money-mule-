"""
Narration intelligence for Indian bank statements.

For every transaction it works out:
  channel      UPI / IMPS / NEFT / RTGS / CASH / ATM / CARD-POS / CHEQUE-CLG / NACH-ECS /
               BBPS / INTERNAL / CHARGES / INTEREST / TAX / OTHER
  flags        reversal/return, bounce, self/own transfer, salary, loan/EMI
  counterparty name, UPI ID (VPA), UPI app (from the handle), P2P or merchant,
  counterparty IFSC / bank, account numbers mentioned, UPI remark
"""
from __future__ import annotations

import json
import warnings
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from parser import IFSC_BANKS

HERE = Path(__file__).resolve().parent
warnings.filterwarnings("ignore", message="This pattern is interpreted as a regular expression")

# order matters: first match wins
CHANNEL_RULES = [
    ("CHARGES", r"\b(CHARGES?|CHRGS?|CHG|CHGS|SMS ?ALERT|SMS CHG|AMC|ANNUAL FEE|ANNUAL MAINT|FEE|FEES|"
                r"MIN(IMUM)? ?BAL|NON ?MAINT|PENAL|CGST|SGST|IGST|GST ON|SERVICE TAX|DEBIT CARD ANNUAL|"
                r"ATM ?CHG|ISSUANCE|CHQ ?BOOK|CHEQUE ?BOOK|STOP ?PAYMENT|INSPECTION|LEDGER FOLIO|"
                r"FOLIO|PROCESSING FEE|CASH HANDLING|EXCESS TXN|ECS RTN CHG|RTN CHG|RETURN CHG|"
                r"BOUNCE CHG|IMPS CHG|NEFT CHG|RTGS CHG|UPI CHG|COMMISSION CHG|CONSOLIDATED CHARGES)\b"),
    ("INTEREST", r"\b(INT\.? ?PD|INT\.?CR|INTEREST|INT PAID|INT\.COLL|SB ?INT|CREDIT INTEREST|INT ON|INT\.?PAID|"
                 r"INT\.? ?CAPITALI[SZ]ED|OD INT|CC INT|INT DEBIT|INT\.DR)\b"),
    ("TAX", r"\b(TDS|CBDT|GST ?PAYMENT|INCOME ?TAX|ADVANCE TAX|TIN/|OLTAS|CHALLAN|PROFESSION TAX|GSTN)\b"),
    ("RTGS", r"\bRTGS\b|^R/|RTGS[\-/]"),
    ("NEFT", r"\bNEFT\b|^N/|NEFT[\-/\*]|\bNFT\b"),
    ("IMPS", r"\bIMPS\b|MMT/IMPS|IMPS[\-/]|\bP2A\b|\bMMT\b"),
    ("UPI", r"\bUPI\b|UPI[\-/]|/UPI|\bBHIM\b|\bVPA\b|@[A-Z]{2,15}\b|\bUPIAR\b|\bUPIAB\b"),
    ("ATM", r"\b(ATM|ATW|NWD|EAW|ATM ?WDL|ATM CASH|CASH WDL ATM|ATM WD|AWB|NFS|CARDLESS|MICRO ?ATM|AEPS)\b"),
    ("CASH", r"\b(CASH|CSH|CDM|BNA|CASH ?DEP|CASH ?DEPOSIT|BY ?CASH|CASH ?WDL|CASH ?PAID|CASH ?WITHDRAWAL|"
             r"CASH-|SELF ?WDL|CASH ?RECYCLER|CRM DEP)\b"),
    ("CARD-POS", r"\b(POS|PCD|ECOM|E-COM|VPS|IPS|VISA|RUPAY|MASTERCARD|DEBIT ?CARD|DC ?TXN|CARD ?TXN|"
                 r"POS ?TXN|ME DC|MPS|SWIPE)\b"),
    ("NACH-ECS", r"\b(NACH|ACH|ECS|MANDATE|E-?MANDATE|SI ?DR|STANDING ?INSTR|AUTO ?DEBIT|AUTOPAY|"
                 r"ACH-?DR|ACH-?CR|APBS|NACH-?DR|NACH-?CR|DBT)\b"),
    ("BBPS", r"\b(BBPS|BILLPAY|BILL ?PAY|BILLDESK|BPAY|RECHARGE)\b"),
    ("CHEQUE-CLG", r"\b(CLG|CLEARING|CHQ|CHEQUE|CTS|INW|INWARD|OUTWARD|OW ?CLG|IW ?CLG|TO ?CLG|BY ?CLG|"
                   r"MICR|TRANSFER ?CHQ|DD ISSUE|DEMAND ?DRAFT|PAY ?ORDER|BANKERS ?CHEQUE)\b"),
    ("INTERNAL", r"\b(MB[\-/ ]?OWN|MB[\-/ ]?WITHIN|OWN ?A/?C|SELF ?TRANSFER|SWEEP|TRF|TRANSFER|BY ?TRANSFER|"
                 r"TO ?TRANSFER|FT|INB|NETBANKING|NET ?BANKING|MOB|MOBILE ?BANKING|IB ?FUNDS|FUND ?TRANSFER|"
                 r"FUNDS ?TRANSFER|INTRA|WITHIN ?BANK|INF|INFT|BIL/INFT|IB|MB|YONO|BRANCH)\b"),
]
CHANNEL_RX = [(name, re.compile(rx)) for name, rx in CHANNEL_RULES]

REVERSAL_RX = re.compile(r"\b(REV|REVERSAL|REVERSED|REVERSE|RETURN|RETURNED|RTN|RET|REFUND|CHARGEBACK|"
                         r"FAILED|DECLINED|UNPAID|REJECT|REJECTED)\b")
BOUNCE_RX = re.compile(r"\b(BOUNCE|BOUNCED|INSUFF|INSUFFICIENT|FUNDS ?INSUFF|EXCEEDS ?ARRANGEMENT|"
                       r"CHQ ?RTN|CHQ ?RETURN|ECS ?RTN|NACH ?RTN|ACH ?RTN|MANDATE ?RTN|RETURN ?CHG|"
                       r"RTN ?CHG|DISHONOU?R|UNPAID)\b")
SELF_RX = re.compile(r"\b(SELF|OWN|MB[\-/ ]?OWN|OWN ?A/?C|SELF ?TRANSFER|SWEEP)\b")
SALARY_RX = re.compile(r"\b(SALARY|SAL|SALARIES|PAYROLL|STIPEND|WAGES|PENSION)\b")
LOAN_RX = re.compile(r"\b(EMI|LOAN|LN ?REPAY|FINANCE|FINSERV|CAPITAL|CREDIT ?CARD|CC ?PAYMENT|"
                     r"BAJAJ ?FIN|HDB ?FIN|TATA ?CAP|FULLERTON|MUTHOOT|MANAPPURAM|KREDITBEE|MONEYVIEW|"
                     r"NAVI ?FIN|CRED ?CLUB|PAYSENSE|LAZYPAY|SIMPL|SLICE|KISSHT|HOME ?CREDIT|IIFL)\b")

VPA_RX = re.compile(r"([A-Za-z0-9][A-Za-z0-9.\-_]{1,255}@[A-Za-z][A-Za-z0-9]{1,63})")
IFSC_RX = re.compile(r"\b([A-Z]{4}0[A-Z0-9]{6})\b")
ACCT_RX = re.compile(r"(?:A/?C|ACCOUNT|ACCT|ACC)\s*(?:NO\.?|NUMBER)?\s*[:\-\.]?\s*([X\*\d]{6,18})|\b([X\*]{2,}\d{3,6})\b")

# UPI handle -> app
PSP_APPS = [
    (r"^(ybl|ibl|axl)$", "PhonePe"),
    (r"^(okaxis|okhdfcbank|okicici|oksbi|okbizaxis|okbizicici)$", "Google Pay"),
    (r"^(paytm|ptyes|ptaxis|pthdfc|ptsbi|pytm)$", "Paytm"),
    (r"^(apl|yapl|rapl|amazonpay|amazon)$", "Amazon Pay"),
    (r"^(ikwik)$", "MobiKwik"), (r"^(upi)$", "BHIM"), (r"^(freecharge|fbl)$", "Freecharge"),
    (r"^(axisb|yescred|cred)$", "CRED"), (r"^(waaxis|wahdfcbank|wasbi|waicici|wa)$", "WhatsApp Pay"),
    (r"^(naviaxis|navi)$", "Navi"), (r"^(superyes|supermoney)$", "SuperMoney"),
    (r"^(jupiteraxis)$", "Jupiter"), (r"^(slc|sliceaxis)$", "slice"), (r"^(pockets|icici)$", "ICICI / Pockets"),
    (r"^(fam|fampay|idfcfirst)$", "FamPay / IDFC"), (r"^(timecosmos|tapicici)$", "TimePay"),
    (r"^(kotak|kmbl|kbl)$", "Kotak"), (r"^(hdfcbank|hdfcbankjd)$", "HDFC"), (r"^(sbi)$", "SBI / YONO"),
    (r"^(axisbank)$", "Axis"), (r"^(barodampay|bob)$", "Bank of Baroda"), (r"^(pnb)$", "PNB"),
    (r"^(airtel)$", "Airtel"), (r"^(jio)$", "JioPay"), (r"^(mairtel)$", "Airtel"),
]
PSP_RX = [(re.compile(p), a) for p, a in PSP_APPS]
APP_WORDS = [("PHONEPE", "PhonePe"), ("PAYTM", "Paytm"), ("GPAY", "Google Pay"), ("GOOGLE PAY", "Google Pay"),
             ("GOOGLEPAY", "Google Pay"), ("BHARATPE", "BharatPe"), ("AMAZON PAY", "Amazon Pay"),
             ("NAVI", "Navi"), ("SUPERMONEY", "SuperMoney"), ("CRED", "CRED"), ("MOBIKWIK", "MobiKwik"),
             ("BHIM", "BHIM"), ("WHATSAPP", "WhatsApp Pay")]
MERCHANT_VPA_RX = re.compile(r"(paytmqr|bharatpe|okbiz|^q\d{5,}|^qr|\.rzp|razorpay|cashfree|payu|pinelabs|mswipe|"
                             r"merchant|ezetap|\.mer|mab\.|^m\d{6,}|instamojo|yesbankltd|@hdfcbank$|"
                             r"gpay-\d|^bharatpe|\.payu|billdesk|ccavenue|phonepemerchant|@ibl$.*\d{8,})")

STOP_TOKENS = set("""UPI IMPS NEFT RTGS DR CR P2A P2M P2P TO BY TRANSFER TRF FT INB MB MOB NA REF UTR TXN TRAN
PAYMENT PAYMENTS SENT RECEIVED FROM TRANSFERTO TRANSFERFROM VIA USING PAID PAY CREDIT DEBIT DEP WDL BANK LTD LIMITED
MMT OUTWARD INWARD CMS ACH NACH ECS BIL INFT INF ONL NETBANKING THE AND FOR OF IN ON AT SBI HDFC ICICI AXIS
KOTAK CANARA BOI PNB YES IDFC FIRST RBL INDUSIND BANKING MOBILE YONO UPIAR UPIAB REV RETURN NO A/C AC NULL
NOT APPLICABLE INR RS SBIN HDFC0 ICIC UTIB CNRB CLG CHQ CHEQUE INW OW IW SI MANDATE EMI SIP AUTOPAY
DEPOSIT WITHDRAWAL CMS CRN NBSM SALARY SAL RETURN RTN FUNDS INSUFFICIENT INSUFF SELF OWN WITHIN
D C JAN FEB MAR APR MAY JUN JUL AUG SEP SEPT OCT NOV DEC""".split())

BANK_TOKEN_RX = re.compile(r"^(STATE BANK OF INDIA|HDFC BANK|ICICI BANK|AXIS BANK|KOTAK MAHINDRA BANK|PUNJAB NATIONAL BANK|"
                           r"CANARA BANK|UNION BANK OF INDIA|BANK OF BARODA|BANK OF INDIA|INDIAN BANK|YES BANK|"
                           r"IDFC FIRST BANK|INDUSIND BANK|FEDERAL BANK|PAYTM PAYMENTS BANK|AIRTEL PAYMENTS BANK|"
                           r"FINO PAYMENTS BANK|INDIA POST PAYMENTS BANK|[A-Z ]+ BANK( LTD| LIMITED)?|[A-Z]{3,4}B)$")


def load_keywords():
    with open(HERE / "keywords.json", encoding="utf-8") as f:
        kw = json.load(f)
    out = {}
    for group in ("business", "risk"):
        items = []
        for cat, words in kw[group].items():
            for w in words:
                w = w.strip().upper()
                if not w:
                    continue
                rx = re.compile(r"(?<![A-Z0-9])" + re.escape(w).replace(r"\ ", r"[\s\-_/\.]*") + r"(?![A-Z0-9])")
                items.append((w, cat, rx))
        out[group] = items
    out["meta"] = {"business_count": len(out["business"]), "risk_count": len(out["risk"]),
                   "risk_weights": kw.get("risk_weights", {})}
    return out


def psp_app(vpa: str | None, narr: str) -> str | None:
    if vpa:
        h = vpa.split("@", 1)[1].lower()
        for rx, app in PSP_RX:
            if rx.match(h):
                return app
    for w, app in APP_WORDS:
        if w in narr:
            return app
    return "Other UPI app" if vpa else None


def _entropy(s: str) -> float:
    c = Counter(s)
    n = len(s)
    return -sum(v / n * math.log2(v / n) for v in c.values()) if n else 0.0


def is_machine_text(s: str) -> bool:
    """'zZk3cag', 'AX12KQ9P' style codes rather than human words."""
    s = s.strip()
    if not (5 <= len(s) <= 24) or " " in s:
        return False
    has_d = any(ch.isdigit() for ch in s)
    has_a = any(ch.isalpha() for ch in s)
    mixed_case = any(ch.islower() for ch in s) and any(ch.isupper() for ch in s[1:])
    vowels = sum(ch in "aeiouAEIOU" for ch in s) / len(s)
    return has_a and (has_d or mixed_case) and (vowels < 0.25 or _entropy(s) > 2.8) and not s.isdigit()


def _tokens(narr: str):
    parts = re.split(r"[/\|\*:]|(?<=\S)-(?=\S)|--|\s-\s", narr)
    return [p.strip(" .,-_") for p in parts if p and p.strip(" .,-_")]


def parse_narration(narr_raw: str, channel: str):
    narr = narr_raw.upper()
    toks = _tokens(narr_raw)
    vpa = next((t.lower() for t in toks if VPA_RX.fullmatch(t)), None)
    if not vpa:
        vpa_m = VPA_RX.search(narr_raw)
        vpa = vpa_m.group(1).lower() if vpa_m else None
    if vpa and re.search(r"\.(com|in|co|net|org)$", vpa):
        vpa = None  # email address, not a UPI ID
    ifsc_m = IFSC_RX.search(narr)
    ifsc = ifsc_m.group(1) if ifsc_m else None
    accts = []
    for m in ACCT_RX.finditer(narr):
        a = m.group(1) or m.group(2)
        if a and not re.fullmatch(r"\d{12}", a or ""):
            accts.append(a)
    name, remark = None, None
    if channel in ("UPI", "IMPS", "NEFT", "RTGS", "INTERNAL", "NACH-ECS", "CHEQUE-CLG", "OTHER", "BBPS", "CARD-POS"):
        cands = []
        for t in _tokens(narr_raw):
            tu = t.upper().strip()
            if not tu or tu in STOP_TOKENS:
                continue
            if VPA_RX.fullmatch(t) or IFSC_RX.fullmatch(tu) or BANK_TOKEN_RX.match(tu) or tu in IFSC_BANKS:
                continue
            if re.fullmatch(r"[\dX\*]+", tu) or re.fullmatch(r"[A-Z]{0,4}\d{6,}[A-Z\d]*", tu):
                continue  # refs / account numbers / UTRs
            if len(re.sub(r"[^A-Z]", "", tu)) < 2:
                continue
            if re.match(r"^(BY|TO)\s+(TRANSFER|CLG|CASH)", tu):
                tu = re.sub(r"^(BY|TO)\s+(TRANSFER|CLG|CASH)\s*", "", tu)
                if not tu:
                    continue
            words = [w for w in re.split(r"\s+", t.strip()) if not re.fullmatch(r"[\dX\*]+", w.upper())]
            while words and words[0].upper().strip("-.,") in STOP_TOKENS:
                words.pop(0)
            while words and words[-1].upper().strip("-.,") in STOP_TOKENS | {"LTD", "LIMITED", "PVT"}:
                words.pop()
            if not words or len(re.sub(r"[^A-Z]", "", "".join(words).upper())) < 2:
                continue
            cands.append(" ".join(words))
        icici_upi = channel == "UPI" and re.match(r"^UPI/\d{9,}/", narr)
        if icici_upi:
            parts = narr_raw.split("/")
            remark = parts[2].strip() if len(parts) > 2 else None
            cands = []
        if cands:
            name = re.sub(r"\s+", " ", cands[0]).strip().upper()
            name = re.sub(r"^(MR|MRS|MS|M/S|SHRI|SMT)\.?\s+", "", name)
            if channel == "UPI" and len(cands) > 1:
                after = narr_raw.split(vpa_raw, 1)[1] if (vpa_raw := next((t for t in toks if VPA_RX.fullmatch(t)), None)) else ""
                after_c = [c for c in cands[1:] if c in after]
                remark = after_c[-1].strip() if after_c else (None if vpa_raw else cands[-1].strip())
    if channel == "UPI" and not name and vpa:
        name = vpa.split("@")[0].upper()
    if SELF_RX.search(narr) and accts:
        name = "OWN A/C " + accts[0]
    elif SELF_RX.search(narr) and channel in ("INTERNAL",) and not name:
        name = "OWN ACCOUNT"
    return vpa, ifsc, name, remark, accts


def classify(df: pd.DataFrame, holder_name: str | None = None) -> pd.DataFrame:
    df = df.copy()
    narr_u = df["narration"].fillna("").str.upper()
    ch = np.array(["OTHER"] * len(df), dtype=object)
    done = np.zeros(len(df), dtype=bool)
    for name, rx in CHANNEL_RX:
        hit = narr_u.str.contains(rx) & ~done
        # charges only if small or explicit (avoid "COMMISSION" business payments)
        if name == "CHARGES":
            amt = df["debit"].where(df["debit"] > 0, df["credit"])
            hit &= (amt <= 25000) | narr_u.str.contains(r"\b(CHARGES|CHRG|GST|FEE)\b")
        ch[hit.values] = name
        done |= hit.values
    df["channel"] = ch
    df["direction"] = np.where(df["credit"] > 0, "CR", "DR")
    df["amount"] = np.where(df["credit"] > 0, df["credit"], df["debit"])
    df["is_reversal"] = narr_u.str.contains(REVERSAL_RX)
    df["is_bounce"] = narr_u.str.contains(BOUNCE_RX)
    df["is_self"] = narr_u.str.contains(SELF_RX) & ~df["channel"].isin(["CASH", "ATM", "CHARGES"])
    df["is_salary"] = narr_u.str.contains(SALARY_RX) & (df["direction"] == "CR")
    df["is_loan"] = narr_u.str.contains(LOAN_RX)

    vpas, ifscs, names, remarks, accts, apps = [], [], [], [], [], []
    for narr, c in zip(df["narration"].fillna(""), df["channel"]):
        v, i, n, r, a = parse_narration(narr, c)
        vpas.append(v); ifscs.append(i); names.append(n); remarks.append(r); accts.append(";".join(a) if a else None)
        apps.append(psp_app(v, narr.upper()) if c == "UPI" else None)
    df["vpa"] = vpas
    df["cp_ifsc"] = ifscs
    df["cp_bank"] = [IFSC_BANKS.get(i[:4]) if i else None for i in ifscs]
    df["cp_name"] = names
    df["upi_remark"] = remarks
    df["accounts_in_narration"] = accts
    df["upi_app"] = apps
    df["is_merchant"] = [bool(v and MERCHANT_VPA_RX.search(v)) for v in vpas]
    df["remark_machine"] = [bool(r and is_machine_text(r)) for r in remarks]

    # counterparty key: UPI ID, else name, else channel bucket
    def key(ch_, vpa_, name_):
        if ch_ in ("CASH", "ATM", "CHARGES", "INTEREST", "TAX"):
            return ch_
        if isinstance(vpa_, str) and vpa_:
            return vpa_
        if isinstance(name_, str) and name_:
            return re.sub(r"[^A-Z0-9 ]", "", name_).strip()[:40] or "UNKNOWN"
        return "UNKNOWN"
    df["cp_key"] = [key(a, b, c) for a, b, c in zip(df["channel"], df["vpa"], df["cp_name"])]

    # related party: counterparty name looks like the account holder
    if holder_name:
        hn = set(w for w in re.sub(r"[^A-Z ]", " ", holder_name.upper()).split() if len(w) > 2
                 and w not in ("MR", "MRS", "MS", "SHRI", "SMT", "M/S"))
        if hn:
            def looks_self(n):
                if not isinstance(n, str) or not n:
                    return False
                w = set(re.sub(r"[^A-Z ]", " ", n).split())
                return len(w & hn) >= min(2, len(hn))
            df["is_self"] = df["is_self"] | (df["cp_name"].map(looks_self) & ~df["channel"].isin(["CASH", "ATM"]))
    return df


def keyword_hits(df: pd.DataFrame, kw):
    """Returns (business table rows, risk table rows, per-txn risk categories)."""
    narr_u = df["narration"].fillna("").str.upper()
    res = {}
    txn_risk = [set() for _ in range(len(df))]
    txn_kw = {"business": [[] for _ in range(len(df))], "risk": [[] for _ in range(len(df))]}   # keywords hit per txn
    for group in ("business", "risk"):
        rows = []
        for word, cat, rx in kw[group]:
            m = narr_u.str.contains(rx)
            if not m.any():
                continue
            sub = df[m]
            dr = sub[sub["direction"] == "DR"]
            cr = sub[sub["direction"] == "CR"]
            rows.append({"keyword": word, "category": cat, "dr_count": int(len(dr)), "dr_sum": float(dr["amount"].sum()),
                         "cr_count": int(len(cr)), "cr_sum": float(cr["amount"].sum()), "count": int(len(sub))})
            for i in np.flatnonzero(m.values):
                txn_kw[group][i].append(word)
                if group == "risk":
                    txn_risk[i].add(cat)
        res[group] = rows
    keyword_hits.per_txn = {g: [";".join(x) for x in txn_kw[g]] for g in txn_kw}   # read by analytics (keeps the 3-value return)
    return res["business"], res["risk"], [", ".join(sorted(s)) if s else "" for s in txn_risk]
