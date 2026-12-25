import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

API_SECRET = os.environ.get("API_SECRET", "").strip()
DATA_FILE = Path(__file__).parent / "private_vault_data.json"

app = FastAPI(title="Manav Market & Private Vault")
BASE_DIR = Path(__file__).parent

# In-memory 24-hour password (resettable anytime from Saved Messages via .password)
_daily_pass = {"code": None, "expires_at": 0.0}


def load_vault_data():
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "cwallet_savings": 0.0,
        "tangem_honeygain": 0.0,
        "sites": [],  # {id, name, invested, received, daily_pct, status: "active"|"closed"}
    }


def save_vault_data(data):
    DATA_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def generate_24h_pass(length: int = 8) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def verify_secret(x_api_secret: str):
    if not API_SECRET or not hmac.compare_digest(x_api_secret, API_SECRET):
        raise HTTPException(status_code=403, detail="Unauthorized")


def verify_session_pass(x_vault_pass: str):
    if not _daily_pass["code"] or time.time() > _daily_pass["expires_at"]:
        raise HTTPException(status_code=401, detail="Password expired. Run .password in Saved Messages.")
    if not hmac.compare_digest(x_vault_pass.strip().upper(), _daily_pass["code"]):
        raise HTTPException(status_code=401, detail="Invalid password")


class UnlockReq(BaseModel):
    password: str


class BalancesReq(BaseModel):
    cwallet_savings: float
    tangem_honeygain: float


class SiteReq(BaseModel):
    name: str
    invested: float
    received: float = 0.0
    daily_pct: float = 0.0
    status: str = "active"


class SiteUpdateReq(BaseModel):
    received_add: float = 0.0
    status: str | None = None


@app.get("/", response_class=HTMLResponse)
def serve_terminal():
    return (BASE_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/gen-daily-pass")
def gen_daily_pass(x_api_secret: str = Header(default="")):
    verify_secret(x_api_secret)
    code = generate_24h_pass(8)
    _daily_pass["code"] = code
    _daily_pass["expires_at"] = time.time() + 86400  # 24 hours
    return {"code": code, "expires_in_hours": 24}


@app.post("/api/vault/unlock")
def unlock_vault(body: UnlockReq):
    verify_session_pass(body.password)
    rem = max(0, int(_daily_pass["expires_at"] - time.time()))
    return {"ok": True, "expires_in_secs": rem, "data": load_vault_data()}


@app.get("/api/vault/data")
def get_vault_data(x_vault_pass: str = Header(default="")):
    verify_session_pass(x_vault_pass)
    return load_vault_data()


@app.post("/api/vault/balances")
def update_balances(body: BalancesReq, x_vault_pass: str = Header(default="")):
    verify_session_pass(x_vault_pass)
    d = load_vault_data()
    d["cwallet_savings"] = round(body.cwallet_savings, 2)
    d["tangem_honeygain"] = round(body.tangem_honeygain, 2)
    save_vault_data(d)
    return d


@app.post("/api/vault/site")
def add_site(body: SiteReq, x_vault_pass: str = Header(default="")):
    verify_session_pass(x_vault_pass)
    d = load_vault_data()
    nid = max([s["id"] for s in d["sites"]], default=0) + 1
    d["sites"].append({
        "id": nid,
        "name": body.name.strip(),
        "invested": round(body.invested, 2),
        "received": round(body.received, 2),
        "daily_pct": round(body.daily_pct, 2),
        "status": body.status,
    })
    save_vault_data(d)
    return d

class AdjustBalanceReq(BaseModel):
    wallet: str  # "cwallet" or "honeygain"
    delta: float


@app.get("/api/vault/summary")
def get_vault_summary(x_api_secret: str = Header(default="")):
    verify_secret(x_api_secret)
    d = load_vault_data()
    return {
        "cwallet_savings": round(float(d.get("cwallet_savings", 0.0)), 2),
        "tangem_honeygain": round(float(d.get("tangem_honeygain", 0.0)), 2),
    }


@app.post("/api/vault/adjust")
def adjust_vault_balance(body: AdjustBalanceReq, x_api_secret: str = Header(default="")):
    verify_secret(x_api_secret)
    d = load_vault_data()
    if body.wallet == "cwallet":
        d["cwallet_savings"] = round(float(d.get("cwallet_savings", 0.0)) + body.delta, 2)
    elif body.wallet == "honeygain":
        d["tangem_honeygain"] = round(float(d.get("tangem_honeygain", 0.0)) + body.delta, 2)
    save_vault_data(d)
    return {
        "cwallet_savings": d["cwallet_savings"],
        "tangem_honeygain": d["tangem_honeygain"],
    }


@app.patch("/api/vault/site/{site_id}")
def update_site(site_id: int, body: SiteUpdateReq, x_vault_pass: str = Header(default="")):
    verify_session_pass(x_vault_pass)
    d = load_vault_data()
    for s in d["sites"]:
        if s["id"] == site_id:
            if body.received_add:
                s["received"] = round(s["received"] + body.received_add, 2)
                # Auto-add investment withdrawal/payout straight into Cwallet Savings
                d["cwallet_savings"] = round(float(d.get("cwallet_savings", 0.0)) + body.received_add, 2)
            if body.status in ("active", "closed"):
                s["status"] = body.status
            break
    save_vault_data(d)
    return d



@app.delete("/api/vault/site/{site_id}")
def delete_site(site_id: int, x_vault_pass: str = Header(default="")):
    verify_session_pass(x_vault_pass)
    d = load_vault_data()
    d["sites"] = [s for s in d["sites"] if s["id"] != site_id]
    save_vault_data(d)
    return d
