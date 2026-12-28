import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.request
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

API_SECRET = os.environ.get("API_SECRET", "").strip()
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
MINI_APP_URL = os.environ.get("MINI_APP_URL", "https://manav-crypto-charts-3de6.onrender.com").rstrip("/")
DATA_FILE = Path(__file__).parent / "private_vault_data.json"

app = FastAPI(title="Manav Market & Private Vault")
BASE_DIR = Path(__file__).parent

# In-memory 24-hour password (resettable anytime from Saved Messages via .password)
_daily_pass = {"code": None, "expires_at": 0.0}

SYMBOL_MAP = {
    "btc": "bitcoin", "eth": "ethereum", "sol": "solana", "bnb": "binancecoin",
    "xrp": "ripple", "ton": "the-open-network", "doge": "dogecoin", "ada": "cardano",
    "avax": "avalanche-2", "dot": "polkadot", "link": "chainlink", "trx": "tron",
    "sui": "sui", "pepe": "pepe", "ltc": "litecoin", "near": "near",
}


# ---------------------------------------------------------------------------
# Vault Storage & Security Helpers
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Telegram Bot & Live Price Helpers
# ---------------------------------------------------------------------------
def _fetch_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "ManavTerminalBot/1.0"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def _fmt_px(val: float) -> str:
    if val >= 1000:
        return f"{val:,.2f}"
    if val >= 1:
        return f"{val:,.4f}"
    return f"{val:,.6f}"


def tg_api_sync(method: str, payload: dict):
    if not BOT_TOKEN:
        return None
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(f"[tg_api error] {method}: {e}")
        return None


def handle_bot_command(chat_id: int, text: str):
    parts = (text or "").strip().split()
    cmd = parts[0].lower().split("@")[0] if parts else ""

    if cmd == "/start":
        tg_api_sync("setChatMenuButton", {
            "chat_id": chat_id,
            "menu_button": {"type": "web_app", "text": "Open App", "web_app": {"url": MINI_APP_URL}},
        })
        tg_api_sync("sendMessage", {
            "chat_id": chat_id,
            "text": (
                "⚡ <b>Manav Market Terminal</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Tap <b>Open App</b> below to launch live charts, watchlist, and your private vault.\n\n"
                "💬 <b>Quick Chat Commands:</b>\n"
                "• <code>/price btc</code> — Live USD &amp; INR price\n"
                "• <code>/top</code> — Top 10 live crypto prices"
            ),
            "parse_mode": "HTML",
            "reply_markup": {
                "inline_keyboard": [[{"text": "🚀 Open Market Terminal", "web_app": {"url": MINI_APP_URL}}]]
            },
        })

    elif cmd in ("/price", "/p"):
        sym = parts[1].lower() if len(parts) > 1 else "btc"
        coin_id = SYMBOL_MAP.get(sym, sym)
        try:
            data = _fetch_json(
                f"https://api.coingecko.com/api/v3/simple/price?ids={coin_id}&vs_currencies=usd,inr&include_24hr_change=true"
            )
            if coin_id not in data:
                search = _fetch_json(f"https://api.coingecko.com/api/v3/search?query={sym}")
                coins = search.get("coins", [])
                if not coins:
                    tg_api_sync("sendMessage", {
                        "chat_id": chat_id,
                        "text": f"⚠️ Coin <code>{sym.upper()}</code> not found.",
                        "parse_mode": "HTML",
                    })
                    return
                coin_id = coins[0]["id"]
                data = _fetch_json(
                    f"https://api.coingecko.com/api/v3/simple/price?ids={coin_id}&vs_currencies=usd,inr&include_24hr_change=true"
                )
            info = data[coin_id]
            usd = float(info["usd"])
            inr = float(info["inr"])
            chg = float(info.get("usd_24h_change") or 0)
            arrow = "🟢 ▲" if chg >= 0 else "🔴 ▼"
            tg_api_sync("sendMessage", {
                "chat_id": chat_id,
                "text": (
                    f"🪙 <b>{sym.upper()}</b> ({coin_id.replace('-', ' ').title()})\n"
                    f"💵 <b>USD:</b> <code>${_fmt_px(usd)}</code>\n"
                    f"🇮🇳 <b>INR:</b> <code>₹{_fmt_px(inr)}</code>\n"
                    f"{arrow} <b>24h:</b> <code>{chg:+.2f}%</code>"
                ),
                "parse_mode": "HTML",
            })
        except Exception as e:
            tg_api_sync("sendMessage", {
                "chat_id": chat_id,
                "text": f"⚠️ Price fetch failed: <code>{e}</code>",
                "parse_mode": "HTML",
            })

    elif cmd == "/top":
        try:
            coins = _fetch_json(
                "https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=10&page=1"
            )
            lines = ["🏆 <b>Top 10 Cryptocurrencies (Live)</b>", "━━━━━━━━━━━━━━━━━━━━"]
            for i, c in enumerate(coins, 1):
                sym = c["symbol"].upper()
                px = _fmt_px(float(c["current_price"] or 0))
                chg = float(c.get("price_change_percentage_24h") or 0)
                dot = "🟢" if chg >= 0 else "🔴"
                lines.append(f"<code>{i:>2}.</code> {dot} <b>{sym}</b> — <code>${px}</code> (<code>{chg:+.2f}%</code>)")
            tg_api_sync("sendMessage", {
                "chat_id": chat_id,
                "text": "\n".join(lines),
                "parse_mode": "HTML",
            })
        except Exception as e:
            tg_api_sync("sendMessage", {
                "chat_id": chat_id,
                "text": f"⚠️ Could not load top coins: <code>{e}</code>",
                "parse_mode": "HTML",
            })

    elif cmd == "/vault":
        tg_api_sync("sendMessage", {
            "chat_id": chat_id,
            "text": "🔐 Tap below to open your <b>Private Capital &amp; Planner Vault</b>:",
            "parse_mode": "HTML",
            "reply_markup": {
                "inline_keyboard": [[{"text": "🔐 Open Private Vault", "web_app": {"url": MINI_APP_URL}}]]
            },
        })


# ---------------------------------------------------------------------------
# Request Models
# ---------------------------------------------------------------------------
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


class AdjustBalanceReq(BaseModel):
    wallet: str  # "cwallet" or "honeygain"
    delta: float


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def serve_terminal():
    return (BASE_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/webhook")
async def telegram_webhook(request: Request):
    try:
        update = await request.json()
        msg = update.get("message") or update.get("edited_message")
        if msg:
            chat_id = msg.get("chat", {}).get("id")
            text = msg.get("text", "")
            if chat_id and text.startswith("/"):
                handle_bot_command(chat_id, text)
    except Exception as e:
        print(f"[webhook error]: {e}")
    return {"ok": True}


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
