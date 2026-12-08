import html
import logging
import re

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import ADMIN_IDS, API_HASH, API_ID, BOT_TOKEN, OWNER_ID, SUPPORT_URL
from data import CATEGORIES, to_small_caps
from shayari_store import POOLS, ShayariStore
from userbot import start_session_for_user, stop_session_for_user

logger = logging.getLogger(__name__)
store = ShayariStore()

PENDING_ADMIN_STATE: dict[int, dict[str, str]] = {}
PENDING_LOGIN_STATE: dict[int, dict] = {}


def is_admin(user_id: int | None) -> bool:
    # Admin panel access is strictly limited to the configured owner.
    return bool(user_id and OWNER_ID and user_id == OWNER_ID)


def _make_btn(
    label: str,
    callback_data: str | None = None,
    url: str | None = None,
    style: str | None = None,
) -> InlineKeyboardButton:
    if url:
        return InlineKeyboardButton(text=label, url=url, style=style)
    return InlineKeyboardButton(
        text=label,
        callback_data=callback_data or "noop",
        style=style,
    )


async def _cleanup_pending_client(tg_user_id: int) -> None:
    state = PENDING_LOGIN_STATE.pop(tg_user_id, None)
    if state and state.get("client"):
        client: TelegramClient = state["client"]
        if client.is_connected():
            await client.disconnect()


def build_start_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_make_btn("⌘  ᴄᴏᴍᴍᴀɴᴅꜱ", callback_data="start:commands", style="primary")],
        [
            _make_btn("↗  ʟᴏɢɪɴ", callback_data="start:login", style="success"),
            _make_btn("⇥  ʟᴏɢᴏᴜᴛ", callback_data="start:logout", style="danger"),
        ],
        [
            _make_btn("◈  ᴏᴡɴᴇʀ", callback_data="start:owner"),
            _make_btn(
                "✉  ꜱᴜᴘᴘᴏʀᴛ",
                url=SUPPORT_URL if SUPPORT_URL else None,
                callback_data=None if SUPPORT_URL else "start:support",
            ),
        ],
    ])


def build_start_text(user) -> str:
    name = html.escape(user.first_name or "Telegram User") if user else "Telegram User"
    return (
        "<b>WELCOME TO AADI USERBOT</b>\n"
        "<blockquote>◈ ᴘᴇʀꜱᴏɴᴀʟ ᴄᴏɴᴛʀᴏʟ  •  ᴀᴄᴄᴏᴜɴᴛ ꜱᴛᴀᴛᴜꜱ\n"
        "⚡ ᴘʀᴏꜰɪʟᴇ ᴛᴏᴏʟꜱ  •  ᴀᴜᴛᴏᴍᴀᴛɪᴏɴ\n"
        "◇ ɢʀᴏᴜᴘ ᴛᴏᴏʟꜱ  •  ᴄᴏɴᴛᴇɴᴛ ᴍᴀɴᴀɢᴇᴍᴇɴᴛ</blockquote>\n"
        f"<i>Hey, {name} ✨</i>\n"
        "<i>Enjoy a smooth and powerful Telegram experience with Aadi Userbot.</i>\n"
        "<i>ᴘᴏᴡᴇʀᴇᴅ ʙʏ — 𝐀𝐀𝐃𝐈</i>"
    )

COMMAND_GROUPS = {
    "messaging": ("📨 ᴍᴇꜱꜱᴀɢɪɴɢ & ᴄᴏɴᴛᴇɴᴛ", ["spam", "tspam", "raid", "sraid", "replyraid", "craid", "broadcast"]),
    "group": ("🛡️ ɢʀᴏᴜᴘ ᴍᴀɴᴀɢᴇᴍᴇɴᴛ", ["tagging", "welcome", "moderation", "targeting", "approve"]),
    "automation": ("🤖 ᴀᴜᴛᴏᴍᴀᴛɪᴏɴ", ["autoreply", "zup"]),
    "profile": ("👤 ᴘʀᴏꜰɪʟᴇ & ᴄᴜꜱᴛᴏᴍɪᴢᴀᴛɪᴏɴ", ["customization", "clone"]),
    "fun": ("🎮 ꜰᴜɴ & ɢᴀᴍᴇꜱ", ["fun"]),
    "account": ("⚙️ ᴀᴄᴄᴏᴜɴᴛ & ꜱʏꜱᴛᴇᴍ", ["general", "system", "sd"]),
    "admin": ("🔧 ᴀᴅᴍɪɴ ᴛᴏᴏʟꜱ", ["admin"]),
    "privacy": ("🔐 ᴘʀɪᴠᴀᴄʏ & ᴅᴍ ꜱᴀꜰᴇᴛʏ", ["antisafe"]),
    "cleanup": ("🧹 ᴄʟᴇᴀɴᴜᴘ", ["clearall"]),
}


