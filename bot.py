import html
import logging

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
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
    rows = [
        [_make_btn("⌘  COMMAND CENTER", callback_data="start:commands", style="success")],
        [
            _make_btn("↗  CONNECT ACCOUNT", callback_data="start:login", style="primary"),
            _make_btn("⇥  DISCONNECT", callback_data="start:logout", style="danger"),
        ],
        [
            _make_btn("◈  OWNER", callback_data="start:owner"),
            _make_btn(
                "✉  SUPPORT",
                url=SUPPORT_URL if SUPPORT_URL else None,
                callback_data=None if SUPPORT_URL else "start:support",
            ),
        ],
    ]
    return InlineKeyboardMarkup(rows)


def build_start_text(user) -> str:
    name = html.escape(user.first_name or "Telegram User") if user else "Telegram User"
    user_id = user.id if user else 0
    title = html.escape(to_small_caps("AADI USERBOT"))
    subtitle = html.escape(to_small_caps("PERSONAL CONTROL SUITE"))
    return (
        "╭━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
        f"       <b>◆ {title} ◆</b>\n"
        f"       <i>{subtitle}</i>\n"
        "╰━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
        "┏  <b>OVERVIEW</b>\n"
        "┃ Your Telegram workspace, simplified.\n"
        "┃ Manage your connected account and tools\n"
        "┗ from one clean control panel.\n\n"
        "┏  <b>ACCOUNT PROFILE</b>\n"
        f"┃  <b>Name</b>       <code>{name}</code>\n"
        f"┃  <b>User ID</b>    <code>{user_id}</code>\n"
        "┃  <b>Bot status</b> <code>● ONLINE</code>\n"
        "┗  <b>Access</b>     <code>PERSONAL</code>\n\n"
        "┏  <b>WORKSPACE MODULES</b>\n"
        "┃  ◈ Account & session management\n"
        "┃  ◈ Group administration & utilities\n"
        "┃  ◈ Shayari, replies & content tools\n"
        "┃  ◈ Automation & profile controls\n"
        "┗  ◈ Detailed command documentation\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"<i>{html.escape(to_small_caps('Designed and maintained by Aadi'))}</i>\n"
        "<i>Select a module below to get started.</i>"
    )

def build_commands_keyboard() -> InlineKeyboardMarkup:
    ordered_keys = [
        "spam", "tspam", "raid",
        "sraid", "replyraid", "tagging",
        "welcome", "moderation", "targeting", "fun",
        "customization", "clone", "general",
        "admin", "sd", "broadcast",
        "antisafe", "approve", "craid",
        "autoreply", "clearall", "zup",
    ]
    for key in CATEGORIES:
        if key not in ordered_keys:
            ordered_keys.append(key)

    rows: list[list[InlineKeyboardButton]] = []
    current_row: list[InlineKeyboardButton] = []

    for key in ordered_keys:
        label, _ = CATEGORIES[key]
        current_row.append(_make_btn(label, callback_data=f"cat:{key}"))
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []

    if current_row:
        rows.append(current_row)

    rows.append([
        _make_btn("◈ OWNER", callback_data="start:owner"),
        _make_btn(
            "✉ SUPPORT",
            url=SUPPORT_URL if SUPPORT_URL else None,
            callback_data=None if SUPPORT_URL else "start:support",
        ),
    ])
    rows.append([
        _make_btn("↩️ BACK", callback_data="start:back"),
    ])
    return InlineKeyboardMarkup(rows)


