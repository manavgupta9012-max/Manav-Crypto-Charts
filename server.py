import asyncio
import base64
import hmac
import json
import os
import secrets
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

API_SECRET = os.environ.get("API_SECRET", "").strip()
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
OWNER_CHAT_ID = os.environ.get("OWNER_CHAT_ID", "").strip()
MINI_APP_URL = os.environ.get("MINI_APP_URL", "https://manav-crypto-charts-3de6.onrender.com").rstrip("/")
DATA_FILE = Path(__file__).parent / "private_vault_data.json"
IST = timezone(timedelta(hours=5, minutes=30))

app = FastAPI(title="Manav Market & Private Vault")
BASE_DIR = Path(__file__).parent

_daily_pass = {"code": None, "expires_at": 0.0}

SYMBOL_MAP = {
    "btc": "bitcoin", "eth": "ethereum", "sol": "solana", "bnb": "binancecoin",
    "xrp": "ripple", "ton": "the-open-network", "doge": "dogecoin", "ada": "cardano",
    "avax": "avalanche-2", "dot": "polkadot", "link": "chainlink", "trx": "tron",
    "sui": "sui", "pepe": "pepe", "ltc": "litecoin", "near": "near",
}


def load_vault_data():
    if DATA_FILE.exists():
        try:
            d = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            d.setdefault("cwallet_savings", 0.0)
            d.setdefault("tangem_honeygain", 0.0)
            d.setdefault("sites", [])
            return d
        except Exception:
            pass
    return {"cwallet_savings": 0.0, "tangem_honeygain": 0.0, "sites": []}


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


# ---------------------------------------------------------------------------
# Background Alarm Watcher (Checks every 30s in IST, up to 3 alarms per site)
# ---------------------------------------------------------------------------
async def site_alarm_watcher():
    while True:
        await asyncio.sleep(30)
        if not BOT_TOKEN or not OWNER_CHAT_ID:
            continue
        try:
            d = load_vault_data()
            now_ist = datetime.now(IST)
            now_hm = now_ist.strftime("%H:%M")
            today_key = now_ist.strftime("%Y-%m-%d")
            today_wd = now_ist.weekday()  # 0=Mon .. 6=Sun
            changed = False

            for s in d.get("sites", []):
                # Migrate legacy single `alarm` dict -> `alarms` list cleanly
                if "alarms" not in s:
                    legacy = s.pop("alarm", None)
                    s["alarms"] = [legacy] if (isinstance(legacy, dict) and legacy.get("enabled")) else []
                    changed = True

                for idx, al in enumerate(s.get("alarms", [])[:3]):
                    if not al or not al.get("enabled"):
                        continue
                    if al.get("last_fired") == today_key or al.get("time_24") != now_hm:
                        continue

                    mode = al.get("mode", "repeat")
                    sched = al.get("schedule", "daily")
                    days = al.get("days", [])
                    interval_days = max(1, int(al.get("interval_days") or 1))
                    last_ts = al.get("last_fired_ts") or 0

                    should_fire = (
                        sched == "daily"
                        or (sched == "days" and today_wd in days)
                        or (sched == "interval" and (time.time() - last_ts) >= (interval_days * 86400 - 300))
                    )
                    if not should_fire:
                        continue

                    note = al.get("note") or "Time to claim your income & check codes!"
                    url = (s.get("url") or "").strip()
                    reply_markup = {"inline_keyboard": [[{"text": f"🚀 Open {s['name']}", "url": url}]]} if url.startswith("http") else None

                    tg_api_sync("sendMessage", {
                        "chat_id": int(OWNER_CHAT_ID),
                        "text": (
                            f"🌸 <b>Ding Dong, Manav!</b> ✨\n"
                            f"╭───────────────────────╮\n"
                            f"  ⏰ <b>Cute Alarm #{idx + 1}</b> • <b>{s['name']}</b>\n"
                            f"╰───────────────────────╯\n"
                            f"💌 <i>“{note}”</i>\n"
                            f"🕒 <code>{now_ist.strftime('%I:%M %p IST')}</code>\n\n"
                            f"🐾 <i>Go grab your reward &amp; tap +Payout in Vault!</i> 💰"
                        ),
                        "parse_mode": "HTML",
                        **({"reply_markup": reply_markup} if reply_markup else {}),
                    })
                    al["last_fired"] = today_key
                    al["last_fired_ts"] = time.time()
                    if mode == "once":
                        al["enabled"] = False
                    changed = True

            if changed:
                save_vault_data(d)
        except Exception as e:
            print(f"[alarm_watcher error]: {e}")


