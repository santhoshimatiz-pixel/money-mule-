"""
Single-account financial intelligence.

analyze(parsed) -> (report dict, enriched transactions DataFrame)

Modules
  1  profile          customer / account details from the statement header
  -  integrity        balance continuity (tamper check), duplicates, gaps, period cover
  2  activity         counts, sums, averages, active days, dormancy
  3  channels         UPI / IMPS / NEFT / RTGS / CASH / ATM / CHEQUE / NACH / CHARGES ...
  4  time patterns    daily / monthly / weekday / hour, balance trend
  5  benford          first-digit test (MAD, chi-square, z per digit), round amounts
  6  fund flow sync   daily debit-credit correlation (count and value)
  7  daily            daily consolidation, peak and burst days
  8  pass-through     FIFO holding time of credited money, inflow->outflow channel matrix,
                      rapid in-out events, retention ratio
  9  business         350+ business keywords, risk keywords (gaming, crypto, forex, scam, lending ...)
  10 narration        UPI app (handle), P2P vs merchant, UPI remarks, machine-like codes
  11 relationships    counterparties, two-way parties, self / related accounts, accounts in narration
  12 concentration    top-N share, HHI, unique payers / payees, new parties by month
  13 structuring      repeated amounts, just-below-threshold amounts, cash totals vs CTR
  -  financial        income, recurring credits / debits (EMI, SIP), FOIR, AMB, bounces, cash use
  -  red flags        explained flags + overall risk score
"""
from __future__ import annotations

import math
from collections import deque, defaultdict

import numpy as np
import pandas as pd

from classify import classify, keyword_hits, load_keywords

SEV_POINTS = {"critical": 25, "serious": 15, "warning": 7, "info": 0}
BENFORD = {d: math.log10(1 + 1 / d) for d in range(1, 10)}
NON_PARTY = {"CASH", "ATM", "CHARGES", "INTEREST", "TAX", "UNKNOWN"}


def _f(x):
    if x is None:
        return None
    if isinstance(x, (np.floating, float)):
        return None if (math.isnan(x) or math.isinf(x)) else round(float(x), 2)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    if isinstance(x, pd.Timestamp):
        return None if pd.isna(x) else x.strftime("%Y-%m-%d")
    return x


