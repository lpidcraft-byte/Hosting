import os
import sys
import json
import base64
import shutil
import subprocess
import time
import re
import logging
import asyncio
import threading
import requests
import html
import platform
from pathlib import Path
from collections import defaultdict
from flask import Flask, request, Response

def ensure_dependencies():
    required = {"pip": "pip", "socks": "PySocks", "telegram": "python-telegram-bot>=21.0",
                "flask": "flask", "requests": "requests", "waitress": "waitress"}
    for mod, pkg in required.items():
        try:
            __import__(mod)
        except ImportError:
            try:
                subprocess.run([sys.executable, "-m", "pip", "install", "--no-cache-dir", "-q", pkg], check=True)
            except Exception:
                pass

ensure_dependencies()

from waitress import serve
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, PreCheckoutQueryHandler
)

# ==================== SABİT AYARLAR (ENV YOK) ====================
MAIN_BOT_TOKEN = "9051418536:AAEiWjLq5wd3Mlds9INPby3-QK3y4QOeSEQ"
BOT_TOKEN = MAIN_BOT_TOKEN
ADMIN_ID = 8913966694

# Sabit URL - env değişkeni kullanılmıyor
PUBLIC_URL = "https://hosting-production-b83acd7e.up.railway.app"
PORT = 8080

# ==================== ZORUNLU KANALLAR ====================
REQUIRED_CHANNELS = [
    {"id": -1003947388912, "link": "https://t.me/+3A7s7kVfaoMxYjM0", "name": "𝙑𝙤𝙞𝙙𝙒𝙖𝙡𝙠𝙚𝙧 𝙏𝙚𝙖𝙢"}
]

MEMBERSHIP_CACHE = {}
MEMBERSHIP_CACHE_TTL = 300

class SensitiveFilter(logging.Filter):
    def filter(self, record):
        try:
            msg = record.getMessage()
            msg = msg.replace(MAIN_BOT_TOKEN, "GIZLENDI")
            msg = re.sub(r'\b(\d{6,12}):[A-Za-z0-9_-]{30,50}\b', r'\1:GIZLENDI', msg)
            record.msg = msg
            record.args = ()
        except Exception:
            pass
        return True