def build_commands_keyboard() -> InlineKeyboardMarkup:
    styles = {
        "messaging": "primary", "group": "success", "automation": "primary",
        "profile": "primary", "fun": "success", "account": "primary",
        "admin": "danger", "privacy": "success", "cleanup": "danger",
    }
    rows = []
    current = []
    for key, (label, _) in COMMAND_GROUPS.items():
        current.append(_make_btn(label, callback_data=f"grp:{key}", style=styles[key]))
        if len(current) == 2:
            rows.append(current)
            current = []
    if current:
        rows.append(current)
    rows.append([
        _make_btn("◈ OWNER", callback_data="start:owner"),
        _make_btn("✉ SUPPORT", url=SUPPORT_URL if SUPPORT_URL else None,
                  callback_data=None if SUPPORT_URL else "start:support"),
    ])
    rows.append([_make_btn("↩ BACK", callback_data="start:back")])
    return InlineKeyboardMarkup(rows)


def build_commands_text() -> str:
    return (
        "<b>◼ 𝐀𝐀𝐃𝐈 𝐔𝐒𝐄𝐑𝐁𝐎𝐓</b>\n"
        "<b>━━━━━━━━━━━━━━━━━━━━</b>\n"
        "<b>⌘ 𝐂𝐎𝐌𝐌𝐀𝐍𝐃 𝐋𝐈𝐁𝐑𝐀𝐑𝐘</b>\n"
        "<i>PERSONAL CONTROL INTERFACE</i>\n\n"
        "<blockquote>Browse tools by category.\n"
        "Open any command to view its syntax, purpose and example.</blockquote>\n"
        "<b>◈ SELECT A CATEGORY</b>\n"
        "<i>Only use commands where you have permission.</i>"
    )

def extract_command_entries(category_key: str) -> list[dict[str, str]]:
    entry = CATEGORIES.get(category_key)
    if not entry:
        return []
    source = entry[1].strip()
    entries: list[dict[str, str]] = []

    # Parse command, explanation, optional example, and optional note separately.
    # This keeps notes such as the .tspam interval warning out of the code block.
    pattern = re.compile(
        r"(?:^|\n)\s*\d+\.\s*Command\s*\n"
        r"([./][^\n]+)\s*\n\s*\n"
        r"(?:📝\s*Explanation|Purpose)\s*\n?"
        r"(.*?)"
        r"(?:\n\s*\n(?:💡\s*Example|Example)\s*\n?(.*?))?"
        r"(?:\n\s*\n(?:⚠️\s*)?Note\s*\n?(.*?))?"
        r"(?=\n\s*\n\d+\.\s*Command|\n\s*\n↩️|\Z)",
        re.S,
    )
    for match in pattern.finditer(source):
        command, explanation, example, note = match.groups()
        entries.append({
            "command": command.strip(),
            "explanation": explanation.strip(),
            "example": (example or "").strip(),
            "note": (note or "").strip(),
        })

    # Compact command reference sections (e.g. SYSTEM & ACCOUNT).
    if not entries:
        for line in source.splitlines():
            line = line.strip()
            match = re.match(r"([./][^\s—]+(?:\s+<[^>]+>)?)\s+—\s+(.+)", line)
            if match:
                entries.append({
                    "command": match.group(1).strip(),
                    "explanation": match.group(2).strip(),
                    "example": "",
                    "note": "",
                })

    # De-duplicate commands while preserving their original order.
    unique: list[dict[str, str]] = []
    seen = set()
    for item in entries:
        key = item["command"].lower()
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique

def build_group_entries(group_key: str) -> list[tuple[str, int, dict[str, str]]]:
    group = COMMAND_GROUPS.get(group_key)
    if not group:
        return []
    result = []
    for category_key in group[1]:
        for index, item in enumerate(extract_command_entries(category_key)):
            result.append((category_key, index, item))
    return result


