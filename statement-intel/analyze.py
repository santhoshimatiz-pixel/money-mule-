"""
Command line: analyse one statement without the web page.

    python analyze.py STATEMENT [--password PW] [--out FOLDER] [--rapid-min 10000]

Writes  <name>_intel.html  (self-contained dashboard, open in any browser, works offline)
        <name>_intel.xlsx  (all tables + enriched transactions)
        <name>_intel.json  (raw results, for loading into other tools)
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))
from analytics import analyze  # noqa: E402
from exports import to_excel, to_html  # noqa: E402
from parser import parse_statement  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("statement")
    ap.add_argument("--password", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--rapid-min", type=float, default=10000)
    a = ap.parse_args()
    src = Path(a.statement)
    out = Path(a.out) if a.out else src.parent
    out.mkdir(parents=True, exist_ok=True)
    parsed = parse_statement(src.read_bytes(), src.name, a.password)
    rep, df = analyze(parsed, rapid_min=a.rapid_min)
    rep["file_name"] = src.name
    stem = out / (src.stem + "_intel")
    stem.with_suffix(".html").write_text(to_html(rep), encoding="utf-8")
    stem.with_suffix(".xlsx").write_bytes(to_excel(rep, df))
    stem.with_suffix(".json").write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    m, r = rep["meta"], rep["risk"]
    print(f"{m.get('account_holder', '?')} | {m.get('account_number', '?')} | {m.get('bank', '?')}")
    print(f"{rep['kpis']['transactions']} transactions | risk {r['score']} {r['level']}")
    for f in rep["flags"]:
        print(f"  [{f['severity']:8}] {f['title']}: {f['detail']}")
    print(f"Written: {stem}.html / .xlsx / .json")


if __name__ == "__main__":
    main()
