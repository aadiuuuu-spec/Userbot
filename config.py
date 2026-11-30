import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _parse_int(val: str | None, default: int = 0) -> int:
    if not val:
        return default
    cleaned = val.strip().strip('"').strip("'")
    if not cleaned:
        return default
    try:
        return int(cleaned)
    except ValueError:
        return default


def _parse_str(val: str | None, default: str = "") -> str:
    if val is None:
        return default
    return val.strip().strip('"').strip("'")


def _parse_int_set(val: str | None) -> set[int]:
    if not val:
        return set()
    result: set[int] = set()
    for part in val.replace(",", " ").split():
        num = _parse_int(part, default=0)
        if num:
            result.add(num)
    return result


BOT_TOKEN: str = _parse_str(os.getenv("BOT_TOKEN"))
API_ID: int = _parse_int(os.getenv("API_ID"), default=0)
API_HASH: str = _parse_str(os.getenv("API_HASH"))
SESSION_STRING: str = _parse_str(os.getenv("SESSION_STRING"))

OWNER_ID: int = _parse_int(os.getenv("OWNER_ID"), default=0)
OWNER_USERNAME: str = _parse_str(os.getenv("OWNER_USERNAME"), default="II_YUTA_II").lstrip("@")
OWNER_URL: str = _parse_str(os.getenv("OWNER_URL"), default=f"https://t.me/{OWNER_USERNAME}" if OWNER_USERNAME else "")
SUPPORT_URL: str = _parse_str(os.getenv("SUPPORT_URL"))

ADMIN_IDS: set[int] = _parse_int_set(os.getenv("ADMIN_IDS"))
CMD_PREFIX: str = _parse_str(os.getenv("CMD_PREFIX"), default=".") or "."
DB_PATH: str = _parse_str(os.getenv("DB_PATH"), default="data/aadi_userbot.db") or "data/aadi_userbot.db"