def build_group_keyboard(group_key: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    current: list[InlineKeyboardButton] = []
    for category_key, index, item in build_group_entries(group_key):
        # Keep button labels short; full syntax belongs on the detail screen.
        parts = item["command"].split()
        label = parts[0] if parts else "Command"
        if len(parts) > 1 and parts[1].lower() in {"on", "off", "confirm"}:
            label = f"{label} {parts[1].lower()}"
        current.append(_make_btn(label, callback_data=f"cmdinfo:{category_key}:{index}", style="primary"))
        if len(current) == 2:
            rows.append(current)
            current = []
    if current:
        rows.append(current)
    if not rows:
        rows.append([_make_btn("No commands listed", callback_data="noop")])
    rows.append([
        _make_btn("↩ ALL CATEGORIES", callback_data="cmd:back"),
        _make_btn("✉ SUPPORT", url=SUPPORT_URL if SUPPORT_URL else None,
                  callback_data=None if SUPPORT_URL else "start:support"),
    ])
    return InlineKeyboardMarkup(rows)


def build_command_detail(category_key: str, index: int) -> tuple[str, str]:
    entry = CATEGORIES.get(category_key)
    commands = extract_command_entries(category_key)
    if not entry or index < 0 or index >= len(commands):
        return "<b>◼ COMMAND UNAVAILABLE</b>\nThis entry could not be found.", "cmd:back"

    item = commands[index]
    command = html.escape(item["command"])
    description = html.escape(item["explanation"])
    text = (
        "<b>◼ 𝐂𝐎𝐌𝐌𝐀𝐍𝐃 𝐃𝐄𝐓𝐀𝐈𝐋</b>\n"
        "<b>━━━━━━━━━━━━━━━━━━━━</b>\n\n"
        f"<blockquote><b>{command}</b></blockquote>\n"
        "<b>◈ DESCRIPTION</b>\n"
        f"{description}"
    )
    if item.get("example"):
        text += (
            "\n\n<b>⌁ USAGE EXAMPLE</b>\n"
            f"<code>{html.escape(item['example'])}</code>"
        )
    if item.get("note"):
        text += (
            "\n\n<b>⚠️ NOTE</b>\n"
            f"{html.escape(item['note'])}"
        )
    text += (
        "\n\n<b>━━━━━━━━━━━━━━━━━━━━</b>\n"
        "<i>Use this command only where you have permission.</i>"
    )
    group_key = next(
        (key for key, (_, keys) in COMMAND_GROUPS.items() if category_key in keys),
        "",
    )
    return text, f"grp:{group_key}" if group_key else "cmd:back"

def build_command_detail_keyboard(back_data: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_make_btn("↩ BACK TO COMMANDS", callback_data=back_data)],
        [_make_btn("⌂ ALL CATEGORIES", callback_data="cmd:back")],
    ])


def build_detail_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            _make_btn("↩️ BACK", callback_data="cmd:back"),
            _make_btn(
                "🔴 SUPPORT GC",
                url=SUPPORT_URL if SUPPORT_URL else None,
                callback_data=None if SUPPORT_URL else "start:support",
            ),
        ]
    ])


def build_admin_text() -> str:
    stats_lines = [
        f"• <b>{html.escape(label)}</b>  <code>{store.count_items(pool_key)}</code>"
        for pool_key, label in POOLS.items()
    ]
    return (
        "<b>⚙ ᴀᴅᴍɪɴ ᴘᴀɴᴇʟ</b>\n"
        "<blockquote>ᴄᴏɴᴛᴇɴᴛ ᴘᴏᴏʟꜱ  •  ꜱᴛᴀᴛɪꜱᴛɪᴄꜱ\n"
        + "\n".join(stats_lines)
        + "</blockquote>"
        "<i>ʀᴇꜱᴛʀɪᴄᴛᴇᴅ ᴏᴡɴᴇʀ ᴀᴄᴄᴇꜱꜱ</i>"
    )


def build_admin_keyboard() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for pool_key, label in POOLS.items():
        rows.append([
            _make_btn(f"➕ {label}", callback_data=f"adm:add:{pool_key}"),
            _make_btn(f"📜 {label}", callback_data=f"adm:list:{pool_key}"),
        ])

    rows.append([
        _make_btn("🗑️ DELETE BY ID", callback_data="adm:del"),
        _make_btn("❌ CANCEL INPUT", callback_data="adm:cancel"),
    ])
    rows.append([
        _make_btn("↩️ BACK TO START", callback_data="start:back"),
    ])
    return InlineKeyboardMarkup(rows)


