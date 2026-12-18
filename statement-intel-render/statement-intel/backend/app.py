"""
Statement Intelligence - local web server.

    python app.py            -> http://127.0.0.1:8010

Statements are kept in memory only (last MAX_RESULTS, default 20) and are never
written to disk or sent anywhere.

Hosting (Render etc.), all optional environment variables:
    PORT           port to listen on (Render sets this)
    HOST           bind address (defaults to 0.0.0.0 when PORT is set by a host, else 127.0.0.1)
    APP_PASSWORD   if set, the whole site asks for a login (user APP_USER, default "admin")
    MAX_RESULTS    analysed statements kept in memory for exports (default 20; use 3-5 on 512 MB)
    MAX_UPLOAD_MB  largest accepted upload (default 25)
"""
from __future__ import annotations

import base64
import hmac
import os
import sys
import time
import uuid
from collections import OrderedDict
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analytics import analyze  # noqa: E402
from classify import load_keywords  # noqa: E402
from exports import to_excel, to_html  # noqa: E402
from parser import parse_statement  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"
SAMPLES = ROOT / "sample-data"
SAMPLE_PASSWORDS = {"sample_C_icici_style.pdf": "TEST1234"}

MAX_RESULTS = max(1, int(os.environ.get("MAX_RESULTS", "20")))
MAX_UPLOAD = int(float(os.environ.get("MAX_UPLOAD_MB", "25")) * 1024 * 1024)
APP_USER = os.environ.get("APP_USER", "admin")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")

app = FastAPI(title="Statement Intelligence")
STORE: "OrderedDict[str, tuple]" = OrderedDict()
KW = load_keywords()


@app.middleware("http")
async def guard(request: Request, call_next):
    """Optional login (APP_PASSWORD) + JSON errors instead of plain-text 500s."""
    if APP_PASSWORD and request.url.path != "/healthz":
        ok = False
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("basic "):
            try:
                u, _, pw = base64.b64decode(auth[6:]).decode("utf-8").partition(":")
                ok = hmac.compare_digest(u, APP_USER) and hmac.compare_digest(pw, APP_PASSWORD)
            except Exception:
                ok = False
        if not ok:
            return Response("Login required", status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="Statement Intelligence"'})
    try:
        return await call_next(request)
    except Exception as e:  # noqa: BLE001
        print(f"error on {request.url.path}: {e!r}", flush=True)
        return JSONResponse({"detail": f"Server error: {type(e).__name__}: {e}"}, status_code=500)


@app.get("/healthz")
def healthz():
    return {"ok": True}


def _run(data: bytes, name: str, password: str | None, rapid_min: float):
    t = time.time()
    try:
        parsed = parse_statement(data, name, password or None)
    except ValueError as e:
        raise HTTPException(422, str(e))
    rep, df = analyze(parsed, KW, rapid_min=rapid_min)
    rid = uuid.uuid4().hex[:12]
    rep["id"] = rid
    rep["elapsed_s"] = round(time.time() - t, 2)
    rep["file_name"] = name
    STORE[rid] = (rep, df)
    while len(STORE) > MAX_RESULTS:
        STORE.popitem(last=False)
    return rep


@app.post("/api/analyze")
async def api_analyze(file: UploadFile = File(...), password: str = Form(""), rapid_min: float = Form(10000)):
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f"File too large (limit {MAX_UPLOAD // (1024 * 1024)} MB)")
    if not data:
        raise HTTPException(400, "Empty file")
    return JSONResponse(_run(data, file.filename or "statement", password, rapid_min))


@app.get("/api/samples")
def api_samples():
    return [p.name for p in sorted(SAMPLES.glob("sample_*")) if p.suffix in (".xlsx", ".csv", ".pdf", ".xls")]


@app.post("/api/analyze-sample/{name}")
def api_sample(name: str):
    p = SAMPLES / Path(name).name
    if not p.exists():
        raise HTTPException(404, "No such sample")
    return JSONResponse(_run(p.read_bytes(), p.name, SAMPLE_PASSWORDS.get(p.name), 10000))


def _get(rid):
    if rid not in STORE:
        raise HTTPException(404, "Result expired - analyse the statement again.")
    return STORE[rid]


@app.get("/api/export/{rid}.xlsx")
def api_xlsx(rid: str):
    rep, df = _get(rid)
    fn = (rep["meta"].get("account_number") or "statement").replace("'", "")
    return Response(to_excel(rep, df), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     headers={"Content-Disposition": f'attachment; filename="intel_{fn}.xlsx"'})


@app.get("/api/report/{rid}.html")
def api_html(rid: str):
    rep, _ = _get(rid)
    fn = (rep["meta"].get("account_number") or "statement").replace("'", "")
    return HTMLResponse(to_html(rep), headers={"Content-Disposition": f'attachment; filename="intel_{fn}.html"'})


@app.get("/")
def index():
    return FileResponse(FRONT / "index.html")


app.mount("/", StaticFiles(directory=FRONT), name="static")

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8010"))
    host = os.environ.get("HOST") or ("0.0.0.0" if "PORT" in os.environ else "127.0.0.1")
    print(f"\n  Statement Intelligence running:  http://127.0.0.1:{port}\n  (keep this window open)\n", flush=True)
    uvicorn.run(app, host=host, port=port, log_level="warning", proxy_headers=True, forwarded_allow_ips="*")
