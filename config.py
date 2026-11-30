import os

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
API_ID = int(os.getenv("API_ID", "0") or "0")
API_HASH = os.getenv("API_HASH", "").strip()
SESSION_STRING = os.getenv("SESSION_STRING", "").strip()

OWNER_ID = int(os.getenv("OWNER_ID", "0") or "0")
_RAW_ADMINS = os.getenv("ADMIN_IDS", "").strip()
ADMIN_IDS: set[int] = {
    int(x.strip()) for x in _RAW_ADMINS.split(",") if x.strip().isdigit()
}
if OWNER_ID:
    ADMIN_IDS.add(OWNER_ID)

OWNER_USERNAME = os.getenv("OWNER_USERNAME", "II_YUTA_II").lstrip("@")
OWNER_URL = os.getenv("OWNER_URL", f"https://t.me/{OWNER_USERNAME}")
SUPPORT_URL = os.getenv("SUPPORT_URL", "").strip()
CMD_PREFIX = os.getenv("CMD_PREFIX", ".").strip() or "."
DB_PATH = os.getenv("DB_PATH", "aadi_userbot.db").strip()