def to_py(o):
    if isinstance(o, dict):
        return {str(k): to_py(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [to_py(v) for v in o]
    if isinstance(o, pd.DataFrame):
        return [to_py(r) for r in o.to_dict("records")]
    try:
        if pd.isna(o) and not isinstance(o, str):
            return None
    except (TypeError, ValueError):
        pass
    return _f(o)


def _cv(a):
    a = np.asarray(a, dtype=float)
    return float(np.std(a) / np.mean(a)) if len(a) and np.mean(a) else 9.9


# --------------------------------------------------------------------------
def integrity_checks(df, meta, warnings, source):
    out = {"parse_warnings": list(warnings), "source": source}
    if (df["balance_source"] == "statement").all():
        prev = df["balance"].shift(1)
        prev.iloc[0] = meta.get("opening_balance", np.nan)
        expected = prev + df["credit"] - df["debit"]
        diff = (df["balance"] - expected).round(2)
        brk = diff.abs() > 1.0
        # rows on the same date may be printed in a different order than posted.
        # A break is excused only if the row's implied previous balance exists among
        # that day's balances (or the day's opening balance), i.e. a re-ordering explains it.
        excused = pd.Series(False, index=df.index)
        for d in df.loc[brk, "date"].unique():
            gi = df.index[df["date"] == d]
            start = df.loc[gi[0] - 1, "balance"] if gi[0] > 0 else meta.get("opening_balance", np.nan)
            pool = np.append(df.loc[gi, "balance"].values, start)
            for i in gi:
                if brk[i]:
                    implied = df.loc[i, "balance"] - df.loc[i, "credit"] + df.loc[i, "debit"]
                    if np.any(np.abs(pool - implied) <= 1.0):
                        excused[i] = True
        # the row after an edited row also breaks; report the edited one (first of a +x / -x pair)
        real = brk & ~excused
        out["balance_checked"] = True
        out["balance_breaks"] = int(real.sum())
        out["same_day_order_only"] = int((brk & excused).sum())
        out["break_rows"] = to_py(pd.DataFrame({
            "row": df.index[real] + 1, "date": df.loc[real, "date"], "narration": df.loc[real, "narration"].str[:80],
            "debit": df.loc[real, "debit"], "credit": df.loc[real, "credit"],
            "balance_shown": df.loc[real, "balance"], "balance_expected": expected[real], "difference": diff[real]}).head(100))
    else:
        out["balance_checked"] = False
        out["balance_breaks"] = None
    ob = meta.get("opening_balance", 0.0) or 0.0
    out["reconcile"] = {"opening": ob, "credits": float(df["credit"].sum()), "debits": float(df["debit"].sum()),
                        "closing_shown": float(df["balance"].iloc[-1]),
                        "closing_expected": float(ob + df["credit"].sum() - df["debit"].sum())}
    out["reconcile"]["difference"] = round(out["reconcile"]["closing_shown"] - out["reconcile"]["closing_expected"], 2)
    dup_cols = ["date", "narration", "debit", "credit", "balance"]
    out["duplicate_rows"] = int(df.duplicated(dup_cols).sum())
    # gaps
    d = df["date"].drop_duplicates().sort_values()
    gaps = d.diff().dt.days.fillna(0)
    big = gaps[gaps >= 30]
    out["gaps_30d"] = [{"from": _f(d.loc[i - 1] if i - 1 in d.index else d.iloc[0]), "to": _f(d.loc[i]), "days": int(g)}
                       for i, g in big.items()]
    pf, pt = meta.get("period_from"), meta.get("period_to")
    out["period_stated"] = {"from": pf, "to": pt}
    out["period_data"] = {"from": _f(df["date"].min()), "to": _f(df["date"].max())}
    if pf and pt:
        out["period_cover_ok"] = bool(df["date"].min() >= pd.Timestamp(pf) - pd.Timedelta(days=1) and
                                      df["date"].max() <= pd.Timestamp(pt) + pd.Timedelta(days=1))
    if df["value_date"].notna().any():
        vd = pd.to_datetime(df["value_date"], errors="coerce")
        lag = (df["date"] - vd).dt.days.abs()
        out["value_date_lag_over_3d"] = int((lag > 3).sum())
    return out


def benford_test(amounts):
    a = np.asarray([x for x in amounts if x >= 10], dtype=float)
    n = len(a)
    if n == 0:
        return {"n": 0, "rows": []}
    first = np.array([int(str(int(x))[0]) for x in a])
    rows, mad, chi = [], 0.0, 0.0
    for d in range(1, 10):
        c = int((first == d).sum())
        po, pe = c / n, BENFORD[d]
        z = (abs(po - pe) - 1 / (2 * n)) / math.sqrt(pe * (1 - pe) / n)
        mad += abs(po - pe)
        chi += (c - n * pe) ** 2 / (n * pe)
        rows.append({"digit": d, "count": c, "observed": po, "expected": pe, "deviation": abs(po - pe),
                     "z": max(z, 0.0), "significant": bool(z > 1.96)})
    mad /= 9
    verdict = ("Close conformity" if mad < 0.006 else "Acceptable conformity" if mad < 0.012
               else "Marginal conformity" if mad < 0.015 else "Nonconformity")
    return {"n": n, "rows": rows, "mad": mad, "chi_square": chi, "chi_critical_5pct": 15.507,
            "verdict": verdict, "reliable": n >= 300}


def fifo_holding(df, opening, method="LIFO"):
    """How long each credited rupee stays before it is debited.
    LIFO: a debit uses the most recent money first (shows money that passes straight through
    even when the account keeps a float). FIFO: oldest money first (conservative)."""
    lots = deque()
    # segments: [credit row (-1 = opening balance, -2 = no credit left / overdraft), debit row (-1 = still in account), amount]
    # lets the dashboard recompute holding time and the matrices for any date range
    segs = []
    if opening and opening > 0:
        lots.append([opening, None, "OPENING", -1])
    buckets = defaultdict(float)
    matrix = defaultdict(lambda: defaultdict(float))
    same_day_matrix = defaultdict(lambda: defaultdict(float))
    order = ["Same day", "1 day", "2-3 days", "4-7 days", "8-30 days", "Over 30 days"]
    for i, (date, cr, dr, ch) in enumerate(zip(df["date"], df["credit"], df["debit"], df["channel"])):
        if cr > 0:
            lots.append([cr, date, ch, i])
        if dr > 0:
            need = dr
            while need > 0.004 and lots:
                lot = lots[-1] if method == "LIFO" else lots[0]
                take = min(lot[0], need)
                if lot[1] is not None:
                    days = (date - lot[1]).days
                    b = order[0] if days <= 0 else order[1] if days == 1 else order[2] if days <= 3 else \
                        order[3] if days <= 7 else order[4] if days <= 30 else order[5]
                    buckets[b] += take
                    if days <= 0:
                        same_day_matrix[lot[2]][ch] += take
                matrix[lot[2]][ch] += take
                segs.append([lot[3], i, round(float(take), 2)])
                lot[0] -= take
                need -= take
                if lot[0] <= 0.004:
                    lots.pop() if method == "LIFO" else lots.popleft()
            if need > 0.004:
                matrix["OVERDRAFT / UNMATCHED"][ch] += need
                segs.append([-2, i, round(float(need), 2)])
    retained = sum(l[0] for l in lots if l[1] is not None)
    segs += [[l[3], -1, round(float(l[0]), 2)] for l in lots if l[1] is not None and l[0] > 0.004]
    total_cr = float(df["credit"].sum())
    rows = [{"bucket": b, "amount": buckets.get(b, 0.0), "share": buckets.get(b, 0.0) / total_cr if total_cr else 0}
            for b in order]
    rows.append({"bucket": "Still in account", "amount": retained, "share": retained / total_cr if total_cr else 0})

    def mtx(m):
        srcs = sorted(m, key=lambda k: -sum(m[k].values()))
        dsts = sorted({d for s in m for d in m[s]}, key=lambda d: -sum(m[s].get(d, 0) for s in m))
        return {"from": srcs, "to": dsts, "values": [[m[s].get(d, 0.0) for d in dsts] for s in srcs]}
    within1 = buckets.get("Same day", 0) + buckets.get("1 day", 0)
    return {"buckets": rows, "matrix": mtx(matrix), "same_day_matrix": mtx(same_day_matrix), "segments": segs,
            "exit_within_1d_share": within1 / total_cr if total_cr else 0,
            "exit_same_day_share": buckets.get("Same day", 0) / total_cr if total_cr else 0}


def rapid_in_out(df, min_credit=10000, out_ratio=0.8):
    """Credits >= min_credit that were drawn down again by the end of the next day.

    Drawdown = how far the balance fell back towards its level just before the credit:
        (balance before + credit - lowest balance up to end of next day) / credit
    Payments funded by money that was already in the account do not count, so a big
    supplier payment after a small receipt is not called pass-through."""
    ev = []
    dates = df["date"].values.astype("datetime64[D]")
    bal = df["balance"].values.astype(float)
    cred = df["credit"].values
    end_idx = np.searchsorted(dates, dates + np.timedelta64(1, "D"), side="right")
    cand = np.flatnonzero((cred >= min_credit) & ~df["is_self"].values & ~df["is_reversal"].values)
    for i in cand:
        c = cred[i]
        pre = bal[i] - c + df["debit"].values[i]
        if i + 1 >= end_idx[i]:
            continue
        win = bal[i + 1:end_idx[i]]
        j = int(np.argmin(win)) + i + 1
        drawn = min(c, pre + c - bal[j])
        if drawn < out_ratio * c:
            continue
        used = df.iloc[i + 1:j + 1]
        used = used[used["debit"] > 0]
        r = df.iloc[i]
        ev.append({"date": r["date"], "credit": c, "channel": r["channel"],
                   "from": r["cp_name"] or r["vpa"] or r["channel"], "out_amount": float(drawn),
                   "out_share": float(drawn) / c, "out_count": int(len(used)),
                   "same_day": bool(df["date"].iloc[j] == r["date"]),
                   "balance_before": float(pre), "lowest_after": float(bal[j]),
                   "to": ", ".join(pd.unique(used["cp_name"].fillna(used["channel"]).astype(str))[-4:]),
                   "out_channels": ", ".join(pd.unique(used["channel"].astype(str))[:4]), "row": int(df.index[i])})
    return ev


def recurring(df, direction, min_months=3, cv_max=0.2):
    sub = df[(df["direction"] == direction) & ~df["cp_key"].isin(NON_PARTY) & ~df["is_reversal"]]
    out = []
    for key, g in sub.groupby("cp_key"):
        months = g["date"].dt.to_period("M")
        mandate = g["is_loan"].any() or g["channel"].eq("NACH-ECS").any() or g["is_salary"].any()
        if months.nunique() < (2 if mandate else min_months):
            continue
        per_month = g.groupby(months)["amount"].sum()
        cv = _cv(per_month.values)
        if cv > cv_max:
            continue
        dom = g["date"].dt.day
        out.append({"counterparty": g["cp_name"].mode().iloc[0] if g["cp_name"].notna().any() else key,
                    "key": key, "months": int(months.nunique()), "typical_amount": float(per_month.median()),
                    "day_of_month": int(dom.median()), "channel": g["channel"].mode().iloc[0],
                    "total": float(g["amount"].sum()), "cv": cv,
                    "kind": ("SIP / investment" if g["narration"].str.upper().str.contains(r"\b(?:SIP|MUTUAL FUND|MF|PPF|NPS|RD)\b").any()
                             else "Insurance" if g["narration"].str.upper().str.contains(r"\b(?:LIC|INSURANCE|PREMIUM)\b").any()
                             else "EMI / loan" if g["is_loan"].any() or (g["channel"].eq("NACH-ECS").any() and direction == "DR")
                             else "Salary" if g["is_salary"].any() else "Recurring")})
    return sorted(out, key=lambda r: -r["typical_amount"])


# --------------------------------------------------------------------------
def analyze(parsed, kw=None, rapid_min=10000):
    kw = kw or load_keywords()
    meta = dict(parsed.meta)
    df = classify(parsed.transactions, meta.get("account_holder"))
    business, risk, txn_risk = keyword_hits(df, kw)
    df["risk_kw"] = txn_risk
    df["biz_kws"] = keyword_hits.per_txn["business"]     # keywords per transaction, for date filtering in the dashboard
    df["risk_kws"] = keyword_hits.per_txn["risk"]
    df["month"] = df["date"].dt.to_period("M").astype(str)
    rep = {"meta": meta, "header_fields": parsed.header_fields, "column_map": parsed.column_map}

    cr = df[df["direction"] == "CR"]
    dr = df[df["direction"] == "DR"]
    n = len(df)
    total_cr, total_dr = float(cr["amount"].sum()), float(dr["amount"].sum())

    # ---------------- integrity
    rep["integrity"] = integrity_checks(df, meta, parsed.warnings, parsed.source)

    # ---------------- daily / calendar balance
    daily = df.groupby("date").agg(dr_count=("debit", lambda s: int((s > 0).sum())), dr_sum=("debit", "sum"),
                                   cr_count=("credit", lambda s: int((s > 0).sum())), cr_sum=("credit", "sum"),
                                   eod_balance=("balance", "last"), txns=("amount", "size"))
    cal = pd.date_range(df["date"].min(), df["date"].max(), freq="D")
    bal = daily["eod_balance"].reindex(cal).ffill()
    amb = float(bal.mean())
    days_span = len(cal)
    daily_tot = daily["dr_sum"] + daily["cr_sum"]
    z = (daily_tot - daily_tot.mean()) / (daily_tot.std(ddof=0) or 1)
    daily["burst"] = z > 3
    rep["daily"] = to_py(daily.reset_index().rename(columns={"index": "date"}))
    rep["balance_series"] = {"dates": [d.strftime("%Y-%m-%d") for d in cal], "balance": [_f(v) for v in bal.values]}
    rep["peak_days"] = to_py(daily.assign(total=daily_tot).sort_values("total", ascending=False)
                             .head(10).reset_index())

    # ---------------- KPIs / activity
    active_days = int(daily.shape[0])
    months_span = max(days_span / 30.44, 1)
    rep["kpis"] = {
        "transactions": n, "credits": int(len(cr)), "debits": int(len(dr)),
        "credit_share": len(cr) / n if n else 0, "debit_share": len(dr) / n if n else 0,
        "total_credit": total_cr, "total_debit": total_dr, "net_flow": total_cr - total_dr,
        "avg_credit": float(cr["amount"].mean()) if len(cr) else 0, "avg_debit": float(dr["amount"].mean()) if len(dr) else 0,
        "median_credit": float(cr["amount"].median()) if len(cr) else 0, "median_debit": float(dr["amount"].median()) if len(dr) else 0,
        "max_credit": float(cr["amount"].max()) if len(cr) else 0, "max_debit": float(dr["amount"].max()) if len(dr) else 0,
        "opening_balance": meta.get("opening_balance"), "closing_balance": meta.get("closing_balance"),
        "avg_daily_balance": amb, "min_balance": float(bal.min()), "max_balance": float(bal.max()),
        "days_in_period": days_span, "active_days": active_days, "active_day_share": active_days / days_span,
        "txns_per_active_day": n / active_days if active_days else 0,
        "monthly_avg_credit": total_cr / months_span, "monthly_avg_debit": total_dr / months_span,
        "turnover_to_balance": (total_cr + total_dr) / amb if amb > 0 else None,
        "retention_ratio": (total_cr - total_dr) / total_cr if total_cr else 0,
        "unique_counterparties": int(df.loc[~df["cp_key"].isin(NON_PARTY), "cp_key"].nunique()),
        "first_date": _f(df["date"].min()), "last_date": _f(df["date"].max()),
    }

    # ---------------- channels
    ch = []
    for c, g in df.groupby("channel"):
        gd, gc = g[g["direction"] == "DR"], g[g["direction"] == "CR"]
        ch.append({"channel": c, "dr_count": int(len(gd)), "dr_sum": float(gd["amount"].sum()),
                   "cr_count": int(len(gc)), "cr_sum": float(gc["amount"].sum()),
                   "count_share": len(g) / n, "value_share": float(g["amount"].sum()) / (total_cr + total_dr)})
    rep["channels"] = sorted(ch, key=lambda r: -(r["dr_sum"] + r["cr_sum"]))

    # ---------------- monthly
    mon = []
    for m, g in df.groupby("month"):
        gd, gc = g[g["direction"] == "DR"], g[g["direction"] == "CR"]
        mb = bal[(bal.index.to_period("M").astype(str) == m)]
        mon.append({"month": m, "cr_count": int(len(gc)), "cr_sum": float(gc["amount"].sum()),
                    "dr_count": int(len(gd)), "dr_sum": float(gd["amount"].sum()),
                    "net": float(gc["amount"].sum() - gd["amount"].sum()),
                    "avg_balance": float(mb.mean()), "min_balance": float(mb.min()), "closing": float(mb.iloc[-1]),
                    "cash_in": float(gc.loc[gc["channel"] == "CASH", "amount"].sum()),
                    "cash_out": float(gd.loc[gd["channel"].isin(["CASH", "ATM"]), "amount"].sum()),
                    "payers": int(gc.loc[~gc["cp_key"].isin(NON_PARTY), "cp_key"].nunique()),
                    "payees": int(gd.loc[~gd["cp_key"].isin(NON_PARTY), "cp_key"].nunique())})
    rep["monthly"] = mon

    # ---------------- time patterns
    wd = df.groupby(df["date"].dt.dayofweek).agg(count=("amount", "size"), value=("amount", "sum"))
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    rep["weekday"] = [{"day": names[i], "count": int(wd["count"].get(i, 0)), "value": float(wd["value"].get(i, 0))} for i in range(7)]
    has_hour = df["hour"].notna().mean() > 0.5
    if has_hour:
        hh = df.dropna(subset=["hour"])
        hm = hh.groupby([hh["date"].dt.dayofweek, hh["hour"].astype(int)]).size()
        rep["hour_heatmap"] = [[int(hm.get((d, h), 0)) for h in range(24)] for d in range(7)]
        night = hh["hour"].between(0, 4) | (hh["hour"] >= 23)
        rep["night_share"] = float(night.mean())
    else:
        rep["hour_heatmap"] = None
        rep["night_share"] = None

    # ---------------- correlation (fund flow synchronisation)
    act = daily[(daily["dr_count"] > 0) | (daily["cr_count"] > 0)]
    def corr(a, b):
        return float(np.corrcoef(a, b)[0, 1]) if len(a) > 2 and np.std(a) > 0 and np.std(b) > 0 else None
    rep["sync"] = {"count_correlation": corr(act["dr_count"], act["cr_count"]),
                   "value_correlation": corr(act["dr_sum"], act["cr_sum"]),
                   "days_both_sides": int(((daily["dr_count"] > 0) & (daily["cr_count"] > 0)).sum()),
                   "matched_days": int((((daily[["dr_sum", "cr_sum"]].min(axis=1)) /
                                         daily[["dr_sum", "cr_sum"]].max(axis=1).replace(0, np.nan)) >= 0.8).sum())}

    # ---------------- benford + round amounts
    rep["benford"] = benford_test(df["amount"].values)
    rep["benford_cr"] = benford_test(cr["amount"].values)
    rep["benford_dr"] = benford_test(dr["amount"].values)
    rnd = []
    for lab, g in (("Credits", cr), ("Debits", dr)):
        a = g["amount"]
        big = a[a >= 1000]
        rnd.append({"side": lab, "n": int(len(a)),
                    "mult_100": float(((a % 100) == 0).mean()) if len(a) else 0,
                    "mult_1000": float(((a % 1000) == 0).mean()) if len(a) else 0,
                    "mult_10000": float(((a % 10000) == 0).mean()) if len(a) else 0,
                    "round_1000_of_large": float(((big % 1000) == 0).mean()) if len(big) else 0,
                    "paise": float(((a * 100).round() % 100 != 0).mean()) if len(a) else 0})
    rep["round_amounts"] = rnd

    # ---------------- pass-through
    pt = fifo_holding(df, meta.get("opening_balance") or 0, "LIFO")
    fifo = fifo_holding(df, meta.get("opening_balance") or 0, "FIFO")
    pt["fifo_buckets"] = fifo["buckets"]
    pt["fifo_exit_within_1d_share"] = fifo["exit_within_1d_share"]
    pt["fifo_segments"] = fifo["segments"]
    rapid = rapid_in_out(df, rapid_min)
    rapid_rows = set(e["row"] for e in rapid)
    df["rapid_in_out"] = df.index.isin(rapid_rows)
    pt["rapid_events"] = to_py(rapid)   # all events: the dashboard filters them by date
    pt["rapid_count"] = len(rapid)
    pt["rapid_value"] = float(sum(e["credit"] for e in rapid))
    pt["rapid_min_credit"] = rapid_min
    rep["pass_through"] = to_py(pt)

    # ---------------- keywords
    bcat = defaultdict(lambda: {"dr_count": 0, "dr_sum": 0.0, "cr_count": 0, "cr_sum": 0.0})
    for r in business:
        for k in ("dr_count", "dr_sum", "cr_count", "cr_sum"):
            bcat[r["category"]][k] += r[k]
    for r in business + risk:
        r["dr_share"] = r["dr_sum"] / total_dr if total_dr else 0
        r["cr_share"] = r["cr_sum"] / total_cr if total_cr else 0
    rcat = defaultdict(lambda: {"count": 0, "value": 0.0, "keywords": set()})
    for i, cats in enumerate(txn_risk):
        for c in [x.strip() for x in cats.split(",") if x.strip()]:
            rcat[c]["count"] += 1
            rcat[c]["value"] += float(df["amount"].iloc[i])
    for r in risk:
        rcat[r["category"]]["keywords"].add(r["keyword"])
    rep["business"] = {"keywords": sorted(business, key=lambda r: -(r["dr_sum"] + r["cr_sum"])),
                       "categories": sorted([{"category": k, **v} for k, v in bcat.items()],
                                            key=lambda r: -(r["dr_sum"] + r["cr_sum"])),
                       "library_size": kw["meta"]["business_count"],
                       "kw_cat": {r["keyword"]: r["category"] for r in business}}
    rep["risk_keywords"] = {"keywords": sorted(risk, key=lambda r: -(r["dr_sum"] + r["cr_sum"])),
                            "categories": sorted([{"category": k, "count": v["count"], "value": v["value"],
                                                   "keywords": sorted(v["keywords"])} for k, v in rcat.items()],
                                                 key=lambda r: -r["value"]),
                            "library_size": kw["meta"]["risk_count"],
                            "kw_cat": {r["keyword"]: r["category"] for r in risk}}

    # ---------------- narration intelligence
    upi = df[df["channel"] == "UPI"]
    apps = []
    for a, g in upi.groupby(upi["upi_app"].fillna("Unknown")):
        apps.append({"app": a, "cr_count": int((g["direction"] == "CR").sum()), "dr_count": int((g["direction"] == "DR").sum()),
                     "cr_sum": float(g.loc[g["direction"] == "CR", "amount"].sum()),
                     "dr_sum": float(g.loc[g["direction"] == "DR", "amount"].sum())})
    def remarks(side):
        s = upi[upi["direction"] == side]["upi_remark"].dropna()
        s = s[s.str.len() > 0]
        vc = s.value_counts().head(40)
        return [{"text": t, "count": int(c), "machine": bool(upi.loc[upi["upi_remark"] == t, "remark_machine"].any())}
                for t, c in vc.items()]
    handles = upi["vpa"].dropna().str.split("@").str[1].value_counts().head(20)
    rep["narration"] = {
        "upi_count": int(len(upi)), "upi_share": len(upi) / n if n else 0,
        "apps": sorted(apps, key=lambda r: -(r["cr_count"] + r["dr_count"])),
        "handles": [{"handle": "@" + h, "count": int(c)} for h, c in handles.items()],
        "merchant_count": int(upi["is_merchant"].sum()), "p2p_count": int((~upi["is_merchant"]).sum()),
        "merchant_value": float(upi.loc[upi["is_merchant"], "amount"].sum()),
        "p2p_value": float(upi.loc[~upi["is_merchant"], "amount"].sum()),
        "remarks_cr": remarks("CR"), "remarks_dr": remarks("DR"),
        "machine_remark_count": int(upi["remark_machine"].sum()),
        "machine_remark_share": float(upi["remark_machine"].mean()) if len(upi) else 0,
        "unique_vpas": int(upi["vpa"].nunique()),
    }

    # ---------------- counterparties + concentration
    parties = df[~df["cp_key"].isin(NON_PARTY)]
    cps = []
    for k, g in parties.groupby("cp_key"):
        gc, gd = g[g["direction"] == "CR"], g[g["direction"] == "DR"]
        cps.append({"key": k, "name": g["cp_name"].mode().iloc[0] if g["cp_name"].notna().any() else k,
                    "vpa": g["vpa"].dropna().iloc[0] if g["vpa"].notna().any() else None,
                    "bank": g["cp_bank"].dropna().iloc[0] if g["cp_bank"].notna().any() else None,
                    "channels": ", ".join(sorted(g["channel"].unique())),
                    "cr_count": int(len(gc)), "cr_sum": float(gc["amount"].sum()),
                    "dr_count": int(len(gd)), "dr_sum": float(gd["amount"].sum()),
                    "cr_share": float(gc["amount"].sum()) / total_cr if total_cr else 0,
                    "dr_share": float(gd["amount"].sum()) / total_dr if total_dr else 0,
                    "first": g["date"].min(), "last": g["date"].max(), "active_days": int(g["date"].nunique()),
                    "two_way": bool(len(gc) and len(gd)), "self": bool(g["is_self"].any()),
                    "merchant": bool(g["is_merchant"].any()),
                    "risk": ", ".join(sorted({c for c in g["risk_kw"] if c}))})
    cps.sort(key=lambda r: -(r["cr_sum"] + r["dr_sum"]))

    def conc(side):
        key = "cr_sum" if side == "CR" else "dr_sum"
        tot = total_cr if side == "CR" else total_dr
        vals = sorted([c[key] for c in cps if c[key] > 0], reverse=True)
        sh = [v / tot for v in vals] if tot else []
        return {"parties": len(vals), "top1": sum(sh[:1]), "top5": sum(sh[:5]), "top10": sum(sh[:10]),
                "hhi": sum(s * s for s in sh) * 10000, "named_share": sum(sh)}
    first_seen = parties.groupby("cp_key")["date"].min().dt.to_period("M").astype(str).value_counts()
    rep["counterparties"] = {
        "table": to_py(cps[:500]), "total": len(cps),
        "concentration": {"credit": conc("CR"), "debit": conc("DR")},
        "top_credit": to_py(sorted([c for c in cps if c["cr_sum"] > 0], key=lambda r: -r["cr_sum"])[:15]),
        "top_debit": to_py(sorted([c for c in cps if c["dr_sum"] > 0], key=lambda r: -r["dr_sum"])[:15]),
        "new_by_month": [{"month": m, "new": int(first_seen.get(m, 0))} for m in sorted(df["month"].unique())],
    }

    # ---------------- relationships / related accounts
    accts = defaultdict(lambda: {"count": 0, "cr": 0.0, "dr": 0.0, "narrations": []})
    for _, r in df[df["accounts_in_narration"].notna()].iterrows():
        for a in str(r["accounts_in_narration"]).split(";"):
            accts[a]["count"] += 1
            accts[a]["cr"] += r["credit"]
            accts[a]["dr"] += r["debit"]
            if len(accts[a]["narrations"]) < 2:
                accts[a]["narrations"].append(r["narration"][:70])
    selfd = df[df["is_self"]]
    rep["relationships"] = {
        "accounts_in_narration": sorted([{"account": k, **v} for k, v in accts.items()], key=lambda r: -r["count"])[:100],
        "self_transfer": {"count": int(len(selfd)), "cr_sum": float(selfd["credit"].sum()), "dr_sum": float(selfd["debit"].sum())},
        "two_way": to_py([c for c in cps if c["two_way"]][:100]),
        "banks": [{"bank": b, "count": int(c)} for b, c in df["cp_bank"].dropna().value_counts().head(15).items()],
    }

    # ---------------- structuring
    def rep_amounts(g):
        vc = g["amount"].round(2).value_counts()
        vc = vc[vc > 1].head(20)
        return [{"amount": float(a), "count": int(c), "total": float(a * c)} for a, c in vc.items()]
    cash_in = cr[cr["channel"] == "CASH"]
    bands = [("Cash deposit ₹45,000–49,999 (PAN reporting at ₹50,000)", cash_in, 45000, 49999.99),
             ("Any credit ₹45,000–49,999", cr, 45000, 49999.99),
             ("Cash ₹1,90,000–1,99,999 (Sec 269ST ₹2 lakh)", df[df["channel"] == "CASH"], 190000, 199999.99),
             ("Any transaction ₹9,00,000–9,99,999 (just under ₹10 lakh)", df, 900000, 999999.99),
             ("RTGS-sized credit split below ₹2 lakh (₹1,90,000–1,99,999)", cr[cr["channel"] != "CASH"], 190000, 199999.99)]
    band_rows = []
    df["near_threshold"] = False
    for lab, g, lo, hi in bands:
        h = g[(g["amount"] >= lo) & (g["amount"] <= hi)]
        df.loc[h.index, "near_threshold"] = True
        band_rows.append({"band": lab, "count": int(len(h)), "total": float(h["amount"].sum()),
                          "dates": ", ".join(sorted({d.strftime("%d-%m-%Y") for d in h["date"]})[:8])})
    cash_month = []
    for m, g in df.groupby("month"):
        ci = g[(g["channel"] == "CASH") & (g["direction"] == "CR")]["amount"]
        co = g[(g["channel"].isin(["CASH", "ATM"])) & (g["direction"] == "DR")]["amount"]
        cash_month.append({"month": m, "cash_in": float(ci.sum()), "cash_in_count": int(len(ci)),
                           "cash_out": float(co.sum()), "cash_out_count": int(len(co)),
                           "ctr_level": bool(ci.sum() >= 1_000_000 or co.sum() >= 1_000_000),
                           "just_below_ctr": bool(900_000 <= ci.sum() < 1_000_000 or 900_000 <= co.sum() < 1_000_000)})
    split_days = []
    for d, g in cash_in.groupby("date"):
        if len(g) >= 2 and g["amount"].sum() >= 50000 and (g["amount"] < 50000).all():
            split_days.append({"date": d, "deposits": int(len(g)), "total": float(g["amount"].sum()),
                               "amounts": ", ".join(f"{a:,.0f}" for a in g["amount"])})
    rep["structuring"] = {"repeated_dr": rep_amounts(dr), "repeated_cr": rep_amounts(cr),
                          "bands": band_rows, "cash_by_month": cash_month, "split_cash_days": to_py(split_days)}

    # ---------------- financial profile
    genuine_cr = cr[~cr["is_self"] & ~cr["is_reversal"]]
    rec_cr = recurring(df, "CR")
    rec_dr = recurring(df, "DR", cv_max=0.25)
    salary = [r for r in rec_cr if r["kind"] == "Salary"] or ([] if not cr["is_salary"].any() else [
        {"counterparty": "Salary credits", "typical_amount": float(cr[cr["is_salary"]].groupby("month")["amount"].sum().median()),
         "months": int(cr[cr["is_salary"]]["month"].nunique()), "kind": "Salary"}])
    income = sum(r["typical_amount"] for r in salary) if salary else None
    obligations = sum(r["typical_amount"] for r in rec_dr if r["kind"] == "EMI / loan")
    charges = df[df["channel"] == "CHARGES"]
    rep["financial"] = {
        "monthly_genuine_inflow": float(genuine_cr["amount"].sum()) / months_span,
        "monthly_outflow": total_dr / months_span,
        "salary": to_py(salary), "estimated_income": income,
        "recurring_credits": to_py(rec_cr[:30]), "recurring_debits": to_py(rec_dr[:30]),
        "monthly_emi": obligations, "foir": (obligations / income) if income else None,
        "bounces": int(df["is_bounce"].sum()),
        "bounce_rows": to_py(df[df["is_bounce"]][["date", "narration", "debit", "credit"]].head(50)),
        "reversals": int(df["is_reversal"].sum()),
        "charges_total": float(charges["debit"].sum()), "charges_count": int(len(charges)),
        "interest_earned": float(df[(df["channel"] == "INTEREST") & (df["direction"] == "CR")]["amount"].sum()),
        "interest_paid": float(df[(df["channel"] == "INTEREST") & (df["direction"] == "DR")]["amount"].sum()),
        "cash_deposit_share": float(cash_in["amount"].sum()) / total_cr if total_cr else 0,
        "cash_withdrawal_share": float(dr[dr["channel"].isin(["CASH", "ATM"])]["amount"].sum()) / total_dr if total_dr else 0,
        "amb": amb, "days_below_1000": int((bal < 1000).sum()), "days_negative": int((bal < 0).sum()),
        "min_balance": float(bal.min()),
    }

    # ---------------- dormancy then burst
    dorm = []
    for g in rep["integrity"]["gaps_30d"]:
        if g["days"] >= 60:
            to = pd.Timestamp(g["to"])
            after = df[(df["date"] >= to) & (df["date"] < to + pd.Timedelta(days=30))]["amount"].sum()
            prior = df[df["date"] < to]
            span = max((prior["date"].max() - prior["date"].min()).days / 30.44, 1) if len(prior) else 1
            before = float(prior["amount"].sum()) / span          # average 30-day turnover before the gap
            dorm.append({**g, "turnover_next_30d": float(after), "avg_30d_turnover_before": before,
                         "burst": bool(after > 2 * max(before, 1))})
    rep["dormancy"] = dorm

    # ---------------- red flags
    flags = []
    def flag(sev, code, title, detail, module):
        flags.append({"severity": sev, "code": code, "title": title, "detail": detail, "module": module})
    I, K, P = rep["integrity"], rep["kpis"], rep["pass_through"]
    if I.get("balance_breaks"):
        flag("serious", "TAMPER", "Running balance does not reconcile",
             f"{I['balance_breaks']} rows where previous balance + credit − debit ≠ balance shown. "
             "Possible edited or incomplete statement — verify with the bank copy.", "integrity")
    if abs(I["reconcile"]["difference"]) > 1 and I.get("balance_checked"):
        flag("warning", "RECON", "Opening + credits − debits ≠ closing",
             f"Difference ₹{I['reconcile']['difference']:,.2f}.", "integrity")
    if I["duplicate_rows"]:
        flag("info", "DUP", "Duplicate rows", f"{I['duplicate_rows']} rows repeat exactly.", "integrity")
    w1 = P["exit_within_1d_share"]
    if total_cr >= 100000 and w1 >= 0.7:
        flag("critical", "PASS", "Pass-through account behaviour",
             f"{w1:.0%} of credited money left within 1 day (latest-money-out-first view).", "pass_through")
    elif total_cr >= 100000 and w1 >= 0.5:
        flag("serious", "PASS", "High fund velocity", f"{w1:.0%} of credited money left within 1 day.", "pass_through")
    if P["rapid_count"] >= 5:
        flag("serious", "RAPID", "Repeated rapid in-out",
             f"{P['rapid_count']} credits ≥ ₹{rapid_min:,} were ≥80% drawn down again within 1 day "
             f"(₹{P['rapid_value']:,.0f} in total).", "pass_through")
    tb = K.get("turnover_to_balance")
    if tb and tb > 50 and total_cr > 500000:
        flag("serious", "TURN", "Turnover far above balance kept",
             f"Turnover is {tb:,.0f}× the average daily balance (₹{amb:,.0f}).", "activity")
    cc, dc = rep["counterparties"]["concentration"]["credit"], rep["counterparties"]["concentration"]["debit"]
    if cc["parties"] >= 50 and K["median_credit"] < 5000 and dc["top5"] >= 0.6:
        flag("critical", "FANIN", "Many small payers, few big payees",
             f"{cc['parties']} payers (median credit ₹{K['median_credit']:,.0f}) while top-5 payees take "
             f"{dc['top5']:.0%} of debits — collection / mule pattern.", "concentration")
    elif cc["parties"] >= 100:
        flag("info", "MANYPAYERS", "Very many distinct payers", f"{cc['parties']} payers in the period.", "concentration")
    top_payer = rep["counterparties"]["top_credit"][0]["key"] if rep["counterparties"]["top_credit"] else None
    salary_keys = {r.get("key") for r in rep["financial"]["salary"]} if "financial" in rep else set()
    if cc["top1"] >= 0.5 and total_cr > 0 and top_payer not in salary_keys:
        flag("warning", "CONC", "One payer dominates credits", f"Top payer = {cc['top1']:.0%} of credits.", "concentration")
    hi_risk = [c for c in rep["risk_keywords"]["categories"]
               if kw["meta"]["risk_weights"].get(c["category"], 1) >= 3]
    for c in hi_risk:
        flag("serious", "RISKKW", f"{c['category']} activity",
             f"{c['count']} transactions, ₹{c['value']:,.0f} (keywords: {', '.join(c['keywords'][:6])}).", "risk_keywords")
    for c in rep["risk_keywords"]["categories"]:
        if kw["meta"]["risk_weights"].get(c["category"], 1) == 2:
            flag("warning", "RISKKW", f"{c['category']} in narrations",
                 f"{c['count']} transactions, ₹{c['value']:,.0f} ({', '.join(c['keywords'][:6])}).", "risk_keywords")
    N = rep["narration"]
    if N["upi_count"] >= 20 and N["machine_remark_share"] >= 0.2:
        flag("warning", "CODES", "Machine-generated UPI remarks",
             f"{N['machine_remark_share']:.0%} of UPI transactions carry code-like remarks (e.g. gateway / gaming references).",
             "narration")
    S = rep["structuring"]
    b0 = S["bands"][0]["count"]
    if b0 >= 3:
        flag("serious", "STRUCT", "Cash deposits just under ₹50,000", f"{b0} deposits between ₹45,000 and ₹49,999.", "structuring")
    if S["split_cash_days"]:
        flag("warning", "SPLIT", "Split cash deposits", f"{len(S['split_cash_days'])} days with several sub-₹50,000 cash "
             "deposits adding to ₹50,000+.", "structuring")
    if any(m["just_below_ctr"] for m in S["cash_by_month"]):
        flag("serious", "CTR-", "Monthly cash just below ₹10 lakh",
             ", ".join(m["month"] for m in S["cash_by_month"] if m["just_below_ctr"]), "structuring")
    if any(m["ctr_level"] for m in S["cash_by_month"]):
        flag("info", "CTR", "Cash ≥ ₹10 lakh in a month (CTR level)",
             ", ".join(m["month"] for m in S["cash_by_month"] if m["ctr_level"]), "structuring")
    B = rep["benford"]
    if B.get("reliable") and B["verdict"] == "Nonconformity":
        flag("warning", "BENFORD", "Amounts do not follow Benford's law",
             f"MAD {B['mad']:.4f} (> 0.015) on {B['n']} amounts; digits "
             + ", ".join(str(r["digit"]) for r in B["rows"] if r["significant"]) + " deviate.", "benford")
    rd = rep["round_amounts"][1]
    if rd["n"] >= 30 and rd["round_1000_of_large"] >= 0.6:
        flag("info", "ROUND", "Mostly round-figure debits", f"{rd['round_1000_of_large']:.0%} of debits ≥ ₹1,000 are "
             "multiples of ₹1,000.", "benford")
    if rep["night_share"] is not None and rep["night_share"] >= 0.2:
        flag("warning", "NIGHT", "Night-time activity", f"{rep['night_share']:.0%} of transactions between 23:00 and 05:00.", "time")
    for d in dorm:
        if not d["burst"]:
            flag("info", "DORMANT", "Dormant period", f"No transactions for {d['days']} days until {d['to']}.", "activity")
        if d["burst"]:
            flag("serious", "DORMANT", "Dormant account suddenly active",
                 f"{d['days']} days quiet until {d['to']}, then ₹{d['turnover_next_30d']:,.0f} moved in 30 days.", "activity")
    F = rep["financial"]
    if F["bounces"] >= 3:
        flag("warning", "BOUNCE", "Cheque / mandate bounces", f"{F['bounces']} bounce-related entries.", "financial")
    if total_cr > 0 and F["cash_deposit_share"] >= 0.4:
        flag("warning", "CASHIN", "Cash-heavy credits", f"{F['cash_deposit_share']:.0%} of credits are cash deposits.", "financial")
    if total_dr > 0 and F["cash_withdrawal_share"] >= 0.5:
        flag("warning", "CASHOUT", "Cash-heavy debits", f"{F['cash_withdrawal_share']:.0%} of debits are cash / ATM.", "financial")
    big2way = [c for c in cps if c["two_way"] and min(c["cr_sum"], c["dr_sum"]) >= 100000 and not c["self"]]
    if big2way:
        flag("warning", "ROUNDTRIP", "Money going back and forth with the same parties",
             f"{len(big2way)} parties both paid and received ≥ ₹1 lakh (e.g. {big2way[0]['name']}).", "relationships")
    if rep["sync"]["value_correlation"] and rep["sync"]["value_correlation"] >= 0.8 and w1 >= 0.5:
        flag("info", "SYNC", "Daily credits and debits move together",
             f"Daily value correlation {rep['sync']['value_correlation']:.2f}.", "sync")

    score = min(100, sum(SEV_POINTS[f["severity"]] for f in flags))
    level = "HIGH" if score >= 60 else "MEDIUM" if score >= 30 else "LOW"
    order = {"critical": 0, "serious": 1, "warning": 2, "info": 3}
    rep["flags"] = sorted(flags, key=lambda f: order[f["severity"]])
    rep["risk"] = {"score": score, "level": level,
                   "counts": {s: sum(f["severity"] == s for f in flags) for s in order}}

    # ---------------- transactions for the explorer
    tx = df.assign(row=np.arange(1, len(df) + 1))
    cols = ["row", "date", "narration", "ref", "channel", "direction", "debit", "credit", "balance", "cp_name", "vpa",
            "upi_app", "upi_remark", "cp_bank", "hour", "is_reversal", "is_bounce", "is_self", "is_merchant",
            "remark_machine", "risk_kw", "rapid_in_out", "near_threshold", "cp_key",
            "biz_kws", "risk_kws", "accounts_in_narration"]
    rep["transactions"] = to_py(tx[cols])
    rep["has_hour"] = bool(has_hour)
    return to_py(rep), df