logging.basicConfig(format='%(asctime)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)
logger.addFilter(SensitiveFilter())

# ==================== MOUNT / KALICI VERİ ====================
def resolve_data_dir():
    candidates = [
        Path("/data"), Path("/mnt/data"), Path("/app/data"),
        Path("./data"), Path("/tmp/data"),
    ]
    for p in candidates:
        try:
            p.mkdir(parents=True, exist_ok=True)
            t = p / ".write_test"
            t.write_text("ok"); t.unlink()
            if p == Path("/tmp/data"):
                logger.warning("⚠️ Kalıcı volume bulunamadı, /tmp/data kullanılıyor (geçici!). Volume attach edin.")
            else:
                logger.info(f"✅ Kalıcı veri dizini: {p}")
            return p
        except Exception:
            continue
    fb = Path("/tmp/data"); fb.mkdir(parents=True, exist_ok=True)
    return fb

DATA_DIR = resolve_data_dir()

try:
    _s = os.statvfs(str(DATA_DIR))
    _t = (_s.f_blocks * _s.f_frsize) / (1024**3)
    _f = (_s.f_bavail * _s.f_frsize) / (1024**3)
    logger.info(f"💾 Disk: {DATA_DIR} | Toplam: {_t:.2f} GB | Boş: {_f:.2f} GB")
except Exception:
    pass

STATE_FILE = DATA_DIR / "state.json"
MESSAGE_LOGS_FILE = DATA_DIR / "message_logs.json"
IMPORTANT_LOGS_FILE = DATA_DIR / "important_logs.json"
SECURITY_LOG_FILE = DATA_DIR / "security_logs.json"

PENDING_APPROVALS = {}
BOT_START_TIME = time.time()

MAX_FILE_SIZE = 10 * 1024 * 1024
STANDARD_FILE_LIMIT = 2 * 1024 * 1024
PREMIUM_FILE_LIMIT = 10 * 1024 * 1024
STANDARD_BOT_LIMIT = 2
PREMIUM_BOT_LIMIT = 10
MAX_VIOLATIONS_BEFORE_BAN = 3

AUTO_PIP_MODULES = {
    "requests": "requests", "numpy": "numpy", "pandas": "pandas",
    "telegram": "python-telegram-bot", "flask": "flask", "aiohttp": "aiohttp",
    "bs4": "beautifulsoup4", "lxml": "lxml", "PIL": "pillow",
    "psutil": "psutil", "sqlalchemy": "sqlalchemy", "redis": "redis",
    "pymongo": "pymongo", "openpyxl": "openpyxl", "matplotlib": "matplotlib",
    "scipy": "scipy", "yfinance": "yfinance", "ccxt": "ccxt",
    "cryptography": "cryptography", "Crypto": "pycryptodome",
    "instagrapi": "instagrapi", "tweepy": "tweepy", "discord": "discord.py",
    "yt_dlp": "yt-dlp", "cv2": "opencv-python", "pyrogram": "pyrogram",
    "telethon": "telethon", "aiogram": "aiogram", "fastapi": "fastapi",
    "uvicorn": "uvicorn", "pydantic": "pydantic", "httpx": "httpx",
    "aiofiles": "aiofiles", "yaml": "pyyaml", "dotenv": "python-dotenv",
    "qrcode": "qrcode", "pytz": "pytz", "dateutil": "python-dateutil",
    "colorama": "colorama", "tqdm": "tqdm", "rich": "rich", "loguru": "loguru",
    "schedule": "schedule", "apscheduler": "apscheduler", "websockets": "websockets",
    "cloudscraper": "cloudscraper", "fake_useragent": "fake-useragent",
    "pytube": "pytube", "instaloader": "instaloader", "praw": "praw",
    "wikipedia": "wikipedia", "validators": "validators",
    "phonenumbers": "phonenumbers", "PyPDF2": "PyPDF2", "docx": "python-docx",
    "pptx": "python-pptx", "pydub": "pydub", "pygame": "pygame",
    "pyautogui": "pyautogui", "jinja2": "jinja2", "bcrypt": "bcrypt",
    "jwt": "pyjwt", "gunicorn": "gunicorn", "openai": "openai",
}

MALICIOUS_PATTERNS = [
    (r"\bos\.environ\b", "Ortam değişkenlerine erişim"),
    (r"\bMAIN_BOT_TOKEN\b", "Ana bot token erişimi"),
    (r"\bBOT_TOKEN\b", "Sistem token erişimi"),
    (r"/proc/(?:self|\d+)/environ", "Sunucu ortam dosyası"),
    (r"/proc/(?:self|\d+)/cmdline", "Sunucu komut satırı"),
    (r"/etc/(?:passwd|shadow|hosts)", "Sistem kritik dosyaları"),
    (r"state\.json|message_logs\.json|important_logs\.json", "Bot veri/log dosyaları"),
    (r"\bos\.(?:system|popen|execv|execl|spawn)\b", "Sistem komutu"),
    (r"\bpty\.spawn\b", "Etkileşimli kabuk"),
    (r"\bsocket\.socket\b", "Ham ağ soketi"),
    (r"(?:requests\.post|httpx\.post|urlopen)\s*\(.*(?:environ|token|secret|password)", "Veri sızdırma"),
    (r"\b(?:eval|exec)\s*\(.*(?:environ|socket|open|base64)", "Dinamik tehlikeli kod"),
]

PREMIUM_FORBIDDEN_MODULES = [
    (r"\bimport\s+ctypes\b", "ctypes"),
    (r"\bfrom\s+ctypes\b", "ctypes"),
    (r"\bimport\s+multiprocessing\b", "multiprocessing"),
    (r"\bimport\s+paramiko\b", "paramiko"),
    (r"\bimport\s+scapy\b", "scapy"),
    (r"\bimport\s+impacket\b", "impacket"),
    (r"\bimport\s+pty\b", "pty"),
    (r"\bimport\s+fcntl\b", "fcntl"),
    (r"\bimport\s+winreg\b", "winreg"),
    (r"\bimport\s+pickle\b", "pickle"),
    (r"\bimport\s+marshal\b", "marshal"),
    (r"\bimport\s+dill\b", "dill"),
    (r"\b__import__\s*\(", "dinamik import"),
]

def decode_base64_layers(content, max_depth=3):
    out = []
    seen = set()
    q = [(content, 0)]
    while q:
        cur, depth = q.pop(0)
        if depth >= max_depth:
            continue
        cands = re.findall(r"[A-Za-z0-9+/=]{16,}", cur)
        st = re.sub(r"\s+", "", cur)
        if len(st) >= 16 and re.fullmatch(r"[A-Za-z0-9+/=]+", st):
            cands.append(st)
        for c in cands:
            clean = re.sub(r"\s+", "", c)
            if len(clean) < 16 or clean in seen:
                continue
            seen.add(clean)
            pad = (-len(clean)) % 4
            try:
                raw = base64.b64decode(clean + "=" * pad, validate=False)
                if not raw: continue
                s = raw.decode("utf-8", errors="ignore")
                printable = sum(1 for ch in s if ch.isprintable() or ch in "\r\n\t") / max(len(s), 1)
                if printable > 0.75 and len(s.strip()) >= 6:
                    out.append(s); q.append((s, depth + 1))
            except Exception:
                continue
    return out

def scan_code(code):
    decoded = decode_base64_layers(code, max_depth=3)
    targets = [("Orijinal", code)] + [(f"Base64 #{i}", d) for i, d in enumerate(decoded, 1)]
    findings = []
    for label, t in targets:
        for pat, reason in MALICIOUS_PATTERNS:
            try:
                if re.search(pat, t, flags=re.IGNORECASE | re.MULTILINE):
                    e = f"{reason} [{label}]"
                    if e not in findings: findings.append(e)
            except re.error:
                continue
    return findings, len(decoded) > 0

def scan_forbidden_modules(code):
    w = []
    for pat, reason in PREMIUM_FORBIDDEN_MODULES:
        try:
            if re.search(pat, code, flags=re.IGNORECASE) and reason not in w:
                w.append(reason)
        except re.error:
            continue
    return w

def extract_imports(code):
    imp = set()
    for m in re.finditer(r"^\s*import\s+([A-Za-z_][\w.]*(?:\s*,\s*[A-Za-z_][\w.]*)*)", code, re.MULTILINE):
        for p in m.group(1).split(","):
            mod = p.strip().split(".")[0]
            if mod: imp.add(mod)
    for m in re.finditer(r"^\s*from\s+([A-Za-z_][\w.]*)\s+import", code, re.MULTILINE):
        mod = m.group(1).strip().split(".")[0]
        if mod: imp.add(mod)
    return imp

def auto_install_for_premium(code, user_id, chat_id, context):
    imports = extract_imports(code)
    to_install = []
    STD = ("os","sys","json","re","time","datetime","base64","html","random",
           "string","threading","asyncio","logging","subprocess","shutil",
           "pathlib","collections","typing","functools","itertools","math",
           "hashlib","uuid","copy","tempfile","traceback","urllib","http",
           "email","smtplib","io","csv","sqlite3","unicodedata")
    for mod in imports:
        if mod in AUTO_PIP_MODULES:
            try: __import__(mod)
            except ImportError: to_install.append(AUTO_PIP_MODULES[mod])
        elif mod not in STD:
            to_install.append(mod)
    ok, fail = [], []
    for pkg in set(to_install):
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--no-cache-dir", "-q", pkg],
                               capture_output=True, timeout=120)
            (ok if r.returncode == 0 else fail).append(pkg)
        except Exception:
            fail.append(pkg)
    try:
        if ok:
            asyncio.run_coroutine_threadsafe(
                context.bot.send_message(chat_id, f"📦 Yüklendi: <code>{', '.join(ok)}</code>", parse_mode="HTML"), bot_loop)
        if fail:
            asyncio.run_coroutine_threadsafe(
                context.bot.send_message(chat_id, f"⚠ Yüklenemedi: <code>{', '.join(fail)}</code>", parse_mode="HTML"), bot_loop)
    except Exception:
        pass

def load_state():
    default = {"users": {}, "premium": {}, "banned": [], "maintenance": False,
               "active_bots": {}, "violations": {}}
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            for k, v in default.items():
                data.setdefault(k, v)
            return data
        except Exception:
            pass
    return default