async def safe_edit_message(
    query,
    text: str,
    reply_markup: InlineKeyboardMarkup,
    parse_mode: str | None = None,
) -> None:
    message = query.message
    try:
        # Rich Messages cannot be edited through PTB's classic text helpers.
        # Keep the rich welcome card in place and open navigation as a new message.
        rich_payload = getattr(message, "api_kwargs", {}) if message else {}
        if message and isinstance(rich_payload, dict) and rich_payload.get("rich_message") is not None:
            await message.reply_text(
                text=text,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                disable_web_page_preview=True,
            )
            return

        # Telegram captions have a 1024-character limit. The start panel is
        # commonly a video, so longer command pages must become text messages.
        if message and message.caption is not None and len(text) > 1024:
            sent = await message.reply_text(
                text=text,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                disable_web_page_preview=True,
            )
            try:
                await message.delete()
            except Exception:
                logger.debug("Could not remove the previous media panel", exc_info=True)
            return

        if message and message.caption is not None:
            await query.edit_message_caption(
                caption=text,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
            )
        else:
            await query.edit_message_text(
                text=text,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                disable_web_page_preview=True,
            )
    except BadRequest as exc:
        if "Message is not modified" in str(exc):
            return
        logger.warning("Failed to edit message: %s", exc)
        # Last-resort recovery for Telegram caption/text editing restrictions.
        if message:
            try:
                await message.reply_text(
                    text=text,
                    reply_markup=reply_markup,
                    parse_mode=parse_mode,
                    disable_web_page_preview=True,
                )
                if message.caption is not None:
                    await message.delete()
            except Exception:
                logger.exception("Could not recover command panel after edit failure")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    await update.message.reply_text(
        text=build_commands_text(),
        reply_markup=build_commands_keyboard(),
        parse_mode=ParseMode.HTML,
    )


async def set_bot_commands(app: Application) -> None:
    # Only expose slash commands that this Bot API bot actually handles.
    await app.bot.set_my_commands([
        BotCommand("start", "Open the Userbot control panel"),
        BotCommand("help", "Browse command categories and usage"),
        BotCommand("admin", "Open owner-only admin tools"),
    ])