@app.on_event("startup")
async def startup_event():
    asyncio.create_task(site_alarm_watcher())


def handle_bot_command(chat_id: int, text: str):
    parts = (text or "").strip().split()
    cmd = parts[0].lower().split("@")[0] if parts else ""

    if cmd == "/start":
        tg_api_sync("setChatMenuButton", {
            "chat_id": chat_id,
            "menu_button": {"type": "web_app", "text": "⚡ OPEN TERMINAL", "web_app": {"url": MINI_APP_URL}},
        })
        tg_api_sync("sendMessage", {
            "chat_id": chat_id,
            "text": (
                "╔══════════════════════════════╗\n"
                "  ✦ <b>MANAV MARKET TERMINAL</b> ✦\n"
                "  ◈ <i>MAXIMALIST EDITION // V2.5</i>\n"
                "╚══════════════════════════════╝\n\n"
                "┏━━━ 「 <b>LIVE MODULES</b> 」 ━━━\n"
                "┃ ▸ 📊 <b>Charts:</b> Real-time Crypto, Forex &amp; Metals\n"
                "┃ ▸ 🪙 <b>Spot Ticker:</b> <code>/price btc</code> (USD + INR)\n"
                "┃ ▸ 🏆 <b>Leaderboard:</b> <code>/top</code> (Top 10 Live)\n"
                "┃ ▸ 🔐 <b>Private Vault:</b> <code>/vault</code> (Sites + 3 Alarms)\n"
                "┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                "⚡ <i>Tap the button below to launch the full dashboard.</i>"
            ),
            "parse_mode": "HTML",
            "reply_markup": {
                "inline_keyboard": [[{"text": "🚀 LAUNCH MARKET TERMINAL", "web_app": {"url": MINI_APP_URL}}]]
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
                    tg_api_sync("sendMessage", {"chat_id": chat_id, "text": f"⚠️ Ticker <code>{sym.upper()}</code> not found.", "parse_mode": "HTML"})
                    return
                coin_id = coins[0]["id"]
                data = _fetch_json(
                    f"https://api.coingecko.com/api/v3/simple/price?ids={coin_id}&vs_currencies=usd,inr&include_24hr_change=true"
                )
            info = data[coin_id]
            usd, inr = float(info["usd"]), float(info["inr"])
            chg = float(info.get("usd_24h_change") or 0)
            badge = "🟢 ▲ BULLISH" if chg >= 0 else "🔴 ▼ BEARISH"
            tg_api_sync("sendMessage", {
                "chat_id": chat_id,
                "text": (
                    f"╔══════════════════════════════╗\n"
                    f"  ◈ <b>{sym.upper()} // {coin_id.replace('-', ' ').upper()}</b> ◈\n"
                    f"╚══════════════════════════════╝\n"
                    f"💵 <b>USD:</b> <code>${_fmt_px(usd)}</code>\n"
                    f"🇮🇳 <b>INR:</b> <code>₹{_fmt_px(inr)}</code>\n"
                    f"{badge}: <code>{chg:+.2f}%</code>"
                ),
                "parse_mode": "HTML",
            })
        except Exception as e:
            tg_api_sync("sendMessage", {"chat_id": chat_id, "text": f"⚠️ Error: <code>{e}</code>", "parse_mode": "HTML"})

    elif cmd == "/top":
        try:
            coins = _fetch_json("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=10&page=1")
            lines = ["╔══════════════════════════════╗", "  ✦ <b>TOP 10 LEADERBOARD</b> ✦", "╚══════════════════════════════╝"]
            for i, c in enumerate(coins, 1):
                sym = c["symbol"].upper()
                px = _fmt_px(float(c["current_price"] or 0))
                chg = float(c.get("price_change_percentage_24h") or 0)
                dot = "🟢" if chg >= 0 else "🔴"
                lines.append(f"<code>{i:>2}.</code> {dot} <b>{sym:<5}</b> <code>${px}</code> (<code>{chg:+.2f}%</code>)")
            tg_api_sync("sendMessage", {"chat_id": chat_id, "text": "\n".join(lines), "parse_mode": "HTML"})
        except Exception as e:
            tg_api_sync("sendMessage", {"chat_id": chat_id, "text": f"⚠️ Error: <code>{e}</code>", "parse_mode": "HTML"})

    elif cmd == "/vault":
        tg_api_sync("sendMessage", {
            "chat_id": chat_id,
            "text": "🔐 Tap below to open your <b>Encrypted Private Vault</b>:",
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": [[{"text": "🔓 UNLOCK VAULT", "web_app": {"url": MINI_APP_URL}}]]},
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
    url: str = ""


class SiteUpdateReq(BaseModel):
    received_add: float = 0.0
    status: str | None = None
    url: str | None = None
    alarms: list[dict] | None = None


class AdjustBalanceReq(BaseModel):
    wallet: str
    delta: float


class RestoreReq(BaseModel):
    backup_code: str


class CodeAlertReq(BaseModel):
    source: str
    code: str
    message: str = ""
    url: str = ""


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
    _daily_pass["expires_at"] = time.time() + 86400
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
        "url": body.url.strip(),
        "alarms": [],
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
    return {"cwallet_savings": d["cwallet_savings"], "tangem_honeygain": d["tangem_honeygain"]}


@app.patch("/api/vault/site/{site_id}")
def update_site(site_id: int, body: SiteUpdateReq, x_vault_pass: str = Header(default="")):
    verify_session_pass(x_vault_pass)
    d = load_vault_data()
    for s in d["sites"]:
        if s["id"] == site_id:
            if body.received_add:
                s["received"] = round(s["received"] + body.received_add, 2)
                d["cwallet_savings"] = round(float(d.get("cwallet_savings", 0.0)) + body.received_add, 2)
            if body.status in ("active", "closed"):
                s["status"] = body.status
            if body.url is not None:
                s["url"] = body.url.strip()
            if body.alarms is not None:
                s["alarms"] = body.alarms[:3]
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


@app.post("/api/vault/restore")
def restore_vault(body: RestoreReq, x_vault_pass: str = Header(default="")):
    verify_session_pass(x_vault_pass)
    raw = body.backup_code.strip()
    if raw.startswith("MVB1:"):
        raw = raw[5:]
    try:
        decoded = json.loads(base64.b64decode(raw.encode("utf-8")).decode("utf-8"))
        if not isinstance(decoded, dict) or "sites" not in decoded:
            raise ValueError("Invalid vault structure")
        save_vault_data(decoded)
        return decoded
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid backup code: {e}")


@app.post("/api/code-watcher")
def receive_site_code(body: CodeAlertReq, x_api_secret: str = Header(default="")):
    verify_secret(x_api_secret)
    if not BOT_TOKEN or not OWNER_CHAT_ID:
        raise HTTPException(status_code=500, detail="BOT_TOKEN or OWNER_CHAT_ID not configured")
    reply_markup = {"inline_keyboard": [[{"text": f"🚀 Open {body.source}", "url": body.url}]]} if body.url.startswith("http") else None
    snippet = (body.message or "").strip()[:300]
    tg_api_sync("sendMessage", {
        "chat_id": int(OWNER_CHAT_ID),
        "text": (
            f"🎁 <b>FRESH CODE SPOTTED!</b> ✨\n"
            f"╭───────────────────────╮\n"
            f"  💎 <b>Site / Source:</b> {body.source}\n"
            f"  🔑 <b>Code:</b> <code>{body.code}</code>\n"
            f"╰───────────────────────╯\n"
            + (f"📝 <i>{snippet}</i>\n" if snippet else "")
            + f"🕒 <code>{datetime.now(IST).strftime('%I:%M %p IST')}</code>\n"
            f"🐾 <i>Tap the code above to copy fast!</i>"
        ),
        "parse_mode": "HTML",
        **({"reply_markup": reply_markup} if reply_markup else {}),
    })
    return {"ok": True}
