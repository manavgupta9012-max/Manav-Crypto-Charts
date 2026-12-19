import hashlib
import hmac
import json
import os
import secrets
import string
import time
import urllib.parse
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

BOT_TOKEN = os.environ["BOT_TOKEN"].strip()
OWNER_ID = int(os.environ["OWNER_ID"].strip())
API_SECRET = os.environ.get("API_SECRET", "").strip()  # Shared secret with userbot .genpass

# Your payment details (edit addresses as needed)
PAYMENT_DETAILS = {
    "upi": {"label": "UPI (INR)", "network": "Instant UPI", "address": "manav181@fam"},
    "bep20": {"label": "BEP20 (USDT/BNB)", "network": "BNB Smart Chain", "address": "0x07CB71Fe8A958782D273fdFcdC97328EC8DbC7cd"},
    "cwallet": {"label": "Cwallet ID", "network": "Zero-Fee Transfer", "address": os.environ.get("MY_CWALLET_ID", "YOUR_CWALLET_ID")},
    "trc20": {"label": "TRC20 (USDT)", "network": "Tron Network", "address": os.environ.get("MY_TRC20", "ADD_TRC20_ADDRESS")},
    "ton": {"label": "TON", "network": "The Open Network", "address": os.environ.get("MY_TON", "ADD_TON_ADDRESS")},
}

# Active one-time passes: {code: {"expires_at": float, "used_by": set}}
_otp_store: dict[str, dict] = {}

app = FastAPI(title="Manav Crypto & Pay Mini App")
BASE_DIR = Path(__file__).parent


def verify_telegram_init_data(init_data: str) -> dict | None:
    """Cryptographically verifies Telegram WebApp initData and returns the user dict."""
    if not init_data:
        return None
    try:
        parsed = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop("hash", None)
        if not received_hash:
            return None
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        computed_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(computed_hash, received_hash):
            return None
        user_json = parsed.get("user")
        return json.loads(user_json) if user_json else None
    except Exception:
        return None


def prune_expired_otps():
    now = time.time()
    expired = [code for code, info in _otp_store.items() if now > info["expires_at"]]
    for code in expired:
        _otp_store.pop(code, None)


def generate_random_pass(length: int = 8) -> str:
    """Cryptographically random, unambiguous alphanumeric one-time code."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # omits 0/O/1/I for clean reading
    return "".join(secrets.choice(alphabet) for _ in range(length))


class PassVerifyReq(BaseModel):
    code: str


@app.get("/", response_class=HTMLResponse)
def serve_mini_app():
    return (BASE_DIR / "index.html").read_text(encoding="utf-8")


@app.post("/api/genpass")
def create_one_time_pass(x_api_secret: str = Header(default="")):
    """Called by your userbot's .genpass command in Saved Messages."""
    if not API_SECRET or not hmac.compare_digest(x_api_secret, API_SECRET):
        raise HTTPException(status_code=403, detail="Unauthorized")
    prune_expired_otps()
    code = generate_random_pass(8)
    expires_at = time.time() + 600  # exactly 10 minutes
    _otp_store[code] = {"expires_at": expires_at}
    return {"code": code, "expires_in_secs": 600, "scope": "payment_details"}


@app.post("/api/killpass")
def revoke_all_passes(x_api_secret: str = Header(default="")):
    if not API_SECRET or not hmac.compare_digest(x_api_secret, API_SECRET):
        raise HTTPException(status_code=403, detail="Unauthorized")
    count = len(_otp_store)
    _otp_store.clear()
    return {"revoked": count}


@app.get("/api/me")
def check_access(x_tg_init_data: str = Header(default="")):
    user = verify_telegram_init_data(x_tg_init_data)
    is_owner = bool(user and int(user.get("id", 0)) == OWNER_ID)
    return {
        "authenticated": bool(user),
        "is_owner": is_owner,
        "first_name": user.get("first_name", "Guest") if user else "Guest",
        "payments": PAYMENT_DETAILS if is_owner else None,
    }


@app.post("/api/unlock-payments")
def unlock_payments(body: PassVerifyReq, x_tg_init_data: str = Header(default="")):
    user = verify_telegram_init_data(x_tg_init_data)
    if user and int(user.get("id", 0)) == OWNER_ID:
        return {"ok": True, "is_owner": True, "payments": PAYMENT_DETAILS}

    prune_expired_otps()
    code = body.code.strip().upper()
    info = _otp_store.get(code)
    if not info:
        raise HTTPException(status_code=401, detail="Invalid or expired pass")

    remaining = max(0, int(info["expires_at"] - time.time()))
    return {"ok": True, "is_owner": False, "expires_in_secs": remaining, "payments": PAYMENT_DETAILS}