async def send_command_library(bot, chat_id: int) -> None:
    buttons = []
    for key, (label, _) in COMMAND_GROUPS.items():
        buttons.append({
            "text": label,
            "callback_data": f"grp:{key}",
            "style": "primary",
        })
    blocks = [
        {
            "type": "blockquote",
            "blocks": [
                {"type": "paragraph", "text": "✦ ᴀᴀᴅɪ ᴜꜱᴇʀʙᴏᴛ"},
                {"type": "paragraph", "text": "⌘ ᴄᴏᴍᴍᴀɴᴅ ʟɪʙʀᴀʀʏ"},
            ],
        },
        {
            "type": "blockquote",
            "blocks": [
                {"type": "paragraph", "text": "ᴘᴇʀꜱᴏɴᴀʟ ᴄᴏɴᴛʀᴏʟ ɪɴᴛᴇʀꜰᴀᴄᴇ"},
                {"type": "paragraph", "text": "ʙʀᴏᴡꜱᴇ ᴛᴏᴏʟꜱ ʙʏ ᴄᴀᴛᴇɢᴏʀʏ."},
                {"type": "paragraph", "text": "ᴏᴘᴇɴ ᴀ ᴄᴏᴍᴍᴀɴᴅ ᴛᴏ ᴠɪᴇᴡ ɪᴛꜱ ꜱʏɴᴛᴀx, ᴘᴜʀᴘᴏꜱᴇ ᴀɴᴅ ᴇxᴀᴍᴘʟᴇ."},
            ],
        },
        {
            "type": "buttons",
            "align": "center",
            "buttons": buttons[:2],
        },
    ]
    for index in range(2, len(buttons), 2):
        blocks.append({
            "type": "buttons",
            "align": "center",
            "buttons": buttons[index:index + 2],
        })
    blocks.extend([
        {
            "type": "buttons",
            "align": "center",
            "buttons": [
                {"text": "◈ OWNER", "callback_data": "start:owner"},
                (
                    {"text": "✉ SUPPORT", "url": SUPPORT_URL}
                    if SUPPORT_URL
                    else {"text": "✉ SUPPORT", "callback_data": "start:support"}
                ),
            ],
        },
        {
            "type": "buttons",
            "align": "center",
            "buttons": [
                {"text": "↩ BACK", "callback_data": "start:back", "style": "secondary"}
            ],
        },
    ])
    try:
        await bot._post(
            "sendRichMessage",
            data={"chat_id": chat_id, "rich_message": {"blocks": blocks}},
        )
    except Exception:
        logger.exception("Rich command library failed; sending compatible menu fallback")
        await bot.send_message(
            chat_id=chat_id,
            text=build_commands_text(),
            reply_markup=build_commands_keyboard(),
            disable_web_page_preview=True,
        )


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    user = update.effective_user
    name = user.first_name if user and user.first_name else "Telegram User"
    video_url = (
        "https://raw.githubusercontent.com/aadiuuuu-spec/Userbot/main/"
        "VID_20261207_093606_852.mp4"
    )

    support_button = (
        {"text": "✉ SUPPORT", "url": SUPPORT_URL}
        if SUPPORT_URL
        else {"text": "✉ SUPPORT", "callback_data": "start:support"}
    )

    rich_message = {
        "blocks": [
            {
                "type": "blockquote",
                "blocks": [
                    {
                        "type": "video",
                        "video": {
                            "type": "video",
                            "media": video_url,
                            "supports_streaming": True,
                        },
                    }
                ],
            },
            {
                "type": "blockquote",
                "blocks": [
                    {
                        "type": "paragraph",
                        "text": "✦ ᴀᴀᴅɪ ᴜꜱᴇʀʙᴏᴛ",
                    },
                    {
                        "type": "paragraph",
                        "text": "ᴘᴇʀꜱᴏɴᴀʟ ᴄᴏɴᴛʀᴏʟ ᴘᴀɴᴇʟ",
                    },
                    {
                        "type": "paragraph",
                        "text": "⚡ ᴀᴄᴄᴏᴜɴᴛ ᴍᴀɴᴀɢᴇᴍᴇɴᴛ  •  ᴀᴜᴛᴏᴍᴀᴛɪᴏɴ",
                    },
                    {
                        "type": "paragraph",
                        "text": "✦ ɢʀᴏᴜᴘ ᴛᴏᴏʟꜱ  •  ᴄᴏɴᴛᴇɴᴛ ᴛᴏᴏʟꜱ",
                    },
                ],
            },
            {
                "type": "blockquote",
                "blocks": [
                    {
                        "type": "paragraph",
                        "text": "ᴡᴇʟᴄᴏᴍᴇ, ⎯꯭‌𝐀⃪ᴅ‌𝛊፝֟ʈʏ⃖ʌ‌ا‌ا🍁ᚚᚖᚗ",
                    },
                    {
                        "type": "paragraph",
                        "text": "ᴄʜᴏᴏꜱᴇ ᴀɴ ᴏᴘᴛɪᴏɴ ʙᴇʟᴏᴡ.",
                    },
                ],
            },
            {
                "type": "buttons",
                "align": "center",
                "buttons": [
                    {
                        "text": "⌘ COMMANDS",
                        "callback_data": "start:commands",
                        "style": "primary",
                    }
                ],
            },
            {
                "type": "buttons",
                "align": "center",
                "buttons": [
                    {
                        "text": "↗ LOGIN",
                        "callback_data": "start:login",
                        "style": "success",
                    },
                    {
                        "text": "⇥ LOGOUT",
                        "callback_data": "start:logout",
                        "style": "danger",
                    },
                ],
            },
            {
                "type": "buttons",
                "align": "center",
                "buttons": [
                    {"text": "◈ OWNER", "callback_data": "start:owner"},
                    support_button,
                ],
            },
        ]
    }

    # Bot API 10.3 Rich Messages: video, structured content and native buttons
    # are delivered as one message. PTB 22.x does not expose sendRichMessage yet,
    # so use its raw Bot API request layer.
    await context.bot._post(
        "sendRichMessage",
        data={
            "chat_id": update.effective_chat.id,
            "rich_message": rich_message,
        },
    )


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    user = update.effective_user
    if not is_admin(user.id if user else None):
        await update.message.reply_text("⛔ Ye command sirf admin/owner ke liye hai.")
        return

    if user:
        PENDING_ADMIN_STATE.pop(user.id, None)

    await update.message.reply_text(
        text=build_admin_text(),
        reply_markup=build_admin_keyboard(),
        parse_mode=ParseMode.HTML,
    )