def build_commands_text() -> str:
    header = to_small_caps("COMMAND LIBRARY")
    sub = to_small_caps("SELECT A CATEGORY TO VIEW DETAILS")
    return (
        "╭━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
        f"       <b>⌘ {html.escape(header)}</b>\n"
        "╰━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╯\n"
        f"<i>{html.escape(sub)}</i>\n\n"
        "<b>DOCUMENTATION</b>\n"
        "Choose a module to view its available commands,\n"
        "syntax, usage notes and examples.\n\n"
        "<b>QUICK GUIDE</b>\n"
        "◈ Select any category below\n"
        "◈ Read the command format before using it\n"
        "◈ Use tools only in chats where you have permission\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "<i>AADI USERBOT  •  COMMAND REFERENCE</i>"
    )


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
    title = to_small_caps("ADMIN PANEL · POOL MANAGER")
    stats_lines = [
        f"• <code>{html.escape(label)}</code>: <code>{store.count_items(pool_key)}</code>"
        for pool_key, label in POOLS.items()
    ]
    return (
        "╭━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
        f"       <b>⚙ {html.escape(title)}</b>\n"
        "╰━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
        "<b>CONTENT DATABASE</b>\n"
        "Manage saved text pools from this panel.\n\n"
        "<b>POOL STATISTICS</b>\n"
        + "\n".join(stats_lines)
        + "\n\n<b>AVAILABLE ACTIONS</b>\n"
        "◈ Add new entries to a pool\n"
        "◈ Review the latest saved entries\n"
        "◈ Delete an entry by its ID\n\n"
        "<i>Restricted panel • Authorised owner only</i>"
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
    try:
        await query.edit_message_text(
            text=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )
    except BadRequest as exc:
        if "Message is not modified" not in str(exc):
            logger.warning("Failed to edit message: %s", exc)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    user = update.effective_user
    await update.message.reply_text(
        text=build_start_text(user),
        reply_markup=build_start_keyboard(),
        parse_mode=ParseMode.HTML,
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
        await safe_edit_message(
            query,
            text=build_commands_text(),
            reply_markup=build_commands_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return

    if data in ("start:back", "cmd:back"):
        if user:
            PENDING_ADMIN_STATE.pop(user.id, None)
            await _cleanup_pending_client(user.id)
        target_text = build_start_text(user) if data == "start:back" else build_commands_text()
        target_kb = build_start_keyboard() if data == "start:back" else build_commands_keyboard()
        await safe_edit_message(
            query,
            text=target_text,
            reply_markup=target_kb,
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
            "╭━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            "          <b>◈ OWNER PROFILE</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            "<b>OWNER WAS HIDDEN</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "The owner's personal identity and direct\n"
            "contact details are intentionally private.\n\n"
            "<b>PROJECT INFORMATION</b>\n"
            "◈ Project  <code>Aadi Userbot</code>\n"
            "◈ Privacy  <code>Protected</code>\n"
            "◈ Access   <code>Restricted</code>\n\n"
            "<i>Thank you for respecting the owner's privacy.</i>"
        )
        await safe_edit_message(query, text=text, reply_markup=build_detail_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "start:support":
        text = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            "             <b>✉ SUPPORT DESK</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            "Need help with setup or command usage?\n"
            "Use the support group to get assistance.\n\n"
            + ("<i>Support link is not configured yet.</i>" if not SUPPORT_URL else "<i>Use the Support button to open the group.</i>")
        )
        await safe_edit_message(query, text=text, reply_markup=build_detail_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "start:login":
        if user:
            await _cleanup_pending_client(user.id)
            PENDING_LOGIN_STATE[user.id] = {"step": "await_phone"}
        text = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            "          <b>↗ ACCOUNT CONNECTION</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            "<b>STEP 01  •  PHONE NUMBER</b>\n"
            "Send your number with the country code.\n"
            "Example: <code>+91XXXXXXXXXX</code>\n\n"
            "<b>STEP 02  •  VERIFICATION</b>\n"
            "Enter the Telegram login code when prompted.\n"
            "If enabled, your 2-step verification password\n"
            "will be requested in the next step.\n\n"
            "<i>Never share your OTP or 2FA password with anyone.</i>"
        )
        await safe_edit_message(query, text=text, reply_markup=build_detail_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "start:logout":
        if user:
            await stop_session_for_user(user.id, delete_db=True)
        msg = "Your saved session has been stopped and removed."
        await safe_edit_message(
            query,
            text=(
                "╭━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
                "            <b>⇥ ACCOUNT DISCONNECTED</b>\n"
                "╰━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
                f"{msg}\n\n"
                "<i>You can connect your account again at any time.</i>"
            ),
            reply_markup=build_detail_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return


def create_bot_application() -> Application:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable set nahi hai.")

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_input_router))
    return app
