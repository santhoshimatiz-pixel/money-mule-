"""
Bank statement reader for Indian bank statements.

Reads Excel (.xlsx/.xls), CSV/TSV/TXT and PDF (text PDFs, password supported)
and returns one clean transaction table plus the statement header details.

The reader does not depend on one bank's layout:
  * it finds the header row by looking for date / narration / amount words,
  * it maps columns by synonyms (Withdrawal Amt., Debit, DR, Paid Out ...),
  * it handles single "Amount" + "Dr/Cr" columns, signed amounts,
    multi-line narrations, repeated page headers, "B/F" opening rows,
    newest-first statements and "1,234.00 Cr" style balances.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------
# column synonyms (lower case, punctuation removed)
# --------------------------------------------------------------------------
COLUMN_SYNONYMS = {
    "date": ["txn date", "transaction date", "tran date", "trans date", "date",
             "post date", "posting date", "txn posted date", "book date",
             "transaction posted date", "tran dt", "txn dt", "entry date"],
    "value_date": ["value date", "value dt", "valuedate", "val date"],
    "narration": ["narration", "description", "particulars", "transaction details",
                  "transaction remarks", "remarks", "details", "transaction description",
                  "transaction particulars", "narrative", "description narration",
                  "account description", "tran particulars", "naration"],
    "ref": ["chq ref no", "chq no", "cheque no", "ref no", "reference no", "chq ref number",
            "cheque number", "ref no cheque no", "chq no ref no", "utr no", "utr",
            "instrument no", "instr no", "reference", "ref", "chqno", "cheque ref no",
            "transaction id", "txn id", "tran id", "ref chq no", "chq ref no."],
    "debit": ["debit", "withdrawal", "withdrawals", "withdrawal amt", "withdrawal amount",
              "debit amount", "debit amt", "dr", "dr amount", "paid out", "withdrawal dr",
              "debits", "debit rs", "withdrawal inr", "debit inr", "amount dr"],
    "credit": ["credit", "deposit", "deposits", "deposit amt", "deposit amount", "credit amount",
               "credit amt", "cr", "cr amount", "paid in", "deposit cr", "credits", "credit rs",
               "deposit inr", "credit inr", "amount cr"],
    "amount": ["amount", "transaction amount", "txn amount", "amount inr", "amount rs", "amt"],
    "drcr": ["dr cr", "cr dr", "drcr", "crdr", "dr or cr", "type", "debit credit",
             "txn type", "transaction type", "d c", "cr dr indicator", "dr cr indicator"],
    "balance": ["balance", "closing balance", "running balance", "available balance",
                "balance amt", "balance amount", "balance inr", "balance rs", "bal",
                "closing bal", "book balance", "ledger balance"],
    "time": ["time", "txn time", "transaction time"],
    "branch": ["branch", "init br", "init branch", "branch code", "sol", "sol id"],
}

DATE_WORDS = {"date", "dt"}
NARR_WORDS = {"narration", "description", "particulars", "remarks", "details", "narrative", "naration"}
AMT_WORDS = {"debit", "credit", "withdrawal", "withdrawals", "deposit", "deposits", "amount",
             "dr", "cr", "paid"}
BAL_WORDS = {"balance", "bal"}

SKIP_ROW_RE = re.compile(
    r"^(opening balance|closing balance|total|grand total|page total|carried forward|"
    r"brought forward|b/f|c/f|balance b/f|balance c/f|statement summary|\*+|end of statement|"
    r"transaction total|totals)\b", re.I)
OPENING_RE = re.compile(r"(opening balance|balance b/?f|b/f|brought forward|balance forward)", re.I)

# IFSC bank code -> bank name
IFSC_BANKS = {
    "SBIN": "State Bank of India", "HDFC": "HDFC Bank", "ICIC": "ICICI Bank", "UTIB": "Axis Bank",
    "PUNB": "Punjab National Bank", "CNRB": "Canara Bank", "UBIN": "Union Bank of India",
    "BARB": "Bank of Baroda", "KKBK": "Kotak Mahindra Bank", "IDIB": "Indian Bank",
    "IOBA": "Indian Overseas Bank", "YESB": "Yes Bank", "INDB": "IndusInd Bank",
    "IDFB": "IDFC First Bank", "BKID": "Bank of India", "MAHB": "Bank of Maharashtra",
    "CBIN": "Central Bank of India", "UCBA": "UCO Bank", "PSIB": "Punjab & Sind Bank",
    "FDRL": "Federal Bank", "KARB": "Karnataka Bank", "KVBL": "Karur Vysya Bank",
    "CIUB": "City Union Bank", "TMBL": "Tamilnad Mercantile Bank", "SIBL": "South Indian Bank",
    "RATN": "RBL Bank", "AUBL": "AU Small Finance Bank", "ESFB": "Equitas SFB",
    "UJVN": "Ujjivan SFB", "DCBL": "DCB Bank", "JAKA": "J&K Bank", "DLXB": "Dhanlaxmi Bank",
    "BDBL": "Bandhan Bank", "IBKL": "IDBI Bank", "CSBK": "CSB Bank", "PYTM": "Paytm Payments Bank",
    "AIRP": "Airtel Payments Bank", "FINO": "Fino Payments Bank", "IPOS": "India Post Payments Bank",
    "APGB": "Andhra Pragathi Grameena Bank", "APGV": "Andhra Pradesh Grameena Vikas Bank",
    "SCBL": "Standard Chartered", "HSBC": "HSBC", "CITI": "Citibank", "DBSS": "DBS Bank",
    "NSPB": "NSDL Payments Bank", "JSFB": "Jana SFB", "SURY": "Suryoday SFB", "UTKS": "Utkarsh SFB",
    "ESMF": "ESAF SFB", "NESF": "North East SFB", "KVGB": "Karnataka Vikas Grameena Bank",
    "TBSB": "Telangana State Co-op Bank", "APBL": "Andhra Pradesh State Co-op Bank",
}
BANK_NAME_WORDS = [v.upper() for v in IFSC_BANKS.values()] + [
    "STATE BANK OF INDIA", "HDFC BANK", "ICICI BANK", "AXIS BANK", "CANARA BANK",
    "PUNJAB NATIONAL BANK", "UNION BANK OF INDIA", "BANK OF BARODA", "KOTAK MAHINDRA BANK",
]

META_PATTERNS = {
    "account_holder": [r"(?:account\s*holder(?:'?s)?\s*name|a/?c\s*name|account\s*name|customer\s*name|cust\s*name|name\s*of\s*(?:the\s*)?(?:customer|account\s*holder)|^name)\s*[:\-]?\s*(.+)"],
    "account_number": [r"(?:account\s*(?:no|number|num)|a/?c\s*(?:no|number)|acc(?:ount)?\s*no)\.?\s*[:\-]?\s*'?([Xx\*\d][Xx\*\d\s\-]{5,24})"],
    "customer_id": [r"(?:customer\s*id|cust(?:omer)?\s*id|cif\s*(?:no|number|id)?|client\s*id|crn)\.?\s*[:\-]?\s*([A-Za-z0-9\*]{4,20})"],
    "ifsc": [r"ifs(?:c)?\s*(?:code)?\s*[:\-]?\s*([A-Z]{4}0[A-Z0-9]{6})"],
    "micr": [r"micr\s*(?:code)?\s*[:\-]?\s*(\d{9})"],
    "branch": [r"(?:branch\s*name|branch|home\s*branch)\s*[:\-]?\s*([^:]{3,60})"],
    "account_type": [r"(?:account\s*type|a/?c\s*type|account\s*description|product(?:\s*(?:name|code))?|scheme(?:\s*name)?)\s*[:\-]\s*(?:\d+\s*-\s*)?([^:]{3,60})"],
    "account_status": [r"(?:account\s*status|a/?c\s*status|status)\s*[:\-]?\s*([^:]{3,40})"],
    "currency": [r"currency\s*[:\-]?\s*([A-Z]{3})"],
    "open_date": [r"(?:account\s*open(?:ing)?\s*date|a/?c\s*open\s*date|date\s*of\s*opening)\s*[:\-]?\s*([0-9A-Za-z\-/ ]{6,12})"],
    "mobile": [r"(?:mobile|phone|contact)\s*(?:no|number)?\.?\s*[:\-]?\s*([+\dXx\*][\dXx\* \-]{7,15})"],
    "email": [r"([A-Za-z0-9._%+\-\*]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})"],
    "pan": [r"\b([A-Z]{5}\d{4}[A-Z])\b"],
    "nominee": [r"nominee(?:\s*name)?\s*[:\-]?\s*([^:]{2,50})"],
    "joint_holder": [r"joint\s*holder(?:s)?(?:\s*name)?\s*[:\-]?\s*([^:]{2,60})"],
    "address": [r"address\s*[:\-]?\s*(.{5,160})"],
    "od_limit": [r"(?:od\s*limit|drawing\s*power|sanction(?:ed)?\s*limit|cc\s*limit)\s*[:\-]?\s*([\d,\.]+)"],
}
DATE_TOKEN = r"(\d{1,2}[\-/\. ](?:\d{1,2}|[A-Za-z]{3,9})[\-/\. ,]*\d{2,4}|\d{4}-\d{2}-\d{2})"
PERIOD_RE = re.compile(
    r"(?:period|from|statement\s*(?:of\s*account\s*)?(?:for|from)|between|duration)[^0-9A-Za-z]{0,20}"
    + DATE_TOKEN + r"\s*(?:to|till|-|–|and|upto)\s*" + DATE_TOKEN, re.I)


@dataclass
class ParsedStatement:
    transactions: pd.DataFrame
    meta: dict = field(default_factory=dict)
    header_fields: dict = field(default_factory=dict)
    column_map: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    source: dict = field(default_factory=dict)


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def norm_header(s) -> str:
    s = "" if s is None else str(s)
    s = s.replace("\n", " ").lower()
    s = re.sub(r"\(.*?\)", " ", s)        # drop "(INR)", "(₹)"
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and np.isnan(v):
        return ""
    s = str(v).replace("\r", " ").replace("\n", " ").strip()
    return "" if s.lower() in ("nan", "none", "nat") else s


AMT_CLEAN_RE = re.compile(r"[^\d\.\-]")


def parse_amount(v):
    """'1,23,456.78', '₹ 500', '(200.00)', '1,000.00 Cr', '-50' -> float; '' -> nan"""
    s = clean_cell(v)
    if not s or s in ("-", "--", "0.00-"):
        return np.nan
    neg = False
    su = s.upper()
    if su.endswith("DR") or su.endswith("DR.") or (s.startswith("(") and s.endswith(")")):
        neg = True
    if su.endswith("-"):  # "1,234.00-" (some core banking prints)
        neg = True
        s = s[:-1]
    s2 = AMT_CLEAN_RE.sub("", s)
    if s2.count("-") and not s2.startswith("-"):
        s2 = s2.replace("-", "")
    if s2 in ("", "-", ".", "-."):
        return np.nan
    try:
        val = float(s2)
    except ValueError:
        return np.nan
    return -abs(val) if neg else val


DATE_FORMATS = [
    "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y",
    "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d %b %y", "%d/%b/%Y", "%d/%b/%y",
    "%d %B %Y", "%d-%B-%Y", "%b %d, %Y", "%d %b, %Y", "%Y-%m-%d", "%Y/%m/%d",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M",
    "%Y-%m-%d %H:%M:%S", "%d-%b-%Y %H:%M:%S", "%d %b %Y %H:%M", "%d/%m/%y %H:%M",
    "%d-%m-%Y %I:%M %p", "%d/%m/%Y %I:%M %p", "%d/%m/%Y %I:%M:%S %p", "%d-%m-%y %H:%M",
]


def _excel_serial(s: str):
    try:
        f = float(s)
    except ValueError:
        return None
    if 20000 < f < 80000:
        return pd.Timestamp("1899-12-30") + pd.to_timedelta(f, unit="D")
    return None


def parse_dates(series: pd.Series) -> pd.Series:
    """Pick the format that parses most values (day first); returns datetime64."""
    s = series.map(clean_cell).str.replace(r"\s+", " ", regex=True).str.strip()
    s = s.str.replace(r"(?<=\d)(st|nd|rd|th)\b", "", regex=True)
    if not len(s):
        return pd.to_datetime(s)
    best, best_n = None, -1
    for fmt in DATE_FORMATS:
        p = pd.to_datetime(s, format=fmt, errors="coerce")
        n = int(p.notna().sum())
        if n > best_n:
            best, best_n = p, n
        if n == int((s != "").sum()):
            break
    out = best.copy()
    miss = out.isna() & (s != "")
    if miss.any():
        # Excel serial numbers, or datetimes already written by Excel
        alt = s[miss].map(_excel_serial)
        out.loc[miss] = pd.to_datetime(alt, errors="coerce")
        miss = out.isna() & (s != "")
        if miss.any():
            out.loc[miss] = pd.to_datetime(s[miss], errors="coerce", dayfirst=True, format="mixed")
    return pd.to_datetime(out, errors="coerce")


def is_date_like(s: str) -> bool:
    s = clean_cell(s)
    if not s or len(s) > 30:
        return False
    if re.match(r"^\d{1,2}[\-/\. ](\d{1,2}|[A-Za-z]{3,9})[\-/\. ,]*\d{2,4}", s):
        return True
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return True
    return _excel_serial(s) is not None and "." not in s[-3:]


# --------------------------------------------------------------------------
# reading files into a raw grid (list of rows)
# --------------------------------------------------------------------------
def _read_csv_grid(data: bytes):
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    import csv
    first = text[:5000]
    sep = "\t" if first.count("\t") > first.count(",") else ("|" if first.count("|") > first.count(",") else ",")
    rows = [list(r) for r in csv.reader(io.StringIO(text), delimiter=sep)]
    return rows, text


def _read_excel_grids(data: bytes, name: str):
    engine = "xlrd" if name.lower().endswith(".xls") else None
    try:
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=object, engine=engine)
    except Exception:
        # many bank ".xls" downloads are really HTML tables
        try:
            tables = pd.read_html(io.BytesIO(data))
            sheets = {f"table{i+1}": t for i, t in enumerate(tables)}
        except Exception as e:  # noqa
            raise ValueError(f"Could not read the Excel file: {e}")
    grids = {}
    for sh, df in sheets.items():
        rows = []
        for r in df.itertuples(index=False):
            row = []
            for v in r:
                if isinstance(v, (datetime, pd.Timestamp)):
                    row.append(v.strftime("%d/%m/%Y %H:%M:%S") if (v.hour or v.minute or v.second) else v.strftime("%d/%m/%Y"))
                elif isinstance(v, float) and not np.isnan(v) and v.is_integer() and abs(v) > 1e9:
                    row.append(str(int(v)))  # long account numbers
                else:
                    row.append(clean_cell(v))
            rows.append(row)
        grids[str(sh)] = rows
    return grids


def _read_pdf_grid(data: bytes, password: str | None):
    import pdfplumber
    rows, text_parts = [], []
    try:
        pdf = pdfplumber.open(io.BytesIO(data), password=password or "")
    except Exception as e:
        msg = str(e)
        if "password" in msg.lower() or "PDFPasswordIncorrect" in type(e).__name__ or not msg:
            raise ValueError("This PDF is password protected. Enter the statement password "
                             "(often customer ID / date of birth / first 4 letters of name + DOB).")
        raise ValueError(f"Could not open the PDF: {e}")
    with pdf:
        n_pages = len(pdf.pages)
        line_rows, text_rows = [], []
        for page in pdf.pages:
            text_parts.append(page.extract_text() or "")
            for t in page.extract_tables() or []:
                line_rows.extend([[clean_cell(c) for c in r] for r in t])
        if _grid_has_header(line_rows):
            rows = line_rows
        else:
            # tables drawn without ruling lines: use word positions
            for page in pdf.pages:
                for t in page.extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text",
                                              "snap_tolerance": 3, "join_tolerance": 3,
                                              "intersection_tolerance": 5}) or []:
                    text_rows.extend([[clean_cell(c) for c in r] for r in t])
            rows = text_rows if _grid_has_header(text_rows) else (line_rows or text_rows)
    return rows, "\n".join(text_parts), n_pages


# --------------------------------------------------------------------------
# header detection and column mapping
# --------------------------------------------------------------------------
def _header_score(row) -> int:
    cells = [norm_header(c) for c in row if clean_cell(c)]
    if len(cells) < 3:
        return 0
    words = set(" ".join(cells).split())
    score = 0
    if any(("date" in c) or c in ("dt", "txn dt", "tran dt") for c in cells):
        score += 1
    if words & NARR_WORDS:
        score += 1
    if words & AMT_WORDS:
        score += 1
    if words & BAL_WORDS:
        score += 1
    # header cells are short labels, not long sentences or numbers
    if any(len(c) > 45 for c in cells) or sum(bool(re.search(r"\d{3,}", c)) for c in cells) > 1:
        score -= 2
    return score


def _grid_has_header(rows) -> bool:
    return any(_header_score(r) >= 3 for r in rows[:400])


def _merge_two_row_header(rows, i):
    """Some banks split headers in two rows ("Withdrawal" / "Amt.")."""
    h = [clean_cell(c) for c in rows[i]]
    if i + 1 < len(rows):
        nxt = [clean_cell(c) for c in rows[i + 1]]
        if nxt and not any(is_date_like(c) for c in nxt) and sum(bool(c) for c in nxt) >= 1 \
                and all(len(c) < 20 and not re.search(r"\d{3,}", c) for c in nxt if c) \
                and _header_score(nxt) < 3 and any(c for c in nxt):
            merged = [(a + " " + b).strip() for a, b in zip(h, nxt + [""] * (len(h) - len(nxt)))]
            return merged, 2
    return h, 1


def map_columns(header) -> dict:
    hn = [norm_header(c) for c in header]
    used, cmap = set(), {}
    order = ["value_date", "date", "narration", "debit", "credit", "balance", "drcr", "amount",
             "ref", "time", "branch"]

    def match(key, exact_only):
        for syn in COLUMN_SYNONYMS[key]:
            for j, h in enumerate(hn):
                if j in used or not h:
                    continue
                if h == syn or (not exact_only and (h.startswith(syn + " ") or h.endswith(" " + syn) or f" {syn} " in f" {h} ")):
                    if key == "date" and "value" in h:
                        continue
                    if key in ("debit", "credit", "amount") and ("balance" in h or h in ("dr cr", "cr dr", "dr or cr", "d c")):
                        continue
                    if key == "drcr" and ("date" in h or "amount" in h and h not in ("dr cr", "cr dr")):
                        continue
                    if key == "narration" and ("date" in h):
                        continue
                    return j
        return None

    for exact in (True, False):
        for key in order:
            if key in cmap:
                continue
            j = match(key, exact)
            if j is not None:
                cmap[key] = j
                used.add(j)
    if "date" not in cmap and "value_date" in cmap:
        cmap["date"] = cmap.pop("value_date")
    return cmap


def find_header(rows):
    best_i, best_s = None, 0
    for i, r in enumerate(rows[:400]):
        s = _header_score(r)
        if s > best_s:
            best_i, best_s = i, s
        if s >= 4:
            break
    if best_i is None or best_s < 3:
        return None
    return best_i


# --------------------------------------------------------------------------
# header / metadata
# --------------------------------------------------------------------------
def extract_header_fields(lines):
    """Generic 'Key : Value' pairs from the lines above the transaction table."""
    fields = {}
    for ln in lines:
        cells = [c for c in (ln if isinstance(ln, list) else [ln]) if clean_cell(c)]
        if not cells:
            continue
        # key / ":" / value laid out across cells
        k = 0
        while k < len(cells):
            c = clean_cell(cells[k])
            if len(c) > 1 and c.endswith(":") and k + 1 < len(cells):
                fields.setdefault(c.rstrip(": "), clean_cell(cells[k + 1]))
                k += 2
                continue
            if c == ":" and 0 < k < len(cells) - 1:
                fields.setdefault(clean_cell(cells[k - 1]), clean_cell(cells[k + 1]))
            m = re.match(r"^([A-Za-z][A-Za-z .'/()&]{1,40}?)\s*:\s*(.+)$", c)
            if m:
                fields.setdefault(m.group(1).strip(), m.group(2).strip())
            elif k + 1 < len(cells) and re.match(r"^[A-Za-z][A-Za-z .'/()&]{1,35}$", c) and \
                    len(cells) in (2, 4, 6) and k % 2 == 0:
                fields.setdefault(c.strip(), clean_cell(cells[k + 1]))
            k += 1
    # drop noise
    return {k: v for k, v in fields.items() if v and len(k) <= 40 and len(v) <= 200}


def extract_meta(text: str, fields: dict) -> dict:
    meta = {}
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    probe = lines + [f"{k} : {v}" for k, v in fields.items()]
    for key, pats in META_PATTERNS.items():
        for pat in pats:
            rx = re.compile(pat, re.I | re.M)
            for ln in probe:
                m = rx.search(ln)
                if m:
                    val = m.group(1).strip(" :-|\t'")
                    # cut at the next "Label :" on the same line
                    val = re.split(r"\s{2,}|\s+(?=[A-Z][A-Za-z /.]{2,25}\s*:)", val)[0].strip(" :-|")
                    if val and key not in meta:
                        meta[key] = val
                        break
            if key in meta:
                break
    if "account_holder" not in meta:
        for ln in lines[:25]:
            m = re.match(r"^((?:MR|MRS|MS|M/S|SHRI|SMT|DR)\.?\s+[A-Z][A-Za-z .&]{2,60})$", ln.strip(), re.I)
            if m:
                meta["account_holder"] = m.group(1).strip()
                break
    if "account_number" in meta:
        meta["account_number"] = re.sub(r"[\s\-]", "", meta["account_number"])
    if "account_holder" in meta:
        meta["account_holder"] = re.sub(r"^(mr|mrs|ms|m/s|shri|smt)\.?\s+", lambda m: m.group(0), meta["account_holder"], flags=re.I)
        meta["account_holder"] = meta["account_holder"][:80]
    m = PERIOD_RE.search(" ".join(probe))
    if m:
        d = parse_dates(pd.Series([m.group(1), m.group(2)]))
        if d.notna().all():
            meta["period_from"] = d.iloc[0].strftime("%Y-%m-%d")
            meta["period_to"] = d.iloc[1].strftime("%Y-%m-%d")
    ifsc = meta.get("ifsc") or (re.search(r"\b([A-Z]{4}0[A-Z0-9]{6})\b", text or "") or [None, None])[1]
    if ifsc:
        meta["ifsc"] = ifsc
        meta["bank"] = IFSC_BANKS.get(ifsc[:4], meta.get("bank"))
    if "bank" not in meta or not meta.get("bank"):
        up = (text or "").upper()[:4000]
        for b in BANK_NAME_WORDS:
            if b in up:
                meta["bank"] = b.title()
                break
    return meta


# --------------------------------------------------------------------------
# main entry
# --------------------------------------------------------------------------
def parse_statement(data: bytes, filename: str, password: str | None = None) -> ParsedStatement:
    name = filename.lower()
    warnings, source = [], {"file": filename, "size_kb": round(len(data) / 1024, 1)}
    text_for_meta = ""
    if name.endswith(".pdf") or data[:5] == b"%PDF-":
        rows, text_for_meta, n_pages = _read_pdf_grid(data, password)
        source.update(type="PDF", pages=n_pages)
        if not rows:
            raise ValueError("No table text found in this PDF. If it is a scanned image, it needs OCR first.")
        grid_name = "pdf"
    elif name.endswith((".xlsx", ".xlsm", ".xls")):
        grids = _read_excel_grids(data, name)
        scored = sorted(grids.items(), key=lambda kv: (find_header(kv[1]) is not None, len(kv[1])), reverse=True)
        grid_name, rows = scored[0]
        source.update(type="Excel", sheet=grid_name, sheets=len(grids))
    else:
        rows, text_for_meta = _read_csv_grid(data)
        source.update(type="CSV/Text")
        grid_name = "csv"

    hi = find_header(rows)
    if hi is None:
        raise ValueError("Could not find the transaction table header (looked for Date / Narration / "
                         "Debit / Credit / Balance columns).")
    header, hrows = _merge_two_row_header(rows, hi)
    cmap = map_columns(header)
    if "date" not in cmap:
        raise ValueError(f"No date column found in header: {header}")
    if not ({"debit", "credit"} & set(cmap) or "amount" in cmap):
        raise ValueError(f"No debit/credit/amount columns found in header: {header}")

    above = rows[:hi]
    if not text_for_meta:
        text_for_meta = "\n".join("  ".join(clean_cell(c) for c in r if clean_cell(c)) for r in above)
    header_fields = extract_header_fields(above if grid_name != "pdf" else text_for_meta.splitlines()[:60])
    meta = extract_meta(text_for_meta if grid_name != "pdf" else "\n".join(text_for_meta.splitlines()[:80]),
                        header_fields)
    # rows after the table (footer) may hold more header info in some layouts
    hnorm = [norm_header(c) for c in header]

    recs, opening_from_row = [], None
    di, ni = cmap["date"], cmap.get("narration")
    width = len(header)
    for r in rows[hi + hrows:]:
        r = [clean_cell(c) for c in r] + [""] * max(0, width - len(r))
        if not any(r):
            continue
        if [norm_header(c) for c in r[:width]] == hnorm or _header_score(r) >= 3:
            continue  # repeated header on a new page
        dcell = r[di] if di < len(r) else ""
        narr = r[ni] if ni is not None and ni < len(r) else ""
        joined = " ".join(c for c in r if c)
        if not is_date_like(dcell):
            # opening balance row ("B/F", "Opening Balance")
            if OPENING_RE.search(joined) and "balance" in cmap and opening_from_row is None:
                ob = parse_amount(r[cmap["balance"]])
                if not np.isnan(ob):
                    opening_from_row = ob
                continue
            if SKIP_ROW_RE.search(narr or joined):
                continue
            # continuation of the previous narration (multi-line)
            amts = [parse_amount(r[cmap[k]]) for k in ("debit", "credit", "amount") if k in cmap]
            if recs and narr and all(np.isnan(a) for a in amts):
                recs[-1]["narration"] = (recs[-1]["narration"] + " " + narr).strip()
                if "ref" in cmap and r[cmap["ref"]] and not recs[-1].get("ref"):
                    recs[-1]["ref"] = r[cmap["ref"]]
            continue
        if OPENING_RE.search(narr) and not narr.upper().startswith(("UPI", "NEFT", "IMPS", "RTGS")):
            ob = parse_amount(r[cmap["balance"]]) if "balance" in cmap else np.nan
            if not np.isnan(ob) and opening_from_row is None:
                opening_from_row = ob
            continue
        if SKIP_ROW_RE.search(narr):
            continue
        rec = {"date_raw": dcell, "narration": narr}
        for k in ("value_date", "ref", "time", "branch", "drcr"):
            if k in cmap:
                rec[k] = r[cmap[k]]
        for k in ("debit", "credit", "amount", "balance"):
            if k in cmap:
                rec[k] = parse_amount(r[cmap[k]])
        recs.append(rec)

    if not recs:
        raise ValueError("Header found but no transaction rows could be read.")
    df = pd.DataFrame(recs)

    # ---- amounts -> debit / credit
    if "debit" in df or "credit" in df:
        df["debit"] = df.get("debit", pd.Series(np.nan, index=df.index)).abs()
        df["credit"] = df.get("credit", pd.Series(np.nan, index=df.index)).abs()
        # Some layouts put both in one column pair but use "amount" + "drcr"
        if "amount" in df and df[["debit", "credit"]].isna().all(axis=1).mean() > 0.5:
            pass
        else:
            df = df.drop(columns=[c for c in ("amount",) if c in df])
    if "amount" in df:
        amt = df["amount"]
        if "drcr" in df:
            flag = df["drcr"].fillna("").str.upper().str.strip()
            is_dr = flag.str.startswith(("D", "W")) | flag.str.contains("DEBIT")
            is_cr = flag.str.startswith(("C", "DEP")) | flag.str.contains("CREDIT")
        else:
            is_dr = amt < 0
            is_cr = amt > 0
            # all positive and no flag: decide from balance movement
            if not is_dr.any() and "balance" in df:
                prev = df["balance"].shift(1)
                diff = df["balance"] - prev
                is_dr = diff < 0
                is_cr = ~is_dr
                warnings.append("Debit/credit side worked out from the balance movement (no Dr/Cr column).")
        df["debit"] = np.where(is_dr, amt.abs(), np.nan)
        df["credit"] = np.where(is_cr & ~is_dr, amt.abs(), np.nan)
        df = df.drop(columns=["amount"])
    # "1,234.00 Cr" in a single amount col with no drcr col handled above; drop blank rows
    df["debit"] = df["debit"].fillna(0.0)
    df["credit"] = df["credit"].fillna(0.0)
    zero = (df["debit"] == 0) & (df["credit"] == 0)
    if zero.any():
        warnings.append(f"{int(zero.sum())} rows with no amount were skipped.")
        df = df[~zero].copy()

    # ---- dates
    df["date"] = parse_dates(df["date_raw"])
    bad = df["date"].isna()
    if bad.any():
        warnings.append(f"{int(bad.sum())} rows with unreadable dates were skipped.")
        df = df[~bad].copy()
    if "value_date" in df:
        df["value_date"] = parse_dates(df["value_date"])
    # time: separate column, or inside the date cell
    if "time" in df:
        t = pd.to_datetime(df["time"].astype(str).str.strip(), format="mixed", errors="coerce")
        df["hour"] = t.dt.hour
    else:
        has_time = df["date_raw"].astype(str).str.contains(r"\d{1,2}:\d{2}")
        df["hour"] = np.where(has_time, df["date"].dt.hour, np.nan)
    df["date"] = df["date"].dt.normalize()

    # ---- order: make chronological (keep original order inside a day)
    df["src_row"] = np.arange(len(df))
    if len(df) > 1 and df["date"].iloc[0] > df["date"].iloc[-1]:
        df = df.iloc[::-1].copy()
        df["src_row"] = np.arange(len(df))
        warnings.append("Statement was newest-first; re-ordered oldest-first.")
    elif not df["date"].is_monotonic_increasing:
        warnings.append("Some dates are out of order in the file; the file (posting) order was kept.")
    df = df.reset_index(drop=True)

    # ---- balance
    if "balance" not in df or df["balance"].isna().all():
        warnings.append("No balance column: balances were rebuilt from a zero opening balance.")
        df["balance"] = (df["credit"] - df["debit"]).cumsum()
        df["balance_source"] = "rebuilt"
        meta["opening_balance"] = 0.0
    else:
        df["balance_source"] = "statement"
        first = df.iloc[0]
        ob = first["balance"] - first["credit"] + first["debit"] if not np.isnan(first["balance"]) else np.nan
        meta["opening_balance"] = float(opening_from_row if opening_from_row is not None else ob)
        if opening_from_row is not None and not np.isnan(ob) and abs(opening_from_row - ob) > 1:
            warnings.append(f"Opening balance row (₹{opening_from_row:,.2f}) differs from the first "
                            f"row's implied opening (₹{ob:,.2f}).")
        df["balance"] = df["balance"].ffill()
    meta["closing_balance"] = float(df["balance"].iloc[-1])

    for c in ("ref", "value_date", "branch", "drcr"):
        if c not in df:
            df[c] = None
    df["narration"] = df["narration"].fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    df = df.drop(columns=[c for c in ("date_raw", "time") if c in df])

    column_map = {k: clean_cell(header[v]) for k, v in cmap.items()}
    source["rows"] = int(len(df))
    return ParsedStatement(transactions=df, meta=meta, header_fields=header_fields,
                           column_map=column_map, warnings=warnings, source=source)