async def text_input_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return
    user = update.effective_user
    if not user:
        return

    raw_text = update.message.text.strip()

    login_state = PENDING_LOGIN_STATE.get(user.id)
    if login_state:
        step = login_state.get("step")

        if step == "await_phone":
            phone = raw_text.replace(" ", "")
            if not (API_ID and API_HASH):
                await _cleanup_pending_client(user.id)
                await update.message.reply_text(
                    "⚠️ Server par <code>API_ID</code> ya <code>API_HASH</code> set nahi hai.",
                    parse_mode=ParseMode.HTML,
                )
                return

            client = TelegramClient(StringSession(), API_ID, API_HASH)
            await client.connect()
            try:
                sent = await client.send_code_request(phone)
            except Exception as exc:
                await client.disconnect()
                await update.message.reply_text(
                    f"❌ OTP send nahi ho saka: <code>{html.escape(str(exc))}</code>",
                    parse_mode=ParseMode.HTML,
                )
                return

            PENDING_LOGIN_STATE[user.id] = {
                "step": "await_otp",
                "phone": phone,
                "phone_code_hash": sent.phone_code_hash,
                "client": client,
            }
            await update.message.reply_text(
                "📲 OTP bhej diya gaya hai! Ab <b>OTP</b> bhejein (jaise <code>12345</code>).",
                parse_mode=ParseMode.HTML,
            )
            return

        if step == "await_otp":
            code = raw_text.replace(" ", "")
            client: TelegramClient = login_state["client"]
            phone: str = login_state["phone"]
            phone_code_hash: str = login_state["phone_code_hash"]
            try:
                await client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
            except SessionPasswordNeededError:
                login_state["step"] = "await_password"
                await update.message.reply_text(
                    "🔐 Account par 2FA password laga hai. Apna <b>2FA password</b> bhejein.",
                    parse_mode=ParseMode.HTML,
                )
                return
            except Exception as exc:
                await update.message.reply_text(
                    f"❌ Login fail hua: <code>{html.escape(str(exc))}</code>\nDobara OTP bhejein.",
                    parse_mode=ParseMode.HTML,
                )
                return

            session_str = client.session.save()
            store.save_user_session(tg_user_id=user.id, phone=phone, session_string=session_str)
            await _cleanup_pending_client(user.id)
            started = await start_session_for_user(user.id, session_str)
            status_line = (
                "⚡ Aapki ID par userbot commands ab active hain."
                if started
                else "⚠️ Session save ho gaya, lekin userbot client start nahi ho saka."
            )
            await update.message.reply_text(
                f"✅ <b>Login successful!</b> Aapka session save ho gaya hai.\n{status_line}",
                reply_markup=build_start_keyboard(),
                parse_mode=ParseMode.HTML,
            )
            return

        if step == "await_password":
            client = login_state["client"]
            phone = login_state["phone"]
            try:
                await client.sign_in(password=raw_text)
            except Exception as exc:
                await update.message.reply_text(
                    f"❌ Password galat hai: <code>{html.escape(str(exc))}</code>\nDobara try karein.",
                    parse_mode=ParseMode.HTML,
                )
                return

            session_str = client.session.save()
            store.save_user_session(tg_user_id=user.id, phone=phone, session_string=session_str)
            await _cleanup_pending_client(user.id)
            started = await start_session_for_user(user.id, session_str)
            status_line = (
                "⚡ Aapki ID par userbot commands ab active hain."
                if started
                else "⚠️ Session save ho gaya, lekin userbot client start nahi ho saka."
            )
            await update.message.reply_text(
                f"✅ <b>2FA Login successful!</b> Aapka session save ho gaya hai.\n{status_line}",
                reply_markup=build_start_keyboard(),
                parse_mode=ParseMode.HTML,
            )
            return

    admin_state = PENDING_ADMIN_STATE.get(user.id)
    if admin_state and is_admin(user.id):
        action = admin_state.get("action")
        pool = admin_state.get("pool", "shayari")
        pool_label = POOLS.get(pool, pool)

        if action == "add":
            if not raw_text:
                await update.message.reply_text("⚠️ Khali text add nahi ho sakta. Dobara bhejein.")
                return
            new_id = store.add_item(pool=pool, text=raw_text, added_by=user.id)
            PENDING_ADMIN_STATE.pop(user.id, None)
            await update.message.reply_text(
                f"✅ <b>Saved in <code>{html.escape(pool_label)}</code>!</b> ID: <code>#{new_id}</code>\n\n"
                f"<blockquote>{html.escape(raw_text)}</blockquote>",
                reply_markup=build_admin_keyboard(),
                parse_mode=ParseMode.HTML,
            )
            return

        if action == "del":
            try:
                item_id = int(raw_text.lstrip("#"))
            except ValueError:
                await update.message.reply_text("⚠️ Valid numeric ID bhejein (jaise <code>1</code>).", parse_mode=ParseMode.HTML)
                return

            deleted = store.delete_item(item_id)
            PENDING_ADMIN_STATE.pop(user.id, None)
            if deleted:
                await update.message.reply_text(
                    f"🗑️ Entry <code>#{item_id}</code> delete ho gayi.",
                    reply_markup=build_admin_keyboard(),
                    parse_mode=ParseMode.HTML,
                )
            else:
                await update.message.reply_text(
                    f"❌ ID <code>#{item_id}</code> nahi mili.",
                    reply_markup=build_admin_keyboard(),
                    parse_mode=ParseMode.HTML,
                )


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    await query.answer()
    data = query.data
    user = query.from_user

    if data.startswith("adm:"):
        if not is_admin(user.id if user else None):
            await safe_edit_message(
                query,
                text="⛔ Aapko admin panel ka access nahi hai.",
                reply_markup=build_start_keyboard(),
                parse_mode=ParseMode.HTML,
            )
            return

        if data.startswith("adm:add:"):
            pool = data.split(":", 2)[2]
            if pool not in POOLS:
                await safe_edit_message(query, text="⚠️ Unknown pool.", reply_markup=build_admin_keyboard())
                return
            PENDING_ADMIN_STATE[user.id] = {"action": "add", "pool": pool}
            await safe_edit_message(
                query,
                text=(
                    f"✍️ <b>Add to <code>{html.escape(POOLS[pool])}</code></b>\n\n"
                    "Ab apna message/shayari/line bhejein (single ya multi-line dono chalega)."
                ),
                reply_markup=build_admin_keyboard(),
                parse_mode=ParseMode.HTML,
            )
            return

        if data.startswith("adm:list:"):
            pool = data.split(":", 2)[2]
            pool_label = POOLS.get(pool, pool)
            items = store.list_items(pool=pool, limit=10)
            if not items:
                text = f"📭 <code>{html.escape(pool_label)}</code> mein abhi koi entry nahi hai."
            else:
                lines = [f"📜 <b>Recent <code>{html.escape(pool_label)}</code> (Latest 10)</b>\n"]
                for item in items:
                    preview = item["text"].replace("\n", " / ")
                    if len(preview) > 90:
                        preview = preview[:87] + "..."
                    lines.append(f"• <code>#{item['id']}</code> — {html.escape(preview)}")
                text = "\n".join(lines)

            await safe_edit_message(
                query,
                text=text,
                reply_markup=build_admin_keyboard(),
                parse_mode=ParseMode.HTML,
            )
            return

        if data == "adm:del":
            PENDING_ADMIN_STATE[user.id] = {"action": "del", "pool": "shayari"}
            await safe_edit_message(
                query,
                text="🗑️ Jis entry ko hatana hai uski <b>ID</b> bhejein (jaise <code>1</code>).",
                reply_markup=build_admin_keyboard(),
                parse_mode=ParseMode.HTML,
            )
            return

        if data == "adm:cancel":
            PENDING_ADMIN_STATE.pop(user.id, None)
            await safe_edit_message(
                query,
                text=build_admin_text(),
                reply_markup=build_admin_keyboard(),
                parse_mode=ParseMode.HTML,
            )
            return

    if data == "start:commands":
        await send_command_library(context.bot, query.message.chat_id)
        return

    if data == "start:back":
        if user:
            PENDING_ADMIN_STATE.pop(user.id, None)
            await _cleanup_pending_client(user.id)
        # The original Rich Message welcome card remains above this navigation screen.
        try:
            await query.message.delete()
        except Exception:
            logger.debug("Could not remove the command navigation message", exc_info=True)
        return

    if data == "cmd:back":
        if user:
            PENDING_ADMIN_STATE.pop(user.id, None)
            await _cleanup_pending_client(user.id)
        await send_command_library(context.bot, query.message.chat_id)
        return

    if data.startswith("grp:"):
        group_key = data.split(":", 1)[1]
        group = COMMAND_GROUPS.get(group_key)
        if not group:
            await safe_edit_message(query, text="Category nahi mili.", reply_markup=build_commands_keyboard())
            return
        entries = build_group_entries(group_key)
        count = len(entries)
        heading = html.escape(group[0])
        text = (
            f"<b>{heading}</b>\n"
            f"<i>{count} commands · Select one to view syntax and usage.</i>"
        )
        await safe_edit_message(
            query,
            text=text,
            reply_markup=build_group_keyboard(group_key),
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("cmdinfo:"):
        parts = data.split(":")
        if len(parts) != 3:
            return
        category_key = parts[1]
        try:
            command_index = int(parts[2])
        except ValueError:
            return
        detail_text, back_data = build_command_detail(category_key, command_index)
        await safe_edit_message(
            query,
            text=detail_text,
            reply_markup=build_command_detail_keyboard(back_data),
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("cat:"):
        cat_key = data.split(":", 1)[1]
        entry = CATEGORIES.get(cat_key)
        if not entry:
            await safe_edit_message(
                query,
                text="Category nahi mili. Kripya dubara try karein.",
                reply_markup=build_commands_keyboard(),
            )
            return

        _, detail_text = entry
        await safe_edit_message(
            query,
            text=f"✦ {to_small_caps(entry[0].replace('📨 ', '').replace('🎯 ', '').replace('✦ ', ''))} ✦\n\n{detail_text}",
            reply_markup=build_detail_keyboard(),
            parse_mode=None,
        )
        return

    if data == "start:owner":
        text = (
            "<b>◈ ᴏᴡɴᴇʀ</b>\n"
            "<blockquote>ᴏᴡɴᴇʀ ᴡᴀꜱ ʜɪᴅᴅᴇɴ\n"
            "ᴘᴇʀꜱᴏɴᴀʟ ᴅᴇᴛᴀɪʟꜱ ᴀʀᴇ ᴘʀɪᴠᴀᴛᴇ.</blockquote>"
        )
        await safe_edit_message(query, text=text, reply_markup=build_detail_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "start:support":
        text = (
            "<b>✉ ꜱᴜᴘᴘᴏʀᴛ</b>\n"
            "<blockquote>ꜱᴇᴛᴜᴘ ʏᴀ ᴄᴏᴍᴍᴀɴᴅ ʜᴇʟᴘ ᴄʜᴀʜɪʏᴇ?\n"
            + ("ꜱᴜᴘᴘᴏʀᴛ ʟɪɴᴋ ɴᴏᴛ ꜱᴇᴛ." if not SUPPORT_URL else "ᴛᴀᴘ ꜱᴜᴘᴘᴏʀᴛ ᴛᴏ ᴏᴘᴇɴ ɢʀᴏᴜᴘ.")
            + "</blockquote>"
        )
        await safe_edit_message(query, text=text, reply_markup=build_detail_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "start:login":
        if user:
            await _cleanup_pending_client(user.id)
            PENDING_LOGIN_STATE[user.id] = {"step": "await_phone"}
        text = (
            "<b>↗ ᴀᴄᴄᴏᴜɴᴛ ʟᴏɢɪɴ</b>\n"
            "<blockquote>1. ᴘʜᴏɴᴇ ɴᴜᴍʙᴇʀ  •  <code>+91XXXXXXXXXX</code>\n"
            "2. ᴛᴇʟᴇɢʀᴀᴍ ᴏᴛᴘ\n"
            "3. 2ꜰᴀ ᴘᴀꜱꜱᴡᴏʀᴅ (ɪꜰ ᴇɴᴀʙʟᴇᴅ)</blockquote>"
            "<i>ɴᴇᴠᴇʀ ꜱʜᴀʀᴇ ʏᴏᴜʀ ᴏᴛᴘ ᴏʀ 2ꜰᴀ ᴘᴀꜱꜱᴡᴏʀᴅ.</i>"
        )
        # Keep the welcome video/card visible and place the secure login panel below it.
        await query.message.reply_text(
            text=text,
            reply_markup=build_detail_keyboard(),
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
        return

    if data == "start:logout":
        if user:
            await stop_session_for_user(user.id, delete_db=True)
        msg = "Your saved session has been stopped and removed."
        await safe_edit_message(
            query,
            text=(
                "<b>⇥ ᴀᴄᴄᴏᴜɴᴛ ᴅɪꜱᴄᴏɴɴᴇᴄᴛᴇᴅ</b>\n"
                "<blockquote>ꜱᴇꜱꜱɪᴏɴ ꜱᴛᴏᴘᴘᴇᴅ ᴀɴᴅ ʀᴇᴍᴏᴠᴇᴅ.</blockquote>"
            ),
            reply_markup=build_detail_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return


def create_bot_application() -> Application:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable set nahi hai.")

    app = Application.builder().token(BOT_TOKEN).post_init(set_bot_commands).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_input_router))
    return app
