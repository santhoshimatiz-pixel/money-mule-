# Statement Intelligence — Phase 1: single-account dashboard

Upload **one** Indian bank statement (Excel / CSV / PDF) and get a full financial-intelligence
dashboard for that account. Runs on your computer (nothing uploaded anywhere), or on Render (see below).

## Run

**Windows:** double-click `run.bat` (first run installs packages into `.venv`, then opens http://127.0.0.1:8010).
**Linux / Mac:** `./run.sh`

Keep the server window open. Pick a file → (PDF password if any) → **Analyse**.
Use **Try a sample…** to see the five built-in test statements.

**Clickable tiles:** every number tile (marked ›) opens what it counts: the filtered transaction list
(e.g. Total credits → all credits) or the card that explains it (e.g. Money out within 1 day → holding-time chart).

**Channel breakdown amount filter:** Activity tab → Min / Max ₹ boxes and quick ranges (< ₹10K … ≥ ₹10L);
the table recalculates and a row click opens those transactions. The Transactions tab also has a Max ₹ box.

**Date filter on the overview charts:** above “Monthly credits vs debits” and “Channel mix” — Date range (from → to),
Single day, a month, or All / Last 7 / Last 30 days. Periods up to 2 months show daily bars. “Show these transactions”
opens the Transactions tab for that period (it also has From / To date boxes).

**Date filter on the Activity tab:** the same period bar (Date range / Single day / month / All / Last 7 / Last 30 days)
filters Day-wise value, Day-wise count, Monthly summary, Weekday pattern (or Hour × weekday) and Peak days together.

**Date filter on the Fund flow tab:** the same period bar filters the tiles, “How long credited money stays”
(credits received in the period; matching still runs over the whole statement), the fund-flow sync chart, both
in → out matrices (money that left in the period), rapid in-out events and daily fund consolidation.

**Date filter on every analysis tab:** Benford & structuring, Narration & business, Counterparties and Financial profile now
have the same period bar as Overview, Activity and Fund flow. With no filter they show exactly the backend figures; with a
filter they are recalculated in the browser for that period. Recurring payments, salary / EMI are detected on the whole
statement (they need several months); the tables then show months and totals inside the period.

**Dark / light mode:** the ☀ / ☾ button at the top right switches the theme; the choice is remembered in this browser.
The exported HTML report has the same button.

Exports: **Excel workbook** (25 sheets incl. every enriched transaction) and **HTML report**
(one self-contained file that opens offline in any browser — good for case files).

## Deploy on Render

1. Put this folder in a GitHub repo (`render.yaml` must be at the repo root):
   ```
   cd statement-intel
   git init && git add . && git commit -m "Statement Intelligence"
   git branch -M main
   git remote add origin https://github.com/<you>/statement-intel.git
   git push -u origin main
   ```
2. Render dashboard → **New +** → **Blueprint** → pick the repo → **Apply**.
   (Or **New + → Web Service** by hand: Runtime *Python 3*, Build `pip install -r requirements.txt`,
   Start `uvicorn app:app --app-dir backend --host 0.0.0.0 --port $PORT --workers 1`,
   Health check `/healthz`, env `PYTHON_VERSION=3.13.5`.)
3. When asked, set **APP_PASSWORD** (Environment tab). The site then asks for user `admin` + that password.
   **Set it** — without it anyone with the URL can upload statements and see results.
4. Open `https://statement-intel-xxxx.onrender.com`.

Notes for the hosted version
- Uploaded statements go to the Render server's memory (never to disk) and are dropped after
  `MAX_RESULTS` newer analyses or a restart. Exports work only until then — re-analyse if you get "Result expired".
- Free plan: 512 MB RAM and the service sleeps after 15 min idle (first visit then takes ~1 min).
  Statements up to a few thousand rows are fine; for 10k+ rows use a 2 GB instance (40k rows needs ~2 GB and ~30 s).
- Keep `--workers 1`: results are kept in that one process's memory for the Excel / HTML exports.
- Optional env vars: `APP_USER` (default admin), `MAX_RESULTS` (5), `MAX_UPLOAD_MB` (25).
- `run.bat` / `run.sh` still work locally exactly as before.

Command line, no browser needed:

```
python analyze.py "D:\statements\acct_0420.xlsx" --out reports
python analyze.py statement.pdf --password ABCD1234 --rapid-min 25000
```

> If Windows Application Control / Smart App Control blocks packages in the new `.venv`
> (as happened with MuleHunter Web), copy the working `.venv` from your mule-hunter-web
> folder into this folder and add the missing packages: `.venv\Scripts\pip install pdfplumber xlrd`.

## What it extracts (deck modules → where in the dashboard)

| # | Deck module | Dashboard | What's added beyond the deck |
|---|---|---|---|
| 1 | Customer & account profiling | Profile & integrity | holder, a/c no, bank (from IFSC), branch, type, status, CIF, MICR, address, period, open date, nominee/joint, OD limit, every "label : value" in the header |
| – | *new* Statement integrity | Profile & integrity | row-by-row balance reconciliation (edited-statement check), opening + CR − DR = closing, duplicates, 30-day gaps, period cover, value-date lag |
| 2 | Activity measurement | Overview, Activity | count/value/avg/median/max, active days, txns per active day, monthly averages, turnover ÷ balance, retention ratio |
| 3 | Payment type analytics | Activity | UPI, IMPS, NEFT, RTGS, CASH, ATM, CHEQUE-CLG, NACH-ECS, CARD-POS, BBPS, INTERNAL (MB-OWN etc.), CHARGES, INTEREST, TAX |
| 4 | Pattern visualisation | Overview, Activity | daily DR/CR value & count, monthly bars, balance trend, weekday, **hour × weekday heatmap** when times exist |
| 5 | Benford's law | Benford & structuring | first-digit test for all / credits / debits, MAD + Nigrini verdict, χ², z per digit, round-figure analysis |
| 6 | Fund-flow synchronisation | Fund flow | daily count and value correlation, days in ≈ out |
| 7 | Daily fund consolidation | Fund flow, Activity | full daily table with EOD balance, peak days, burst days (> 3σ) |
| 8 | Pass-through detection | Fund flow | **holding time of credited money** (latest-money-first and oldest-money-first), **money-in-via → money-out-via matrix** (all and same-day), **rapid in-out events** (balance drawn back down ≥ 80% within 1 day) |
| 9 | Business intelligence engine | Narration & business | 385 business keywords in 14 categories, 169 risk keywords in 8 categories (gaming/betting, crypto, forex, scam/task words, lending apps, cash intermediaries, aggregators) — edit `backend/keywords.json` |
| 10 | Narration intelligence | Narration & business | UPI ID, UPI app from handle (@ybl PhonePe, @okaxis GPay …), P2P vs merchant, UPI remark text in CR / DR, **code-like remarks** (zZk3cag) |
| 11 | Relationship analytics | Counterparties | counterparty per UPI ID / name, bank from IFSC, account numbers in narrations, own-account transfers, two-way parties, new parties per month |
| 12 | Concentration risk | Counterparties | top 1/5/10 share, HHI, payers / payees, top payer & payee charts |
| 13 | Structuring | Benford & structuring | repeated amounts, just-below-threshold bands (₹50k PAN, ₹2 L 269ST, ₹10 L), split cash days, monthly cash vs ₹10 L CTR |
| – | *new* Financial profile | Financial profile | salary/income detection, recurring debits (EMI, SIP, insurance, rent), FOIR, AMB, days < ₹1,000, bounces, charges, interest, cash share, dormancy |
| – | *new* Red flags + risk score | Overview | 20+ explained rules, severity, score 0-100 (critical 25 / serious 15 / warning 7) |
| – | *new* Transaction explorer | Transactions | search + filters (channel, side, flag, amount); click any party / keyword / remark elsewhere to jump here |

## How the reader copes with different banks

No bank-specific templates. It finds the header row by its words (Date / Narration / Debit /
Credit / Balance and ~150 synonyms like "Withdrawal Amt.", "Paid In", "Tran Particulars"), then handles:
single Amount + Dr/Cr column, signed amounts, "1,234.00 Cr" balances, multi-line narrations,
repeated page headers, B/F opening rows, newest-first order, two-row headers, Excel serial dates,
HTML-disguised .xls, password PDFs, PDFs with and without table lines.

Tested on synthetic statements in SBI, HDFC, ICICI (password PDF) and Kotak (Amount + Dr/Cr with times)
layouts, plus a normal salaried account as a control (score 0, no flags). **Not yet tested on your real
statements** — if one fails, the error says what was missing; send me the header row (masked) and the
synonym/pattern can be added in `backend/parser.py`.

## Files

```
backend/parser.py       reads files, finds the table, header details, dates, amounts
backend/classify.py     channels, flags, counterparty / UPI / app / remark extraction
backend/analytics.py    all modules, red flags, score
backend/keywords.json   business and risk keyword lists (edit freely)
backend/exports.py      Excel workbook + self-contained HTML
backend/app.py          local web server (FastAPI)
backend/sample_statements.py   makes the test statements in sample-data/
frontend/               dashboard (plain HTML/JS, Chart.js bundled — works offline)
analyze.py              command-line version
```

## Limits

* Scanned (image) PDFs need OCR first; the page says so.
* Counterparty names come from narrations, so quality depends on how much the bank prints.
* Rules and thresholds are starting points for investigation, not findings — tune them in `analytics.py`.
* Phase 2 (multiple statements / linking accounts) can reuse the per-account JSON from `analyze.py`.