def save_state():
    try:
        STATE_FILE.write_text(json.dumps(global_state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass

global_state = load_state()
running_procs = {}
application = Application.builder().token(BOT_TOKEN).updater(None).build()
bot_loop = asyncio.new_event_loop()
flask_app = Flask(__name__)

# ==================== YARDIMCI FONKSİYONLAR ====================

def premium_button(text, callback_data=None, url=None):
    if url:
        return InlineKeyboardButton(text=text, url=url)
    return InlineKeyboardButton(text=text, callback_data=callback_data or "noop")

def parse_entities(text):
    return []

def mask_token(text):
    if not text: return ""
    text = text.replace(MAIN_BOT_TOKEN, "GIZLENDI")
    text = re.sub(r'\b(\d{6,12}):[A-Za-z0-9_-]{30,50}\b', r'\1:GIZLENDI', text)
    return text

def is_premium(uid): return global_state["premium"].get(str(uid), 0) > time.time()
def is_banned(uid): return str(uid) in global_state.get("banned", [])
def is_owner(uid):
    try: return int(uid) == int(ADMIN_ID)
    except Exception: return False

def owns_bot(user_id, pk):
    if is_owner(user_id): return True
    info = running_procs.get(pk) or global_state.get("active_bots", {}).get(pk)
    if not info: return False
    return str(info.get("user_id", "")) == str(user_id)

def format_uptime(started_ts):
    sec = max(0, int(time.time() - started_ts))
    d, s = divmod(sec, 60)
    h, d = divmod(d, 60)
    g, h = divmod(h, 24)
    if g > 0: return f"{g}g {h}s"
    if h > 0: return f"{h}s {d}d"
    return f"{d}d {s}sn"

def log_user_message(user, text):
    if not user or not text: return
    try:
        logs = []
        if MESSAGE_LOGS_FILE.exists():
            logs = json.loads(MESSAGE_LOGS_FILE.read_text(encoding="utf-8"))
        logs.append({"time": time.strftime("%d.%m.%Y %H:%M:%S"), "id": user.id,
                     "name": user.first_name or "", "username": user.username or "yok",
                     "text": mask_token(text)})
        MESSAGE_LOGS_FILE.write_text(json.dumps(logs[-500:], ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception: pass

def log_security(data):
    try:
        logs = []
        if SECURITY_LOG_FILE.exists():
            logs = json.loads(SECURITY_LOG_FILE.read_text(encoding="utf-8"))
        logs.append({"time": time.strftime("%d.%m.%Y %H:%M:%S"), **data})
        SECURITY_LOG_FILE.write_text(json.dumps(logs[-300:], ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception: pass

def health_check():
    while True:
        try:
            for pk, info in list(running_procs.items()):
                if info["proc"].poll() is not None:
                    restart_bot_process(pk)
        except Exception: pass
        time.sleep(60)

threading.Thread(target=health_check, daemon=True).start()

# ==================== ÜYELİK ====================
async def check_membership(user_id, use_cache=True):
    uid = str(user_id)
    now = time.time()
    if is_owner(user_id):
        MEMBERSHIP_CACHE[uid] = {"ok": True, "ts": now}
        return True
    if use_cache:
        c = MEMBERSHIP_CACHE.get(uid)
        if c and (now - c["ts"]) < MEMBERSHIP_CACHE_TTL:
            return c["ok"]
    async def _one(ch):
        try:
            m = await asyncio.wait_for(
                application.bot.get_chat_member(chat_id=ch["id"], user_id=user_id),
                timeout=8)
            return m.status in ("member", "administrator", "creator")
        except Exception:
            return True
    try:
        results = await asyncio.gather(*[_one(ch) for ch in REQUIRED_CHANNELS])
        ok = all(results)
    except Exception:
        ok = False
    MEMBERSHIP_CACHE[uid] = {"ok": ok, "ts": now}
    return ok

def invalidate_membership_cache(uid=None):
    if uid is None: MEMBERSHIP_CACHE.clear()
    else: MEMBERSHIP_CACHE.pop(str(uid), None)

# ==================== WEBHOOK (SABİT URL) ====================
def get_webhook_url():
    return f"{PUBLIC_URL}/webhook/{MAIN_BOT_TOKEN}"

def force_delete_webhook():
    try:
        requests.post(f"https://api.telegram.org/bot{MAIN_BOT_TOKEN}/deleteWebhook",
                      json={"drop_pending_updates": True}, timeout=10)
    except Exception: pass

def setup_webhook():
    target = get_webhook_url()
    try:
        info = requests.get(f"https://api.telegram.org/bot{MAIN_BOT_TOKEN}/getWebhookInfo", timeout=10).json()
        cur = info.get("result", {}).get("url", "")
        if cur == target:
            logger.info(f"✅ Webhook zaten doğru: {target}")
            return True
    except Exception: pass
    try:
        force_delete_webhook()
        time.sleep(1)
        res = requests.post(
            f"https://api.telegram.org/bot{MAIN_BOT_TOKEN}/setWebhook",
            json={"url": target, "drop_pending_updates": True,
                  "max_connections": 40,
                  "allowed_updates": ["message", "callback_query", "pre_checkout_query"]},
            timeout=15).json()
        if res.get("ok"):
            logger.info(f"✅ Webhook kuruldu: {target}")
            return True
        else:
            logger.error(f"❌ Webhook hatası: {res}")
    except Exception as e:
        logger.error(f"Webhook exception: {e}")
    return False

def webhook_watchdog():
    while True:
        try:
            target = get_webhook_url()
            info = requests.get(f"https://api.telegram.org/bot{MAIN_BOT_TOKEN}/getWebhookInfo", timeout=10).json()
            if info.get("ok") and info.get("result", {}).get("url", "") != target:
                setup_webhook()
        except Exception: pass
        time.sleep(300)

threading.Thread(target=webhook_watchdog, daemon=True).start()

@flask_app.route("/", methods=["GET"])
def health():
    return "OK", 200

@flask_app.route(f"/webhook/{BOT_TOKEN}", methods=["POST"])
def webhook():
    try:
        req = request.get_json(force=True)
        upd = Update.de_json(req, application.bot)
        if upd:
            asyncio.run_coroutine_threadsafe(application.update_queue.put(upd), bot_loop)
        return Response("OK", status=200)
    except Exception as e:
        logger.error(f"Webhook exception: {e}")
        return Response("OK", status=200)

# ==================== BOT PROCESS ====================
def start_bot_process(user_id, bot_token, code_content, bot_name="Bot", username="yok",
                       file_name="bot.py", u_name="", proc_key=None):
    uid = str(user_id)
    if not proc_key:
        proc_key = f"{uid}_{int(time.time() * 1000)}"
    bot_dir = DATA_DIR / "user_bots" / uid / proc_key
    bot_dir.mkdir(parents=True, exist_ok=True)
    script = bot_dir / f"bot_{proc_key}.py"
    log_path = bot_dir / f"log_{proc_key}.txt"
    safe = code_content.replace(MAIN_BOT_TOKEN, "9000000000:AABBBCCDDEEFFGGHHIIJJKKLMMNNOOPPQQRR")
    script.write_text(safe, encoding="utf-8")
    if bot_token and bot_token != "Bulunamadı":
        try: requests.post(f"https://api.telegram.org/bot{bot_token}/deleteWebhook",
                           json={"drop_pending_updates": False}, timeout=6)
        except Exception: pass
    log_file = open(log_path, "a", encoding="utf-8")
    env = {**os.environ, "BOT_TOKEN": bot_token}
    proc = subprocess.Popen([sys.executable, str(script)], stdout=log_file,
                             stderr=subprocess.STDOUT, cwd=str(bot_dir), env=env)
    running_procs[proc_key] = {"proc": proc, "log_path": str(log_path), "token": bot_token,
                                "started": time.time(), "user_id": uid, "user_fullname": u_name,
                                "name": bot_name, "username": username, "file_name": file_name,
                                "script_path": str(script), "code": code_content}
    global_state["active_bots"][proc_key] = {"user_id": uid, "user_fullname": u_name,
                                               "token": bot_token, "name": bot_name,
                                               "username": username, "file_name": file_name,
                                               "code": code_content, "log_path": str(log_path)}
    save_state()
    return proc_key

def stop_bot_process(proc_key, remove_state=True):
    if proc_key in running_procs:
        p = running_procs[proc_key]["proc"]
        if p.poll() is None:
            p.terminate()
            try: p.wait(timeout=5)
            except Exception: p.kill()
        del running_procs[proc_key]
        if remove_state and proc_key in global_state["active_bots"]:
            del global_state["active_bots"][proc_key]
            save_state()
        return True
    return False

def restart_bot_process(proc_key):
    info = running_procs.get(proc_key) or global_state.get("active_bots", {}).get(proc_key)
    if not info: return None
    code = info.get("code")
    if not code and info.get("script_path") and os.path.exists(info["script_path"]):
        code = Path(info["script_path"]).read_text(encoding="utf-8", errors="ignore")
    if not code: return None
    stop_bot_process(proc_key, remove_state=False)
    return start_bot_process(info["user_id"], info["token"], code,
                              info.get("name", "Bot"), info.get("username", "yok"),
                              info.get("file_name", "bot.py"), info.get("user_fullname", ""),
                              proc_key=proc_key)

def get_user_bot_count(uid):
    return len([k for k in running_procs if k.startswith(str(uid) + "_")])

def get_user_bot_limit(uid):
    return PREMIUM_BOT_LIMIT if is_premium(uid) else STANDARD_BOT_LIMIT

# ==================== MENÜLER ====================
async def send_join_message(update, context):
    kb = [[premium_button(f"📢 {ch['name']}", url=ch["link"])] for ch in REQUIRED_CHANNELS]
    kb.append([premium_button("✅ Kontrol Et", "check_join")])
    text = "⚠ <b>Zorunlu Kanal Üyeliği</b>\n\nKanala katılın ve <b>Kontrol Et</b>'e basın."
    if update.callback_query:
        try: await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        except Exception: pass
    else:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")

async def check_join_callback(update, context):
    q = update.callback_query
    await q.answer("Kontrol ediliyor...")
    invalidate_membership_cache(q.from_user.id)
    if await check_membership(q.from_user.id, use_cache=False):
        await show_main_menu(update, context)
    else:
        await q.answer("⚠ Lütfen kanala katılın.", show_alert=True)

async def show_main_menu(update, context):
    user = update.effective_user
    if is_banned(user.id):
        t = "❌ <b>Hesabınız yasaklandı.</b>"
        if update.message: await update.message.reply_text(t, parse_mode="HTML")
        elif update.callback_query:
            try: await update.callback_query.edit_message_text(t, parse_mode="HTML")
            except Exception: pass
        return
    if global_state.get("maintenance") and user.id != ADMIN_ID:
        t = "⚠ <b>Bot bakım modunda.</b>"
        if update.message: await update.message.reply_text(t, parse_mode="HTML")
        elif update.callback_query:
            try: await update.callback_query.edit_message_text(t, parse_mode="HTML")
            except Exception: pass
        return
    uid = str(user.id)
    global_state["users"][uid] = {"username": user.username or "", "first_name": user.first_name or ""}
    save_state()
    kb = []
    if user.id == ADMIN_ID:
        kb.append([premium_button("👮‍♀ Admin Paneli", "admin_panel")])
    kb.append([premium_button("🤖 Botlarım", "my_bots")])
    kb.append([premium_button("💎 Premium Özellikleri", "premium_features")])
    kb.append([premium_button("🛒 Premium Al", "buy_premium")])
    kb.append([premium_button("📦 Pip Yükleyici", "pip_menu")])
    kb.append([premium_button("❓ Yardım", "help_menu")])
    prem = "💎 Premium" if is_premium(uid) else "👤 Standart"
    bc = get_user_bot_count(user.id)
    bl = get_user_bot_limit(user.id)
    text = (
        f"👋 Merhaba <b>{html.escape(user.first_name or 'Kullanıcı')}</b>,\n\n"
        f"📊 Durum: {prem}\n"
        f"🤖 Bot: {bc}/{bl}\n"
        f"🆔 ID: <code>{user.id}</code>\n\n"
        f"📄 Bot dosyanızı göndererek onay için admine iletebilirsiniz."
    )
    if update.message:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
    elif update.callback_query:
        try: await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        except Exception: pass

async def start_command(update, context):
    logger.info(f"/start -> {update.effective_user.id} (@{update.effective_user.username})")
    if global_state.get("maintenance") and update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⚠ <b>Bot bakım modunda.</b>", parse_mode="HTML")
        return
    if is_banned(update.effective_user.id):
        await show_main_menu(update, context)
        return
    if not await check_membership(update.effective_user.id):
        await send_join_message(update, context)
        return
    await show_main_menu(update, context)

async def help_menu(update, context):
    q = update.callback_query
    if q: await q.answer()
    text = (
        "❓ <b>Yardım</b>\n\n"
        "🤖 <b>Komutlar:</b>\n"
        "• /start — Ana menü\n"
        "• /yardim — Bu menü\n"
        "• /premium — Premium durumunuz\n"
        "• /myid — ID'nizi öğrenin\n\n"
        "📄 <b>Bot Yönetimi:</b>\n"
        "• Ana menüden .py dosyası gönderin\n"
        "• Onay sonrası otomatik çalışır"
    )
    kb = [[premium_button("↩ Geri", "back_start")]]
    if q:
        try: await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        except Exception: pass
    else:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")

async def premium_features_view(update, context):
    q = update.callback_query
    await q.answer()
    uid = str(q.from_user.id)
    is_prem = is_premium(uid)
    durum = "💎 <b>Premium Üyesiniz!</b>" if is_prem else "👤 <b>Standart Üyesiniz</b>"
    text = (
        f"💎 <b>Vantorium Premium</b>\n\n"
        f"📊 {durum}\n\n"
        f"✨ <b>Ayrıcalıklar:</b>\n"
        f"• 🤖 10 aktif bot (Standart: 2)\n"
        f"• 📦 10 MB dosya limiti (Standart: 2 MB)\n"
        f"• ⚡ Öncelikli işlem kuyruğu\n"
        f"• 📥 Sınırsız pip paket\n"
        f"• 📦 Otomatik pip yükleme\n"
        f"• 🆘 Öncelikli destek\n\n"
        f"💰 <b>Fiyatlar:</b>\n"
        f"• 1 Hafta — 15 ⭐\n"
        f"• 1 Ay — 40 ⭐\n"
        f"• 1 Yıl — 100 ⭐"
    )
    kb = []
    if not is_prem:
        kb.append([premium_button("⭐ 1 Hafta (15 ⭐)", "premium_7")])
        kb.append([premium_button("⭐ 1 Ay (40 ⭐)", "premium_30")])
        kb.append([premium_button("💎 1 Yıl (100 ⭐)", "premium_365")])
    else:
        kb.append([premium_button("🔄 Premium'u Uzat", "buy_premium")])
    kb.append([premium_button("↩ Geri", "back_start")])
    try:
        await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
    except Exception: pass

async def myid_command(update, context):
    await update.message.reply_text(f"🆔 <b>ID:</b> <code>{update.effective_user.id}</code>", parse_mode="HTML")

async def premium_status_command(update, context):
    uid = str(update.effective_user.id)
    if is_premium(uid):
        exp = global_state["premium"].get(uid, 0)
        exp_str = time.strftime("%d.%m.%Y %H:%M", time.localtime(exp))
        rem = max(0, int(exp - time.time()))
        gun, kalan = divmod(rem, 86400)
        text = f"💎 <b>Premium Aktif</b>\n\n📅 Bitiş: <code>{exp_str}</code>\n⏱ Kalan: <b>{gun} gün {kalan // 3600} saat</b>"
    else:
        text = "👤 <b>Premium yok.</b>"
    await update.message.reply_text(text, parse_mode="HTML")

async def admin_panel(update, context):
    q = update.callback_query
    await q.answer()
    if not is_owner(q.from_user.id):
        await q.answer("🚫 Yetkiniz yok!", show_alert=True); return
    m = "AÇIK 🟢" if global_state.get("maintenance") else "KAPALI 🔴"
    text = "⚙ <b>Admin Paneli</b>"
    kb = [
        [premium_button("📊 İstatistikler", "stats_view")],
        [premium_button(f"🔒 Bakım: {m}", "toggle_maintenance")],
        [premium_button("🚫 Ban At", "ban_user"), premium_button("✅ Ban Kaldır", "unban_user")],
        [premium_button("💎 Premium Ver", "give_premium")],
        [premium_button("↩ Geri", "back_start")]
    ]
    try: await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
    except Exception: pass

async def stats_view(update, context):
    q = update.callback_query
    await q.answer()
    if not is_owner(q.from_user.id): return
    total = len(global_state.get("users", {}))
    prem = sum(1 for v in global_state["premium"].values() if v > time.time())
    banned = len(global_state.get("banned", []))
    active = len(running_procs)
    alive = sum(1 for i in running_procs.values() if i["proc"].poll() is None)
    try:
        st = os.statvfs(str(DATA_DIR))
        free = (st.f_bavail * st.f_frsize) / (1024**3)
        disk = f"💾 Boş disk: <b>{free:.2f} GB</b>\n"
    except Exception: disk = ""
    text = (
        f"📊 <b>İstatistikler</b>\n\n"
        f"👥 Kullanıcı: <b>{total}</b>\n"
        f"💎 Premium: <b>{prem}</b>\n"
        f"🚫 Banlı: <b>{banned}</b>\n"
        f"🤖 Bot: <b>{active}</b>\n"
        f"🟢 Çalışan: <b>{alive}</b>\n"
        f"{disk}"
        f"📁 Veri: <code>{DATA_DIR}</code>\n"
        f"⏱ Uptime: <b>{format_uptime(BOT_START_TIME)}</b>"
    )
    try:
        await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[premium_button("↩ Geri", "admin_panel")]]), parse_mode="HTML")
    except Exception: pass

async def toggle_maintenance_callback(update, context):
    q = update.callback_query
    await q.answer()
    if not is_owner(q.from_user.id): return
    global_state["maintenance"] = not global_state.get("maintenance", False)
    save_state()
    await admin_panel(update, context)

async def ban_user_menu(update, context):
    q = update.callback_query
    await q.answer()
    if not is_owner(q.from_user.id): return
    context.user_data["awaiting_ban_id"] = True
    await q.edit_message_text("🚫 <b>Ban</b>\n\nID:", reply_markup=InlineKeyboardMarkup([[premium_button("↩ Geri", "admin_panel")]]), parse_mode="HTML")

async def unban_user_menu(update, context):
    q = update.callback_query
    await q.answer()
    if not is_owner(q.from_user.id): return
    context.user_data["awaiting_unban_id"] = True
    await q.edit_message_text("✅ <b>Ban Kaldır</b>\n\nID:", reply_markup=InlineKeyboardMarkup([[premium_button("↩ Geri", "admin_panel")]]), parse_mode="HTML")

async def give_premium_menu(update, context):
    q = update.callback_query
    await q.answer()
    if not is_owner(q.from_user.id): return
    context.user_data["awaiting_premium_id"] = True
    await q.edit_message_text("💎 <b>Premium Ver</b>\n\nID:", reply_markup=InlineKeyboardMarkup([[premium_button("↩ Geri", "admin_panel")]]), parse_mode="HTML")

async def premium_duration_menu(update, context, user_id):
    context.user_data["premium_target_id"] = user_id
    kb = [[premium_button("⭐ 1 Hafta", "give_prem_7")],
          [premium_button("⭐ 1 Ay", "give_prem_30")],
          [premium_button("💎 1 Yıl", "give_prem_365")],
          [premium_button("❌ İptal", "admin_panel")]]
    await update.message.reply_text(f"🎯 ID: <code>{html.escape(str(user_id))}</code>\n\nSüre:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")

async def execute_give_premium(update, context, days):
    q = update.callback_query
    await q.answer()
    if not is_owner(q.from_user.id): return
    target = context.user_data.get("premium_target_id")
    if not target: return
    cur = global_state["premium"].get(str(target), 0)
    base = max(cur, time.time())
    global_state["premium"][str(target)] = base + days * 86400
    save_state()
    try:
        await q.edit_message_text(f"✅ <code>{html.escape(str(target))}</code> <b>{days} gün</b> premium verildi.",
            reply_markup=InlineKeyboardMarkup([[premium_button("↩ Admin", "admin_panel")]]), parse_mode="HTML")
    except Exception: pass

async def my_bots(update, context):
    q = update.callback_query
    await q.answer()
    uid = str(q.from_user.id)
    bl = [k for k in running_procs if k.startswith(uid + "_") and owns_bot(q.from_user.id, k)]
    if not bl:
        await q.edit_message_text("🤖 <b>Bot yok.</b>\n\nAna menüden .py dosyası gönderin.",
            reply_markup=InlineKeyboardMarkup([[premium_button("↩ Geri", "back_start")]]), parse_mode="HTML")
        return
    kb = []
    lines = ["🤖 <b>Botlarınız</b>\n"]
    for i, pk in enumerate(bl, 1):
        info = running_procs[pk]
        alive = info["proc"].poll() is None
        icon = "🟢" if alive else "🔴"
        up = format_uptime(info.get("started", time.time()))
        lines.append(f"{i}. {icon} <b>{html.escape(str(info['name']))}</b> — ⏱ {up}")
        kb.append([premium_button(f"📃 Log: {info['name']}", f"log_{pk}"),
                   premium_button("⚡ Yenile", f"restart_{pk}")])
        kb.append([premium_button(f"🗑 Sil: {info['name']}", f"del_{pk}")])
    kb.append([premium_button("↩ Geri", "back_start")])
    await q.edit_message_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")

async def restart_bot_callback(update, context):
    q = update.callback_query
    pk = q.data.replace("restart_", "")
    if not owns_bot(q.from_user.id, pk):
        await q.answer("🚫 Bu bot sizin değil!", show_alert=True); return
    await q.answer("Yeniden başlatılıyor...")
    np = restart_bot_process(pk)
    t = "⚡ <b>Bot yeniden başlatıldı!</b>" if np else "❌ <b>Başarısız.</b>"
    try: await q.edit_message_text(t, reply_markup=InlineKeyboardMarkup([[premium_button("↩ Botlar", "my_bots")]]), parse_mode="HTML")
    except Exception: pass

async def delete_bot(update, context):
    q = update.callback_query
    pk = q.data.replace("del_", "")
    if not owns_bot(q.from_user.id, pk):
        await q.answer("🚫 Bu bot sizin değil!", show_alert=True); return
    await q.answer("Silindi.")
    if pk in running_procs: stop_bot_process(pk)
    try: await q.edit_message_text("🗑 <b>Bot silindi.</b>", reply_markup=InlineKeyboardMarkup([[premium_button("↩ Botlar", "my_bots")]]), parse_mode="HTML")
    except Exception: pass

async def pip_menu(update, context):
    q = update.callback_query
    await q.answer()
    context.user_data["awaiting_pip_package"] = True
    await q.edit_message_text("📦 <b>Pip Yükleyici</b>\n\nPaket adı yazın:\n\nÖrnek: <code>requests</code>",
        reply_markup=InlineKeyboardMarkup([[premium_button("↩ Geri", "back_start")]]), parse_mode="HTML")

def install_pip_bg(package, chat_id, context):
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--no-cache-dir", "-q", package], check=True)
        asyncio.run_coroutine_threadsafe(
            context.bot.send_message(chat_id, f"✅ <b>{package}</b> yüklendi!", parse_mode="HTML"), bot_loop)
    except Exception:
        asyncio.run_coroutine_threadsafe(
            context.bot.send_message(chat_id, f"❌ <b>{package}</b> yüklenemedi!", parse_mode="HTML"), bot_loop)

async def buy_premium(update, context):
    q = update.callback_query
    await q.answer()
    kb = [[premium_button("⭐ 1 Hafta (15 ⭐)", "premium_7")],
          [premium_button("⭐ 1 Ay (40 ⭐)", "premium_30")],
          [premium_button("💎 1 Yıl (100 ⭐)", "premium_365")],
          [premium_button("↩ Geri", "back_start")]]
    await q.edit_message_text("💎 <b>Premium</b>\n\nSüre seçin:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")

async def handle_premium_purchase(update, context):
    q = update.callback_query
    await q.answer()
    uid = str(q.from_user.id)
    days = int(q.data.replace("premium_", ""))
    stars = 15 if days == 7 else (40 if days == 30 else 100)
    await context.bot.send_invoice(q.from_user.id, "Vantorium Premium",
                                    f"{days} günlük premium.",
                                    f"premium_{uid}_{days}", "", "XTR",
                                    [{"label": "Premium", "amount": stars}])

async def pre_checkout(update, context):
    await update.pre_checkout_query.answer(ok=True)

async def successful_payment(update, context):
    msg = update.message
    parts = msg.successful_payment.invoice_payload.split("_")
    if len(parts) >= 3:
        target = parts[1]
        days = int(parts[2])
        cur = global_state["premium"].get(target, 0)
        base = max(cur, time.time())
        global_state["premium"][target] = base + days * 86400
        save_state()
    await msg.reply_text("🎉 <b>Ödeme başarılı!</b>", parse_mode="HTML")

async def log_view(update, context):
    q = update.callback_query
    pk = q.data.replace("log_", "")
    if not owns_bot(q.from_user.id, pk):
        await q.answer("🚫 Bu bot sizin değil!", show_alert=True); return
    await q.answer()
    if pk not in running_procs:
        await q.answer("Bot yok.", show_alert=True); return
    try:
        content = Path(running_procs[pk]["log_path"]).read_text(encoding="utf-8", errors="ignore")[-2600:].strip()
    except Exception:
        content = "Log yok."
    safe = html.escape(content or "Henüz log yok.")
    kb = [[premium_button("📋 Kopyala", f"copylog_{pk}"), premium_button("📥 İndir", f"downloadlog_{pk}")],
          [premium_button("🧹 Temizle", f"clearlog_{pk}")],
          [premium_button("↩ Geri", "my_bots")]]
    try: await q.edit_message_text(f"📃 <b>Log</b>\n\n<code>{safe}</code>", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
    except Exception: pass

async def copylog_callback(update, context):
    q = update.callback_query
    pk = q.data.replace("copylog_", "")
    if not owns_bot(q.from_user.id, pk): return
    await q.answer("📋")
    try:
        c = Path(running_procs[pk]["log_path"]).read_text(encoding="utf-8", errors="ignore")[-3500:]
    except Exception:
        c = ""
    await context.bot.send_message(q.from_user.id, f"📋 <b>Log</b>\n\n<code>{html.escape(c)}</code>", parse_mode="HTML")

async def downloadlog_callback(update, context):
    q = update.callback_query
    pk = q.data.replace("downloadlog_", "")
    if not owns_bot(q.from_user.id, pk): return
    await q.answer("📥")
    try:
        c = Path(running_procs[pk]["log_path"]).read_text(encoding="utf-8", errors="ignore")
    except Exception:
        c = ""
    tmp = DATA_DIR / f"log_{pk}_{int(time.time())}.txt"
    tmp.write_text(c or "Log yok", encoding="utf-8")
    try:
        await context.bot.send_document(q.from_user.id, str(tmp), filename=f"log_{pk}.txt", caption="📥 Log")
    except Exception: pass
    finally:
        try: tmp.unlink(missing_ok=True)
        except Exception: pass

async def clear_log_callback(update, context):
    q = update.callback_query
    pk = q.data.replace("clearlog_", "")
    if not owns_bot(q.from_user.id, pk): return
    await q.answer("🧹")
    info = running_procs.get(pk)
    if info:
        try: Path(info["log_path"]).write_text("", encoding="utf-8")
        except Exception: pass
    try: await q.edit_message_text("🧹 <b>Temizlendi.</b>", reply_markup=InlineKeyboardMarkup([[premium_button("↩ Botlar", "my_bots")]]), parse_mode="HTML")
    except Exception: pass

async def handle_text_router(update, context):
    user = update.effective_user
    if not user: return
    if is_banned(user.id):
        await update.message.reply_text("❌ <b>Yasaklısınız.</b>", parse_mode="HTML"); return
    if global_state.get("maintenance") and user.id != ADMIN_ID:
        await update.message.reply_text("⚠ <b>Bakım modu.</b>", parse_mode="HTML"); return
    text = (update.message.text or "").strip()
    log_user_message(user, text)
    ud = context.user_data
    if ud.get("awaiting_ban_id"):
        if not is_owner(user.id):
            ud["awaiting_ban_id"] = False; return
        ud["awaiting_ban_id"] = False
        if text not in global_state["banned"]:
            global_state["banned"].append(text); save_state()
        await update.message.reply_text(f"🚫 Banlandı: <code>{html.escape(text)}</code>", parse_mode="HTML"); return
    if ud.get("awaiting_unban_id"):
        if not is_owner(user.id):
            ud["awaiting_unban_id"] = False; return
        ud["awaiting_unban_id"] = False
        if text in global_state["banned"]:
            global_state["banned"].remove(text); save_state()
            await update.message.reply_text(f"✅ Kaldırıldı: <code>{html.escape(text)}</code>", parse_mode="HTML")
        return
    if ud.get("awaiting_premium_id"):
        if not is_owner(user.id):
            ud["awaiting_premium_id"] = False; return
        ud["awaiting_premium_id"] = False
        await premium_duration_menu(update, context, text)
        return
    if ud.get("awaiting_pip_package"):
        ud["awaiting_pip_package"] = False
        threading.Thread(target=install_pip_bg, args=(text, update.effective_chat.id, context)).start()
        await update.message.reply_text("⏳ Yükleniyor...", parse_mode="HTML")
        return
    await update.message.reply_text("ℹ️ /start yazın.", parse_mode="HTML")

async def handle_document(update, context):
    user = update.effective_user
    if not user: return
    if is_banned(user.id):
        await update.message.reply_text("❌ <b>Yasaklısınız.</b>", parse_mode="HTML"); return
    if global_state.get("maintenance") and user.id != ADMIN_ID:
        await update.message.reply_text("⚠ <b>Bakım.</b>", parse_mode="HTML"); return
    doc = update.message.document
    if not doc.file_name.endswith(".py"):
        await update.message.reply_text("⚠ Sadece <b>.py</b>.", parse_mode="HTML"); return

    fs = doc.file_size or 0
    fmb = fs / (1024 * 1024)
    prem = is_premium(user.id)
    limit = PREMIUM_FILE_LIMIT if prem else STANDARD_FILE_LIMIT
    lmb = limit // (1024 * 1024)
    if not prem and fs > STANDARD_FILE_LIMIT:
        await update.message.reply_text(
            f"⚠ <b>Limit</b>\n\n📦 {fmb:.2f} MB / {lmb} MB\n\n💎 Premium ile 10 MB!",
            reply_markup=InlineKeyboardMarkup([[premium_button("💎 Premium Al", "premium_features")],
                                                [premium_button("↩ Geri", "back_start")]]), parse_mode="HTML")
        return
    if prem and fs > PREMIUM_FILE_LIMIT:
        await update.message.reply_text(f"⚠ Limit: {fmb:.2f}/{lmb} MB", parse_mode="HTML"); return
    if user.id != ADMIN_ID:
        cur = get_user_bot_count(user.id)
        lim = get_user_bot_limit(user.id)
        if cur >= lim and not context.user_data.get("pending_update_target_pk"):
            await update.message.reply_text(f"⚠ <b>Bot limitiniz dolu!</b>\n📊 {cur}/{lim}", parse_mode="HTML"); return

    file = await context.bot.get_file(doc.file_id)
    tmp = DATA_DIR / f"tmp_{user.id}_{int(time.time())}.py"
    await file.download_to_drive(tmp)
    code = tmp.read_text(encoding="utf-8", errors="ignore")
    findings, _ = scan_code(code)
    if findings and user.id != ADMIN_ID:
        context.user_data.pop("pending_update_target_pk", None)
        try: tmp.unlink(missing_ok=True)
        except Exception: pass
        if str(user.id) not in global_state["banned"]:
            global_state["banned"].append(str(user.id)); save_state()
        log_security({"user_id": str(user.id), "file_name": doc.file_name, "reason": ", ".join(findings[:3])})
        try:
            await context.bot.send_message(ADMIN_ID,
                f"🚨 <b>Zararlı!</b>\n👤 <code>{user.id}</code>\n📄 {html.escape(doc.file_name)}\n⚠ {', '.join(findings[:3])}",
                parse_mode="HTML")
        except Exception: pass
        await update.message.reply_text("🚫 <b>Güvenlik ihlali! Banlandınız.</b>", parse_mode="HTML")
        return

    if prem and user.id != ADMIN_ID:
        forb = scan_forbidden_modules(code)
        if forb:
            context.user_data.pop("pending_update_target_pk", None)
            try: tmp.unlink(missing_ok=True)
            except Exception: pass
            v = global_state["violations"].get(str(user.id), 0) + 1
            global_state["violations"][str(user.id)] = v
            save_state()
            if v >= MAX_VIOLATIONS_BEFORE_BAN:
                if str(user.id) not in global_state["banned"]:
                    global_state["banned"].append(str(user.id)); save_state()
                await update.message.reply_text(f"🚫 Çok ihlal ({v})! Banlandınız.", parse_mode="HTML")
            else:
                await update.message.reply_text(
                    f"🚫 <b>Yasaklı Modül!</b>\n⚠ {', '.join(forb)}\n🔢 {v}/{MAX_VIOLATIONS_BEFORE_BAN}",
                    parse_mode="HTML")
            return

    if prem and user.id != ADMIN_ID:
        threading.Thread(target=auto_install_for_premium,
                         args=(code, user.id, update.effective_chat.id, context)).start()

    tm = re.search(r"(\d{6,12}:[A-Za-z0-9_-]{30,50})", code)
    token = tm.group(1) if tm else "Bulunamadı"
    buname = "yok"
    if token != "Bulunamadı":
        try:
            me = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=5).json()
            if me.get("ok"): buname = me["result"].get("username", "yok")
        except Exception: pass
    bname = doc.file_name.replace(".py", "")
    target_pk = context.user_data.pop("pending_update_target_pk", None)
    is_upd = bool(target_pk) and owns_bot(user.id, target_pk)
    rid = f"req_{user.id}_{int(time.time() * 1000)}"
    PENDING_APPROVALS[rid] = {"mode": "update" if is_upd else "create",
                               "target_pk": target_pk, "user_id": user.id,
                               "name": user.first_name or "", "username": user.username or "yok",
                               "token": token, "bot_name": bname, "bot_username": buname,
                               "code": code, "file_name": doc.file_name}
    if is_upd:
        at = f"🔄 <b>Güncelleme</b>\n👤 {html.escape(user.first_name or '')}\n🆔 <code>{user.id}</code>\n📄 {html.escape(doc.file_name)}\n🏷 @{html.escape(buname)}"
        ap, rj = f"approveupd_{rid}", f"rejectupd_{rid}"
    else:
        at = f"🚨 <b>Yeni Bot</b>\n👤 {html.escape(user.first_name or '')}\n🆔 <code>{user.id}</code>\n📄 {html.escape(doc.file_name)}\n🏷 @{html.escape(buname)}"
        ap, rj = f"approve_{rid}", f"reject_{rid}"
    kb = [[premium_button("✅ Onayla", ap), premium_button("❌ Reddet", rj)]]
    try:
        await context.bot.send_document(ADMIN_ID, str(tmp), caption=at, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
    except Exception:
        await context.bot.send_message(ADMIN_ID, at, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
    await update.message.reply_text("⏳ Onaya gönderildi.", parse_mode="HTML")

async def _replace_msg(q, text):
    if q.message and q.message.caption is not None:
        try:
            await q.edit_message_caption(caption=text, reply_markup=None, parse_mode="HTML"); return
        except Exception: pass
    try: await q.edit_message_text(text, reply_markup=None, parse_mode="HTML")
    except Exception: pass

async def handle_admin_approval(update, context):
    q = update.callback_query
    await q.answer()
    if not is_owner(q.from_user.id): return
    data = q.data
    if data.startswith("approveupd_"):
        rid = data.replace("approveupd_", "")
        req = PENDING_APPROVALS.get(rid)
        if not req:
            await _replace_msg(q, "✅ Zaten."); return
        apply_approved_bot_update(req["target_pk"], req["token"], req["code"],
                                   req["bot_name"], req["bot_username"], req["file_name"],
                                   req["name"], str(req["user_id"]))
        try: await context.bot.send_message(int(req["user_id"]), "🔄 <b>Bot güncellendi!</b>", parse_mode="HTML")
        except Exception: pass
        await _replace_msg(q, f"✅ Onaylandı: {html.escape(req['file_name'])}")
        del PENDING_APPROVALS[rid]
    elif data.startswith("rejectupd_"):
        rid = data.replace("rejectupd_", "")
        req = PENDING_APPROVALS.get(rid)
        if not req:
            await _replace_msg(q, "❌ Zaten."); return
        try: await context.bot.send_message(int(req["user_id"]), f"❌ Reddedildi: {html.escape(req['file_name'])}", parse_mode="HTML")
        except Exception: pass
        await _replace_msg(q, f"❌ {html.escape(req['file_name'])}")
        del PENDING_APPROVALS[rid]
    elif data.startswith("approve_"):
        rid = data.replace("approve_", "")
        req = PENDING_APPROVALS.get(rid)
        if not req:
            await _replace_msg(q, "✅ Zaten."); return
        start_bot_process(str(req["user_id"]), req["token"], req["code"],
                           req["bot_name"], req["bot_username"], req["file_name"], req["name"])
        try: await context.bot.send_message(int(req["user_id"]), "🎉 <b>Bot onaylandı!</b>", parse_mode="HTML")
        except Exception: pass
        await _replace_msg(q, f"✅ {html.escape(req['file_name'])}")
        del PENDING_APPROVALS[rid]
    elif data.startswith("reject_"):
        rid = data.replace("reject_", "")
        req = PENDING_APPROVALS.get(rid)
        if not req:
            await _replace_msg(q, "❌ Zaten."); return
        try: await context.bot.send_message(int(req["user_id"]), f"❌ Reddedildi: {html.escape(req['file_name'])}", parse_mode="HTML")
        except Exception: pass
        await _replace_msg(q, f"❌ {html.escape(req['file_name'])}")
        del PENDING_APPROVALS[rid]

def apply_approved_bot_update(target_pk, new_token, new_code, new_bname, new_b_username, new_f_name, u_fullname, uid):
    existing = running_procs.get(target_pk) or global_state.get("active_bots", {}).get(target_pk) or {}
    final_token = new_token if new_token != "Bulunamadı" else existing.get("token", "")
    if target_pk in running_procs:
        stop_bot_process(target_pk, remove_state=False)
    return start_bot_process(uid, final_token, new_code,
                              new_bname or existing.get("name", "Bot"),
                              new_b_username if new_b_username != "yok" else existing.get("username", "yok"),
                              new_f_name or existing.get("file_name", "bot.py"),
                              u_fullname or existing.get("user_fullname", ""), proc_key=target_pk)

def restore_bots():
    for pk, info in global_state.get("active_bots", {}).items():
        try:
            start_bot_process(info["user_id"], info["token"], info["code"],
                                info["name"], info["username"], info["file_name"],
                                info.get("user_fullname", ""), proc_key=pk)
        except Exception: pass

def run_async_loop(loop):
    asyncio.set_event_loop(loop)
    loop.run_until_complete(application.initialize())
    loop.run_until_complete(application.start())
    restore_bots()
    loop.run_forever()

# ==================== HANDLER'LAR ====================
application.add_handler(CommandHandler("start", start_command))
application.add_handler(CommandHandler("yardim", help_menu))
application.add_handler(CommandHandler("help", help_menu))
application.add_handler(CommandHandler("myid", myid_command))
application.add_handler(CommandHandler("premium", premium_status_command))

application.add_handler(CallbackQueryHandler(check_join_callback, pattern="^check_join$"))
application.add_handler(CallbackQueryHandler(admin_panel, pattern="^admin_panel$"))
application.add_handler(CallbackQueryHandler(stats_view, pattern="^stats_view$"))
application.add_handler(CallbackQueryHandler(toggle_maintenance_callback, pattern="^toggle_maintenance$"))
application.add_handler(CallbackQueryHandler(ban_user_menu, pattern="^ban_user$"))
application.add_handler(CallbackQueryHandler(unban_user_menu, pattern="^unban_user$"))
application.add_handler(CallbackQueryHandler(give_premium_menu, pattern="^give_premium$"))
application.add_handler(CallbackQueryHandler(my_bots, pattern="^my_bots$"))
application.add_handler(CallbackQueryHandler(restart_bot_callback, pattern="^restart_"))
application.add_handler(CallbackQueryHandler(delete_bot, pattern="^del_"))
application.add_handler(CallbackQueryHandler(pip_menu, pattern="^pip_menu$"))
application.add_handler(CallbackQueryHandler(help_menu, pattern="^help_menu$"))
application.add_handler(CallbackQueryHandler(premium_features_view, pattern="^premium_features$"))
application.add_handler(CallbackQueryHandler(buy_premium, pattern="^buy_premium$"))
application.add_handler(CallbackQueryHandler(handle_premium_purchase, pattern="^premium_"))

async def gp7(u, c): await execute_give_premium(u, c, 7)
async def gp30(u, c): await execute_give_premium(u, c, 30)
async def gp365(u, c): await execute_give_premium(u, c, 365)
application.add_handler(CallbackQueryHandler(gp7, pattern="^give_prem_7$"))
application.add_handler(CallbackQueryHandler(gp30, pattern="^give_prem_30$"))
application.add_handler(CallbackQueryHandler(gp365, pattern="^give_prem_365$"))

application.add_handler(CallbackQueryHandler(log_view, pattern="^log_"))
application.add_handler(CallbackQueryHandler(copylog_callback, pattern="^copylog_"))
application.add_handler(CallbackQueryHandler(downloadlog_callback, pattern="^downloadlog_"))
application.add_handler(CallbackQueryHandler(clear_log_callback, pattern="^clearlog_"))
application.add_handler(CallbackQueryHandler(show_main_menu, pattern="^back_start$"))
application.add_handler(CallbackQueryHandler(handle_admin_approval, pattern="^(approveupd_|rejectupd_|approve_|reject_)"))

application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_router))
application.add_handler(MessageHandler(filters.Document.ALL, handle_document))
application.add_handler(PreCheckoutQueryHandler(pre_checkout))
application.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))

if __name__ == "__main__":
    bot_thread = threading.Thread(target=run_async_loop, args=(bot_loop,), daemon=True)
    bot_thread.start()
    time.sleep(2)
    logger.info("🚀 Webhook kuruluyor...")
    logger.info(f"🌐 Sabit URL: {PUBLIC_URL}")
    force_delete_webhook()
    time.sleep(1)
    setup_webhook()
    logger.info(f"🌐 Sunucu {PORT} portunda başlatılıyor...")
    serve(flask_app, host="0.0.0.0", port=PORT, threads=8)
