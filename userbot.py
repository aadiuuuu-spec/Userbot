import asyncio
import json
import logging
import math
import os
import random
import re
import time

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession
from telethon.tl.functions.account import UpdateProfileRequest
from telethon.tl.functions.channels import EditBannedRequest, InviteToChannelRequest
from telethon.tl.functions.messages import SendReactionRequest
from telethon.tl.functions.photos import DeletePhotosRequest, GetUserPhotosRequest, UploadProfilePhotoRequest
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import ChatBannedRights, InputPhoto, ReactionEmoji, User

from config import ADMIN_IDS, API_HASH, API_ID, CMD_PREFIX, OWNER_ID, OWNER_USERNAME, SESSION_STRING
from data import to_small_caps
from shayari_store import ShayariStore

logger = logging.getLogger(__name__)
store = ShayariStore()

START_TIME = time.monotonic()

ACTIVE_TASKS: dict[str, list[asyncio.Task]] = {
    "spam": [],
    "raid": [],
    "tagall": [],
}
SRAID_TASKS: dict[int, asyncio.Task] = {}
REPLY_RAID_TARGETS: dict[tuple[int, int], int | None] = {}
REPLY_RAID_TAGS: dict[tuple[int, int], str] = {}
AUTO_REACT_TARGETS: dict[tuple[int, int], str] = {}


def _target_file_for(owner_key: int) -> str:
    return f"targets_{owner_key}.json"


def _load_targets(owner_key: int) -> dict[str, list[str]]:
    path = _target_file_for(owner_key)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)
    except Exception:
        return {}


def _save_targets(owner_key: int, targets: dict[str, list[str]]) -> None:
    path = _target_file_for(owner_key)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(targets, file, indent=4)


def _is_user_targeted_anywhere(targets: dict[str, list[str]], user_id: str) -> bool:
    return any(user_id in user_ids for user_ids in targets.values())


def _box(title: str, rows: list[tuple[str, str]], footer: str | None = None) -> str:
    """Consistent compact response layout for status and account commands."""
    heading = to_small_caps(title.strip().upper())
    lines = [f"**✦ {heading}**"]
    for key, value in rows:
        lines.append(f"**{to_small_caps(key.strip().upper())}**  ·  {value}")
    if footer:
        lines.extend(["", footer])
    return "\n".join(lines)


async def _reply_temp(event, *args, **kwargs):
    """Keep command results visible; the outgoing command itself is auto-removed."""
    return await event.reply(*args, **kwargs)


def _format_user_tag(user) -> str:
    if not user:
        return ""
    uname = getattr(user, "username", None)
    if uname:
        return f"@{uname}"
    first = (getattr(user, "first_name", None) or "").strip() or "User"
    uid = getattr(user, "id", None)
    if uid:
        return f"[{first}](tg://user?id={uid})"
    return first


APPROVED_DMS: set[tuple[int, int]] = set()
ANTISAFE_ENABLED: dict[int, bool] = {}
AUTOREPLY_MSG: dict[int, str] = {}
WELCOME_MSG: dict[int, str] = {}
SUDO_USERS: set[int] = set(ADMIN_IDS)
PENDING_CLEARALL: dict[int, float] = {}
ZUP_STATUS: dict[int, bool] = {}

ACTIVE_CLIENTS: dict[int, TelegramClient] = {}
CLIENT_LOCKS: dict[int, asyncio.Lock] = {}
_MANAGER_LOCK = asyncio.Lock()

JOKES = [
    "Programmer ka breakup kyon hua? Kyunki usne 'commit' kiya par 'push' karna bhool gaya!",
    "Server down ho toh chai aur cold coffee dono zaroori hain.",
    "Bug feature tab ban jata hai jab deadline sir par ho.",
]


def _prefix() -> str:
    return re.escape(CMD_PREFIX or ".")


def _is_authorized(sender_id: int | None, self_id: int | None) -> bool:
    if not sender_id:
        return False
    if self_id and sender_id == self_id:
        return True
    if OWNER_ID and sender_id == OWNER_ID:
        return True
    return sender_id in SUDO_USERS or sender_id in ADMIN_IDS


def _format_uptime(seconds: float) -> str:
    mins, sec = divmod(int(seconds), 60)
    hrs, mins = divmod(mins, 60)
    days, hrs = divmod(hrs, 24)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hrs:
        parts.append(f"{hrs}h")
    if mins:
        parts.append(f"{mins}m")
    parts.append(f"{sec}s")
    return " ".join(parts)


async def _resolve_target_user(client: TelegramClient, event, arg: str | None = None):
    if arg:
        m_id = re.search(r"tg://user\?id=(\d+)", arg)
        if m_id:
            return await client.get_entity(int(m_id.group(1)))
        for tok in arg.strip().split():
            cleaned = tok.strip().rstrip(",;:")
            if cleaned.startswith("@") and len(cleaned) > 1:
                try:
                    return await client.get_entity(cleaned)
                except Exception:
                    pass
    if event.is_reply:
        reply = await event.get_reply_message()
        if reply and reply.sender_id:
            return await client.get_entity(reply.sender_id)
    if arg:
        for tok in arg.strip().split():
            cleaned = tok.strip().rstrip(",;:")
            if cleaned.lstrip("-").isdigit():
                try:
                    return await client.get_entity(int(cleaned))
                except Exception:
                    pass
    return None


async def _resolve_target_chat(client: TelegramClient, event, token: str | None = None):
    if token:
        cleaned = token.strip()
        if cleaned.lstrip("-").isdigit():
            return await client.get_entity(int(cleaned))
        if cleaned.startswith("@") or cleaned.startswith("https://t.me/") or cleaned.startswith("http://t.me/"):
            return await client.get_entity(cleaned)
    return await event.get_input_chat()


def _parse_duration(token: str | None) -> tuple[int, ChatBannedRights]:
    rights = ChatBannedRights(
        until_date=None,
        send_messages=True,
        send_media=True,
        send_stickers=True,
        send_gifs=True,
        send_games=True,
        send_inline=True,
        embed_links=True,
    )
    if not token:
        return 0, rights

    m = re.fullmatch(r"(\d+)([smhdSMHD])", token.strip())
    if not m:
        return 0, rights

    val = int(m.group(1))
    unit = m.group(2).lower()
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    until = int(time.time()) + val * mult
    timed_rights = ChatBannedRights(
        until_date=until,
        send_messages=True,
        send_media=True,
        send_stickers=True,
        send_gifs=True,
        send_games=True,
        send_inline=True,
        embed_links=True,
    )
    return until, timed_rights


def _register_handlers(client: TelegramClient, owner_key: int) -> None:
    pfx = _prefix()
    self_holder: dict[str, int | None] = {"id": None}
    targets = _load_targets(owner_key)

    async def refresh_self_id() -> int | None:
        """Cache the Telegram account ID used by command authorization."""
        if self_holder["id"] is None:
            me = await client.get_me()
            self_holder["id"] = me.id if me else None
        return self_holder["id"]

    # Automatically remove the owner's outgoing dot-command message after handlers
    # have had time to read it. Bot replies and command results are left untouched.
    @client.on(events.NewMessage(
        outgoing=True,
        pattern=rf"^{pfx}[A-Za-z][A-Za-z0-9_]*(?:\s|$)"
    ))
    async def delete_outgoing_command_message(event):
        async def _delete_command():
            await asyncio.sleep(1.5)
            try:
                await event.delete()
            except Exception as exc:
                logger.debug("Could not auto-delete command message %s: %s", event.id, exc)
        asyncio.create_task(_delete_command())

    # ==========================================
    # Target System (.t, .r, .targets)
    # ==========================================

    @client.on(events.NewMessage(pattern=rf"^{pfx}t(?:\s+(.+))?$"))
    async def cmd_target_add(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        if not event.is_group:
            await _reply_temp(event,"❌ This command can only be used in a group.")
            return

        prefix_str = CMD_PREFIX or "."
        arg = event.pattern_match.group(1)
        user = await _resolve_target_user(client, event, arg)
        if not user or not isinstance(user, User):
            await _reply_temp(event,
                "❌ User not found.\n\n"
                "Use:\n"
                f"`{prefix_str}t @username`\n\n"
                "Or reply to a user's message with:\n"
                f"`{prefix_str}t`"
            )
            return

        chat_id = str(event.chat_id)
        user_id = str(user.id)

        if chat_id not in targets:
            targets[chat_id] = []

        if user_id in targets[chat_id]:
            await _reply_temp(event,"⚠️ This user is already targeted.")
            return

        targets[chat_id].append(user_id)
        _save_targets(owner_key, targets)

        name = user.first_name or "Unknown User"
        username_text = f"@{user.username}" if user.username else "No username"

        await _reply_temp(event,
            "🎯 Target Started\n\n"
            f"User: {name}\n"
            f"Username: {username_text}\n"
            f"User ID: {user.id}\n\n"
            "New messages from this user in this group and in DM will be automatically deleted."
        )

    @client.on(events.NewMessage(pattern=rf"^{pfx}r(?:\s+(.+))?$"))
    async def cmd_target_release(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        if not event.is_group:
            await _reply_temp(event,"❌ This command can only be used in a group.")
            return

        prefix_str = CMD_PREFIX or "."
        arg = event.pattern_match.group(1)
        user = await _resolve_target_user(client, event, arg)
        if not user or not isinstance(user, User):
            await _reply_temp(event,
                "❌ Target user not found.\n\n"
                "Use:\n"
                f"`{prefix_str}r @username`\n\n"
                "Or reply to the user's message with:\n"
                f"`{prefix_str}r`"
            )
            return

        chat_id = str(event.chat_id)
        user_id = str(user.id)

        if chat_id not in targets:
            await _reply_temp(event,"⚠️ This group has no targeted users.")
            return

        if user_id not in targets[chat_id]:
            await _reply_temp(event,"⚠️ This user is not currently targeted.")
            return

        targets[chat_id].remove(user_id)
        if not targets[chat_id]:
            del targets[chat_id]

        _save_targets(owner_key, targets)

        name = user.first_name or "Unknown User"
        username_text = f"@{user.username}" if user.username else "No username"

        await _reply_temp(event,
            "✅ Target Released\n\n"
            f"User: {name}\n"
            f"Username: {username_text}\n"
            f"User ID: {user.id}\n\n"
            "This user is no longer being targeted in this group."
        )

    @client.on(events.NewMessage(pattern=rf"^{pfx}targets(?:\s|$)"))
    async def cmd_target_list(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        if not event.is_group:
            await event.reply("❌ This command can only be used in a group.")
            return

        chat_id = str(event.chat_id)
        if chat_id not in targets or not targets[chat_id]:
            await event.reply("🎯 No users are currently targeted in this group.")
            return

        result = ["🎯 Current Targets\n"]
        for user_id in targets[chat_id]:
            try:
                user = await client.get_entity(int(user_id))
                username_text = f"@{user.username}" if user.username else "No username"
                result.append(f"• {user.first_name or 'Unknown'} ({username_text}) — {user.id}")
            except Exception:
                result.append(f"• Unknown User — {user_id}")

        await event.reply("\n".join(result))

    # ==========================================
    # Existing Userbot Commands
    # ==========================================

    @client.on(events.NewMessage(pattern=rf"^{pfx}ping(?:\s|$)"))
    async def cmd_ping(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        t0 = time.perf_counter()
        msg = await event.reply("Pinging...")
        ms = round((time.perf_counter() - t0) * 1000, 2)
        custom_owner = store.get_setting(f"owner_name:{owner_key}", OWNER_USERNAME)
        custom_emoji = store.get_setting(f"ping_emoji:{owner_key}", "⚡")
        emoji_part = f" {custom_emoji}" if custom_emoji else ""
        await msg.edit(f"{emoji_part} Pong! `{ms} ms` | Owner: `@{custom_owner}`".strip())

    @client.on(events.NewMessage(pattern=rf"^{pfx}uptime(?:\s|$)"))
    async def cmd_uptime(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        await _reply_temp(event,_box("Runtime Status", [("Uptime", f"`{_format_uptime(time.monotonic() - START_TIME)}`")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}info(?:\s+(.+))?$"))
    async def cmd_info(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        arg = event.pattern_match.group(1)
        try:
            entity = await _resolve_target_user(client, event, arg) or await event.get_chat()
            uid = getattr(entity, "id", None)
            title = (
                getattr(entity, "title", None)
                or " ".join(filter(None, [getattr(entity, "first_name", None), getattr(entity, "last_name", None)]))
                or "Unknown"
            )
            uname = getattr(entity, "username", None)
            rows = [("Name / Title", f"`{title}`"), ("ID", f"`{uid}`")]
            if uname:
                rows.append(("Username", f"`@{uname}`"))
            await event.reply(_box("Entity Info", rows))
        except Exception as exc:
            await event.reply(_box("Info Error", [("Reason", f"`{exc}`")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}logout(?:\s|$)"))
    async def cmd_logout(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        await _reply_temp(event,_box("Session Logout", [("Status", "Logging out and removing saved session...")]))
        await stop_session_for_user(owner_key, delete_db=True)

    @client.on(events.NewMessage(pattern=rf"^{pfx}spam(?:\s+(.+))?$"))
    async def cmd_spam(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        raw = (event.pattern_match.group(1) or "").strip()
        parts = raw.split()
        if len(parts) < 2 or not parts[0].isdigit():
            await _reply_temp(event,"Usage: `.spam <count> [chatid] <message> [@username]`")
            return

        count = min(int(parts[0]), 200)
        idx = 1
        target_chat = await event.get_input_chat()
        if idx < len(parts) and (parts[idx].lstrip("-").isdigit() or parts[idx].startswith("@")):
            target_chat = await _resolve_target_chat(client, event, parts[idx])
            idx += 1

        text = " ".join(parts[idx:]).strip()
        if not text:
            await _reply_temp(event,"⚠️ Message text missing hai.")
            return

        async def _run_spam():
            try:
                for _ in range(count):
                    await client.send_message(target_chat, text)
                    await asyncio.sleep(0.35)
            except asyncio.CancelledError:
                pass
            except FloodWaitError as fw:
                await asyncio.sleep(fw.seconds + 1)
            except Exception as exc:
                logger.warning("Spam error: %s", exc)

        task = asyncio.create_task(_run_spam())
        ACTIVE_TASKS["spam"].append(task)
        await _reply_temp(event,_box("Task Started", [("Mode", "Message delivery"), ("Count", f"`{count}`"), ("Reminder", "Use only with consent; avoid unsolicited bulk messages.")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}tspam(?:\s+(.+))?$"))
    async def cmd_tspam(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        raw = (event.pattern_match.group(1) or "").strip()
        parts = raw.split()
        if len(parts) < 3 or not parts[0].isdigit():
            await _reply_temp(event,"Usage: `.tspam <time> [chatid/@username] <count> <message>`")
            return

        delay = max(1, int(parts[0]))
        idx = 1
        target_chat = await event.get_input_chat()
        if idx < len(parts) and (parts[idx].lstrip("-").isdigit() or parts[idx].startswith("@")):
            target_chat = await _resolve_target_chat(client, event, parts[idx])
            idx += 1

        if idx >= len(parts) or not parts[idx].isdigit():
            await _reply_temp(event,"⚠️ `<count>` integer hona chahiye.")
            return

        count = min(int(parts[idx]), 200)
        text = " ".join(parts[idx + 1 :]).strip()
        if not text:
            await _reply_temp(event,"⚠️ Message missing hai.")
            return

        async def _run_tspam():
            try:
                for i in range(count):
                    await client.send_message(target_chat, text)
                    if i < count - 1:
                        await asyncio.sleep(delay)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.warning("Timed spam error: %s", exc)

        task = asyncio.create_task(_run_tspam())
        ACTIVE_TASKS["spam"].append(task)
        await _reply_temp(event,_box("Scheduled Task", [("Count", f"`{count}`"), ("Interval", f"`{delay}s`"), ("Reminder", "Use only for opt-in notifications.")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}stopspam(?:\s+(.+))?$"))
    async def cmd_stopspam(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        cancelled = 0
        for t in ACTIVE_TASKS["spam"]:
            if not t.done():
                t.cancel()
                cancelled += 1
        ACTIVE_TASKS["spam"] = [t for t in ACTIVE_TASKS["spam"] if not t.done()]
        await _reply_temp(event,f"🛑 Stopped `{cancelled}` spam task(s).")

    @client.on(events.NewMessage(pattern=rf"^{pfx}(?:raid|rd)(?:\s+(.+))?$"))
    async def cmd_raid(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        parts = (event.pattern_match.group(1) or "").strip().split()
        if not parts or not parts[0].isdigit():
            await _reply_temp(event,"Usage: `.raid <count> [chatid] [@username]`")
            return

        count = min(int(parts[0]), 200)
        target_chat = await event.get_input_chat()
        mention = ""
        for p in parts[1:]:
            if p.lstrip("-").isdigit() or p.startswith("@") or p.startswith("https://t.me/"):
                if p.startswith("@"):
                    try:
                        u = await client.get_entity(p)
                        tag = _format_user_tag(u)
                        if tag:
                            mention = f"{tag} "
                    except Exception:
                        mention = f"{p} "
                elif len(p) <= 12 and p.isdigit():
                    try:
                        u = await client.get_entity(int(p))
                        tag = _format_user_tag(u)
                        if tag:
                            mention = f"{tag} "
                    except Exception:
                        target_chat = await _resolve_target_chat(client, event, p)
                else:
                    target_chat = await _resolve_target_chat(client, event, p)
            else:
                mention = f"{p} "

        if not mention and event.is_reply:
            rep = await event.get_reply_message()
            if rep and rep.sender_id:
                try:
                    u = await client.get_entity(rep.sender_id)
                    mention = f"{_format_user_tag(u)} "
                except Exception:
                    mention = f"[User](tg://user?id={rep.sender_id}) "

        async def _run_raid():
            try:
                for _ in range(count):
                    line = store.get_random_item("raid") or "Raid line pool khali hai (.admin se add karein)."
                    await client.send_message(target_chat, f"{mention}{line}".strip(), link_preview=False)
                    await asyncio.sleep(0.4)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.warning("Raid error: %s", exc)

        task = asyncio.create_task(_run_raid())
        ACTIVE_TASKS["raid"].append(task)
        await _reply_temp(event,_box("Content Sequence", [("Count", f"`{count}`"), ("Source", "Configured text pool"), ("Reminder", "Do not target or disrupt other users.")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}stopraid(?:\s+(.+))?$"))
    async def cmd_stopraid(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        cancelled = 0
        for t in ACTIVE_TASKS["raid"]:
            if not t.done():
                t.cancel()
                cancelled += 1
        ACTIVE_TASKS["raid"] = [t for t in ACTIVE_TASKS["raid"] if not t.done()]
        await _reply_temp(event,f"🛑 Stopped `{cancelled}` raid task(s).")

    @client.on(events.NewMessage(pattern=rf"^{pfx}(?:sraid|srd)(?:\s+(.+))?$"))
    async def cmd_sraid(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        parts = (event.pattern_match.group(1) or "").strip().split()
        if not parts or not parts[0].isdigit():
            await _reply_temp(event,"Usage: `.sraid <count> [username/userid]`")
            return
        count = min(int(parts[0]), 200)
        target_arg = parts[1] if len(parts) > 1 else None
        target_user = await _resolve_target_user(client, event, target_arg)
        formatted_tag = _format_user_tag(target_user)
        prefix_txt = f"{formatted_tag} " if formatted_tag else ""
        chat_id = event.chat_id

        old = SRAID_TASKS.get(chat_id)
        if old and not old.done():
            old.cancel()

        async def _run_sraid():
            try:
                for _ in range(count):
                    line = (
                        store.get_random_item("sraid")
                        or store.get_random_item("shayari")
                        or "Shayari pool khali hai."
                    )
                    await client.send_message(chat_id, f"{prefix_txt}{line}".strip())
                    await asyncio.sleep(0.5)
            except asyncio.CancelledError:
                pass

        SRAID_TASKS[chat_id] = asyncio.create_task(_run_sraid())
        await _reply_temp(event,_box("Shayari Sequence", [("Count", f"`{count}`"), ("Source", "Shayari pool")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}stopsraid(?:\s|$)"))
    async def cmd_stopsraid(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        task = SRAID_TASKS.pop(event.chat_id, None)
        if task and not task.done():
            task.cancel()
            await _reply_temp(event,"🛑 Shayari raid stopped.")
        else:
            await _reply_temp(event,"ℹ️ Koi active shayari raid nahi mila.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}(?:replyraid|replyrd|sreplyrd)(?:\s+(.+))?$"))
    async def cmd_replyraid_on(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        raw_arg = (event.pattern_match.group(1) or "").strip()
        tokens = raw_arg.split() if raw_arg else []
        limit_count: int | None = None
        target_arg: str | None = None

        if tokens and tokens[0].isdigit():
            limit_count = max(1, min(int(tokens[0]), 200))
            if len(tokens) > 1:
                target_arg = tokens[1]
        elif tokens:
            target_arg = tokens[0]
            if len(tokens) > 1 and tokens[1].isdigit():
                limit_count = max(1, min(int(tokens[1]), 200))

        target = await _resolve_target_user(client, event, target_arg)
        if not target:
            await _reply_temp(event,"⚠️ User par reply karein ya username/ID dein. Usage: `.replyraid <count> [@user/ID]`")
            return

        key = (event.chat_id, target.id)
        tag = _format_user_tag(target)
        REPLY_RAID_TARGETS[key] = limit_count
        REPLY_RAID_TAGS[key] = tag
        count_label = f"`{limit_count}` messages" if limit_count is not None else "Unlimited"
        await _reply_temp(event,
            _box(
                "Reply Raid",
                [("Target", tag), ("Messages", count_label), ("Stop With", f"`{CMD_PREFIX or '.'}dreplyraid`")],
            ),
            link_preview=False,
        )

    @client.on(events.NewMessage(pattern=rf"^{pfx}dreplyraid(?:\s+(.+))?$"))
    async def cmd_replyraid_off(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        arg = event.pattern_match.group(1)
        target = await _resolve_target_user(client, event, arg)
        if not target:
            await _reply_temp(event,_box("Reply Raid", [("Status", "Please reply to a user or provide `@username` / ID.")]))
            return
        key = (event.chat_id, target.id)
        REPLY_RAID_TARGETS.pop(key, None)
        REPLY_RAID_TAGS.pop(key, None)
        await _reply_temp(event,
            _box("Reply Raid Stopped", [("Target", _format_user_tag(target)), ("Status", "Disabled")]),
            link_preview=False,
        )

    @client.on(events.NewMessage(pattern=rf"^{pfx}ar(?:\s+(.+))?$"))
    async def cmd_autoreact_on(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        raw = (event.pattern_match.group(1) or "").strip()
        target = await _resolve_target_user(client, event, raw)
        if not target:
            await _reply_temp(event,
                _box("Auto-React", [("Status", "Reply to a user or mention `@username` with an emoji.")], f"Usage: `{CMD_PREFIX or '.'}ar 🤣`")
            )
            return

        cleaned = re.sub(r"tg://user\?id=\d+", "", raw)
        tokens = [
            t
            for t in cleaned.split()
            if not t.startswith("@") and not t.lstrip("-").isdigit()
        ]
        emoji = (tokens[-1] if tokens else "🤣").strip()
        if not emoji:
            emoji = "🤣"

        key = (event.chat_id, target.id)
        AUTO_REACT_TARGETS[key] = emoji
        await _reply_temp(event,
            _box(
                "Auto-React",
                [
                    ("Target", f"{_format_user_tag(target)} (`{target.id}`)"),
                    ("Emoji", emoji),
                    ("Stop With", f"`{CMD_PREFIX or '.'}stopar`"),
                ],
            ),
            link_preview=False,
        )

    @client.on(events.NewMessage(pattern=rf"^{pfx}stopar(?:\s+(.+))?$"))
    async def cmd_autoreact_off(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        arg = event.pattern_match.group(1)
        target = await _resolve_target_user(client, event, arg)
        if target:
            key = (event.chat_id, target.id)
            AUTO_REACT_TARGETS.pop(key, None)
            await _reply_temp(event,
                _box("Auto-React Stopped", [("Target", f"{_format_user_tag(target)} (`{target.id}`)"), ("Status", "Disabled")]),
                link_preview=False,
            )
            return

        chat_keys = [k for k in AUTO_REACT_TARGETS if k[0] == event.chat_id]
        for k in chat_keys:
            AUTO_REACT_TARGETS.pop(k, None)
        await _reply_temp(event,
            _box("Auto-React Stopped", [("Chat Targets Cleared", f"`{len(chat_keys)}`"), ("Status", "Disabled")])
        )

    @client.on(events.NewMessage(pattern=rf"^{pfx}tagall(?:\s+(.+))?$"))
    async def cmd_tagall(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        custom_arg = (event.pattern_match.group(1) or "").strip()
        chat = await event.get_chat()

        default_tagall_lines = [
            "Aapki yaad aa gye babu 💫",
            "Aapko koi yaad kar rha 😋",
            "Kitna soo rhe aap 👀",
            "Kya chal raha hai aajkal ✨",
            "Online aao jaldi se 💬",
            "Chai pi li ya abhi baaki hai ☕",
        ]

        def _format_small_caps_line(raw_line: str) -> str:
            parts = re.split(r"(\[[^\]]+\]\([^)]+\))", raw_line)
            out = []
            for part in parts:
                if not part:
                    continue
                if re.fullmatch(r"\[[^\]]+\]\([^)]+\)", part):
                    out.append(part)
                else:
                    out.append(to_small_caps(part))
            return "".join(out)

        async def _run_tagall():
            try:
                lines_pool = list(default_tagall_lines)
                random.shuffle(lines_pool)
                line_idx = 0

                def _next_line() -> str:
                    nonlocal line_idx
                    chosen = lines_pool[line_idx % len(lines_pool)]
                    line_idx += 1
                    combined = f"{custom_arg} — {chosen}" if custom_arg else chosen
                    return _format_small_caps_line(combined)

                mentions = []
                async for user in client.iter_participants(chat, limit=200):
                    if user.bot or user.deleted:
                        continue
                    tag = _format_user_tag(user)
                    mentions.append(tag)
                    if len(mentions) == 5:
                        msg_line = _next_line()
                        await client.send_message(chat, f"{msg_line}\n" + " ".join(mentions), link_preview=False)
                        mentions = []
                        await asyncio.sleep(1.5)
                if mentions:
                    msg_line = _next_line()
                    await client.send_message(chat, f"{msg_line}\n" + " ".join(mentions), link_preview=False)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.warning("Tagall error: %s", exc)

        task = asyncio.create_task(_run_tagall())
        ACTIVE_TASKS["tagall"].append(task)
        await _reply_temp(event,
            _box(
                "Tagall Started",
                [("Style", "Small Caps"), ("Lines", "Friendly Tagall"), ("Stop With", f"`{CMD_PREFIX or '.'}stoptagall`")],
            )
        )

    @client.on(events.NewMessage(pattern=rf"^{pfx}stoptagall(?:\s+(.+))?$"))
    async def cmd_stoptagall(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        cancelled = 0
        for t in ACTIVE_TASKS["tagall"]:
            if not t.done():
                t.cancel()
                cancelled += 1
        ACTIVE_TASKS["tagall"] = [t for t in ACTIVE_TASKS["tagall"] if not t.done()]
        await _reply_temp(event,f"🛑 Stopped `{cancelled}` tagall task(s).")

    @client.on(events.NewMessage(pattern=rf"^{pfx}setwlcm(?:\s+(.+))?$"))
    async def cmd_setwlcm(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        msg = (event.pattern_match.group(1) or "").strip()
        if not msg:
            await _reply_temp(event,"Usage: `.setwlcm <message>`")
            return
        WELCOME_MSG[event.chat_id] = msg
        await _reply_temp(event,_box("Welcome Settings", [("Status", "Enabled"), ("Scope", "Current group")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}stopwlcm(?:\s|$)"))
    async def cmd_stopwlcm(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        WELCOME_MSG.pop(event.chat_id, None)
        await _reply_temp(event,_box("Welcome Settings", [("Status", "Disabled")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}wlcmmssg(?:\s|$)"))
    async def cmd_wlcmmssg(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        msg = WELCOME_MSG.get(event.chat_id)
        await event.reply(f"🎉 Current welcome:\n`{msg}`" if msg else "ℹ️ Is chat mein welcome message set nahi hai.")

    @client.on(events.ChatAction())
    async def on_chat_action(event):
        if event.user_joined or event.user_added:
            wlcm = WELCOME_MSG.get(event.chat_id)
            if wlcm:
                await event.reply(wlcm)

    @client.on(events.NewMessage(pattern=rf"^{pfx}ban(?:\s+(.+))?$"))
    async def cmd_ban(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        arg = event.pattern_match.group(1)
        user = await _resolve_target_user(client, event, arg)
        if not user:
            await _reply_temp(event,"⚠️ User par reply karein ya `@username` dein.")
            return
        try:
            rights = ChatBannedRights(until_date=None, view_messages=True)
            await client(EditBannedRequest(event.chat_id, user.id, rights))
            await _reply_temp(event,f"🚫 Banned `{user.id}`.")
        except Exception as exc:
            await _reply_temp(event,f"❌ Ban failed: `{exc}`")

    @client.on(events.NewMessage(pattern=rf"^{pfx}unban(?:\s+(.+))?$"))
    async def cmd_unban(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        arg = event.pattern_match.group(1)
        user = await _resolve_target_user(client, event, arg)
        if not user:
            await _reply_temp(event,"⚠️ User par reply karein ya `@username` dein.")
            return
        try:
            rights = ChatBannedRights(until_date=None, view_messages=False)
            await client(EditBannedRequest(event.chat_id, user.id, rights))
            await _reply_temp(event,f"✅ Unbanned `{user.id}`.")
        except Exception as exc:
            await _reply_temp(event,f"❌ Unban failed: `{exc}`")

    @client.on(events.NewMessage(pattern=rf"^{pfx}mute(?:\s+(.+))?$"))
    async def cmd_mute(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        parts = (event.pattern_match.group(1) or "").strip().split()
        user_arg = parts[0] if parts and not re.fullmatch(r"\d+[smhdSMHD]", parts[0]) else None
        dur_arg = next((p for p in parts if re.fullmatch(r"\d+[smhdSMHD]", p)), None)
        user = await _resolve_target_user(client, event, user_arg)
        if not user:
            await _reply_temp(event,"⚠️ User par reply karein ya `@username` dein.")
            return
        _, rights = _parse_duration(dur_arg)
        try:
            await client(EditBannedRequest(event.chat_id, user.id, rights))
            await _reply_temp(event,f"🔇 Muted `{user.id}`" + (f" for `{dur_arg}`." if dur_arg else "."))
        except Exception as exc:
            await _reply_temp(event,f"❌ Mute failed: `{exc}`")

    @client.on(events.NewMessage(pattern=rf"^{pfx}unmute(?:\s+(.+))?$"))
    async def cmd_unmute(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        arg = event.pattern_match.group(1)
        user = await _resolve_target_user(client, event, arg)
        if not user:
            await _reply_temp(event,"⚠️ User par reply karein ya `@username` dein.")
            return
        try:
            rights = ChatBannedRights(until_date=None, send_messages=False)
            await client(EditBannedRequest(event.chat_id, user.id, rights))
            await _reply_temp(event,f"🔊 Unmuted `{user.id}`.")
        except Exception as exc:
            await _reply_temp(event,f"❌ Unmute failed: `{exc}`")

    @client.on(events.NewMessage(pattern=rf"^{pfx}kick(?:\s+(.+))?$"))
    async def cmd_kick(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        arg = event.pattern_match.group(1)
        user = await _resolve_target_user(client, event, arg)
        if not user:
            await _reply_temp(event,"⚠️ User par reply karein ya `@username` dein.")
            return
        try:
            await client.kick_participant(event.chat_id, user.id)
            await _reply_temp(event,f"👢 Kicked `{user.id}`.")
        except Exception as exc:
            await _reply_temp(event,f"❌ Kick failed: `{exc}`")

    @client.on(events.NewMessage(pattern=rf"^{pfx}clear(?:\s+(\d+))?$"))
    async def cmd_clear(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        count = min(int(event.pattern_match.group(1) or "10"), 100)
        ids = [m.id async for m in client.iter_messages(event.chat_id, limit=count + 1)]
        await client.delete_messages(event.chat_id, ids)
        done = await _reply_temp(event,f"🧹 Deleted `{len(ids)}` messages.")
        await asyncio.sleep(2)
        await done.delete()

    @client.on(events.NewMessage(pattern=rf"^{pfx}rmall(?:\s|$)"))
    async def cmd_rmall(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        removed = 0
        rights = ChatBannedRights(until_date=None, view_messages=True)
        async for p in client.iter_participants(event.chat_id, limit=200):
            if p.id == self_id or getattr(p, "bot", False):
                continue
            try:
                await client(EditBannedRequest(event.chat_id, p.id, rights))
                removed += 1
                await asyncio.sleep(0.3)
            except Exception:
                pass
        await _reply_temp(event,f"🗑️ Removed `{removed}` members.")

    @client.on(events.NewMessage(pattern=rf"^/invall(?:\s+(.+))?$"))
    async def cmd_invall(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        src = (event.pattern_match.group(1) or "").strip()
        if not src:
            await _reply_temp(event,"Usage: `/invall <group_link/@username>`")
            return
        added = 0
        try:
            src_entity = await client.get_entity(src)
            dst_entity = await client.get_input_entity(event.chat_id)
            async for u in client.iter_participants(src_entity, limit=100):
                if u.bot or u.deleted:
                    continue
                try:
                    await client(InviteToChannelRequest(channel=dst_entity, users=[u.id]))
                    added += 1
                    await asyncio.sleep(1.0)
                except Exception:
                    pass
            await _reply_temp(event,f"➕ Added `{added}` members.")
        except Exception as exc:
            await _reply_temp(event,f"❌ Invall failed: `{exc}`")

    @client.on(events.NewMessage(pattern=rf"^{pfx}add(?:\s+(.+))?$"))
    async def cmd_add(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        raw = (event.pattern_match.group(1) or "").strip().split()
        if not raw:
            await _reply_temp(event,"Usage: `.add @username1 [@username2 ...]`")
            return
        dst_entity = await client.get_input_entity(event.chat_id)
        added = 0
        for item in raw:
            try:
                u = await client.get_entity(item)
                await client(InviteToChannelRequest(channel=dst_entity, users=[u.id]))
                added += 1
                await asyncio.sleep(0.7)
            except Exception:
                pass
        await _reply_temp(event,f"➕ Added `{added}/{len(raw)}` user(s).")

    @client.on(events.NewMessage(pattern=rf"^{pfx}joke(?:\s|$)"))
    async def cmd_joke(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        item = store.get_random_item("joke") or random.choice(JOKES)
        await event.reply(f"😂 {item}")

    @client.on(events.NewMessage(pattern=rf"^{pfx}flip(?:\s+(.+))?$"))
    async def cmd_flip(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        value = (event.pattern_match.group(1) or "FLIP TEXT").strip()[:180]
        table = str.maketrans("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ", "ɐqɔpǝɟƃɥᴉɾʞןɯuodbɹsʇnʌʍxʎz∀𐐒ƆᗡƎℲפHIſ⋊˥WNOԀΌᴚS⊥∩ΛMX⅄Z")
        await event.reply(value.translate(table)[::-1])
    @client.on(events.NewMessage(pattern=rf"^{pfx}roll(?:\s+(\d+))?$"))
    async def cmd_roll(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        sides = max(2, min(int(event.pattern_match.group(1) or "6"), 10000))
        await event.reply(f"🎲 Rolled `1..{sides}` -> **{random.randint(1, sides)}**")

    @client.on(events.NewMessage(pattern=rf"^{pfx}rps(?:\s+(rock|paper|scissors))?$"))
    async def cmd_rps(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        choice = (event.pattern_match.group(1) or "").lower()
        opts = ["rock", "paper", "scissors"]
        if choice not in opts:
            await event.reply("Usage: `.rps rock|paper|scissors`")
            return
        bot_pick = random.choice(opts)
        wins = {("rock", "scissors"), ("paper", "rock"), ("scissors", "paper")}
        if choice == bot_pick:
            res = "Draw!"
        elif (choice, bot_pick) in wins:
            res = "You win!"
        else:
            res = "I win!"
        await event.reply(f"🎮 You: `{choice}` | Me: `{bot_pick}` -> **{res}**")

    @client.on(events.NewMessage(pattern=rf"^{pfx}calc(?:\s+(.+))?$"))
    async def cmd_calc(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        expr = (event.pattern_match.group(1) or "").strip()
        if not expr or not re.fullmatch(r"[0-9+\-*/().%\s^]+", expr):
            await event.reply("Usage: `.calc <expression>`")
            return
        safe_expr = expr.replace("^", "**")
        allowed = {k: getattr(math, k) for k in dir(math) if not k.startswith("_")}
        try:
            ans = eval(safe_expr, {"__builtins__": {}}, allowed)
            await event.reply(f"🧮 `{expr}` = `{ans}`")
        except Exception as exc:
            await event.reply(f"❌ Calc error: `{exc}`")

    @client.on(events.NewMessage(pattern=rf"^{pfx}stylish(?:\s+(.+))?$"))
    async def cmd_stylish(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        txt = (event.pattern_match.group(1) or "").strip()
        if not txt:
            await event.reply("Usage: `.stylish <name>`")
            return
        def styled(value: str, upper: str, lower: str) -> str:
            source = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
            return value.translate(str.maketrans(source, upper + lower))

        variants = [
            to_small_caps(txt),
            styled(txt, "𝐀𝐁𝐂𝐃𝐄𝐅𝐆𝐇𝐈𝐉𝐊𝐋𝐌𝐍𝐎𝐏𝐐𝐑𝐒𝐓𝐔𝐕𝐖𝐗𝐘𝐙", "𝐚𝐛𝐜𝐝𝐞𝐟𝐠𝐡𝐢𝐣𝐤𝐥𝐦𝐧𝐨𝐩𝐪𝐫𝐬𝐭𝐮𝐯𝐰𝐱𝐲𝐳"),
            styled(txt, "𝑨𝑩𝑪𝑫𝑬𝑭𝑮𝑯𝑰𝑱𝑲𝑳𝑴𝑵𝑶𝑷𝑸𝑹𝑺𝑻𝑼𝑽𝑾𝑿𝒀𝒁", "𝒂𝒃𝒄𝒅𝒆𝒇𝒈𝒉𝒊𝒋𝒌𝒍𝒎𝒏𝒐𝒑𝒒𝒓𝒔𝒕𝒖𝒗𝒘𝒙𝒚𝒛"),
            styled(txt, "𝔄𝔅ℭ𝔇𝔈𝔉𝔊ℌℑ𝔍𝔎𝔏𝔐𝔑𝔒𝔓𝔔ℜ𝔖𝔗𝔘𝔙𝔚𝔛𝔜ℨ", "𝔞𝔟𝔠𝔡𝔢𝔣𝔤𝔥𝔦𝔧𝔨𝔩𝔪𝔫𝔬𝔭𝔮𝔯𝔰𝔱𝔲𝔳𝔴𝔵𝔶𝔷"),
            styled(txt, "𝙰𝙱𝙲𝙳𝙴𝙵𝙶𝙷𝙸𝙹𝙺𝙻𝙼𝙽𝙾𝙿𝚀𝚁𝚂𝚃𝚄𝚅𝚆𝚇𝚈𝚉", "𝚊𝚋𝚌𝚍𝚎𝚏𝚐𝚑𝚒𝚓𝚔𝚕𝚖𝚗𝚘𝚙𝚚𝚛𝚜𝚝𝚞𝚟𝚠𝚡𝚢𝚣"),
            styled(txt, "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ", "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ"),
            f"✦ {txt} ✦",
            f"『{txt}』",
        ]
        lines = ["✍️ 𝗦ᴛʏʟɪsʜ 𝗧ᴇxᴛ", ""]
        lines.extend(f"• {value}" for value in variants)
        await event.reply("\\n".join(lines))

    @client.on(events.NewMessage(pattern=rf"^{pfx}changeowner(?:\s+(.+))?$"))
    async def cmd_changeowner(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        uname = (event.pattern_match.group(1) or "").strip().lstrip("@")
        if not uname:
            await _reply_temp(event,"Usage: `.changeowner @username`")
            return
        store.set_setting(f"owner_name:{owner_key}", uname)
        await _reply_temp(event,f"✅ Owner updated to `@{uname}`.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}setemoji(?:\s+(.+))?$"))
    async def cmd_setemoji(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        val = (event.pattern_match.group(1) or "").strip()
        if not val:
            await _reply_temp(event,"Usage: `.setemoji <emoji>` or `.setemoji off`")
            return
        new_val = "" if val.lower() == "off" else val.split()[0]
        store.set_setting(f"ping_emoji:{owner_key}", new_val)
        await _reply_temp(event,"✅ Custom ping emoji removed." if not new_val else f"✅ Ping emoji set to `{new_val}`.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}clone(?:\s+(.+))?$"))
    async def cmd_clone(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        arg = event.pattern_match.group(1)
        target = await _resolve_target_user(client, event, arg)
        if not target:
            await _reply_temp(event,_box("Profile Clone", [("Status", "Reply to a user or provide `@username` / ID.")]))
            return
        try:
            me = await client.get_me()
            full_me = await client(GetFullUserRequest(me.id))
            store.save_profile_backup(
                owner_key,
                {
                    "first_name": me.first_name or "",
                    "last_name": me.last_name or "",
                    "about": getattr(full_me.full_user, "about", "") or "",
                },
            )
            full_target = await client(GetFullUserRequest(target.id))
            about_txt = (getattr(full_target.full_user, "about", "") or "")[:70]
            full_name = " ".join(filter(None, [target.first_name, target.last_name])) or "User"
            await client(
                UpdateProfileRequest(
                    first_name=(target.first_name or "")[:64],
                    last_name=(target.last_name or "")[:64],
                    about=about_txt,
                )
            )
            cloned_photo_ids = []
            pic_status = "None"
            photo_path = await client.download_profile_photo(target, file="/tmp/clone_pfp.jpg")
            if photo_path and os.path.exists(photo_path):
                uploaded = await client.upload_file(photo_path)
                photo_res = await client(UploadProfilePhotoRequest(file=uploaded))
                if getattr(photo_res, "photo", None) and getattr(photo_res.photo, "id", None) and getattr(photo_res.photo, "access_hash", None):
                    cloned_photo_ids.append(
                        {
                            "id": photo_res.photo.id,
                            "access_hash": photo_res.photo.access_hash,
                            "file_reference": list(photo_res.photo.file_reference or b""),
                        }
                    )
                pic_status = "Updated"
                os.remove(photo_path)
            existing_bak = store.get_profile_backup(owner_key) or {}
            existing_bak["cloned_photo_ids"] = cloned_photo_ids
            store.save_profile_backup(owner_key, existing_bak)
            await _reply_temp(event,
                _box(
                    "Profile Cloned",
                    [
                        ("Name", full_name),
                        ("Bio", about_txt or "Empty"),
                        ("Picture", pic_status),
                        ("Revert", f"`{CMD_PREFIX or '.'}dclone` / `{CMD_PREFIX or '.'}rmclone`"),
                    ],
                ),
                link_preview=False,
            )
        except Exception as exc:
            await _reply_temp(event,_box("Clone Failed", [("Error", f"`{exc}`")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}(?:dclone|rmclone)(?:\s|$)"))
    async def cmd_dclone(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        backup = store.get_profile_backup(owner_key)
        if not backup:
            await _reply_temp(event,_box("Restore Profile", [("Status", "No saved profile backup found.")]))
            return
        try:
            await client(
                UpdateProfileRequest(
                    first_name=backup.get("first_name", ""),
                    last_name=backup.get("last_name", ""),
                    about=backup.get("about", ""),
                )
            )
            to_delete = []
            for p_info in backup.get("cloned_photo_ids") or []:
                try:
                    to_delete.append(
                        InputPhoto(
                            id=int(p_info["id"]),
                            access_hash=int(p_info["access_hash"]),
                            file_reference=bytes(p_info.get("file_reference") or []),
                        )
                    )
                except Exception:
                    pass
            if not to_delete:
                photos = await client(GetUserPhotosRequest(user_id="me", offset=0, max_id=0, limit=1))
                if getattr(photos, "photos", None):
                    for ph in photos.photos[:1]:
                        if getattr(ph, "id", None) and getattr(ph, "access_hash", None):
                            to_delete.append(
                                InputPhoto(
                                    id=ph.id,
                                    access_hash=ph.access_hash,
                                    file_reference=ph.file_reference or b"",
                                )
                            )
            photo_removed = False
            if to_delete:
                await client(DeletePhotosRequest(id=to_delete))
                photo_removed = True
            await _reply_temp(event,
                _box(
                    "Profile Restored",
                    [
                        ("Name & Bio", "Restored from backup"),
                        ("Cloned Photo", "Removed" if photo_removed else "None to remove"),
                    ],
                )
            )
        except Exception as exc:
            await _reply_temp(event,_box("Restore Failed", [("Error", f"`{exc}`")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}addsudo(?:\s+(.+))?$"))
    async def cmd_addsudo(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        user = await _resolve_target_user(client, event, event.pattern_match.group(1))
        if not user:
            await _reply_temp(event,"⚠️ User par reply karein ya `@username`/ID dein.")
            return
        SUDO_USERS.add(user.id)
        await _reply_temp(event,f"🔧 Added `{user.id}` to sudo.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}rmsudo(?:\s+(.+))?$"))
    async def cmd_rmsudo(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        user = await _resolve_target_user(client, event, event.pattern_match.group(1))
        if not user:
            await _reply_temp(event,"⚠️ User par reply karein ya `@username`/ID dein.")
            return
        SUDO_USERS.discard(user.id)
        await _reply_temp(event,f"🗑️ Removed `{user.id}` from sudo.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}activeusers(?:\s|$)"))
    async def cmd_activeusers(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        sessions = store.list_active_sessions()
        if not sessions:
            await event.reply("ℹ️ Koi saved session nahi mila.")
            return
        lines = ["📱 **Saved Sessions**"]
        for s in sessions:
            lines.append(f"• `{s['tg_user_id']}` — `{s['phone']}`")
        await event.reply("\n".join(lines))

    @client.on(events.NewMessage(pattern=rf"^{pfx}sd(?:\s|$)"))
    async def cmd_sd(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await _reply_temp(event,"⚠️ Jis message/media ko save karna hai uspar reply karein.")
            return
        rep = await event.get_reply_message()
        await client.send_message("me", rep)
        await _reply_temp(event,"💾 Saved to Saved Messages.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}broadcast(?:\s+(.+))?$"))
    async def cmd_broadcast(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        msg = (event.pattern_match.group(1) or "").strip()
        if not msg:
            await _reply_temp(event,"Usage: `.broadcast <message>`")
            return
        sent = 0
        async for dlg in client.iter_dialogs(limit=100):
            if dlg.is_group:
                try:
                    await client.send_message(dlg.entity, msg)
                    sent += 1
                    await asyncio.sleep(0.4)
                except Exception:
                    pass
        await _reply_temp(event,f"📢 Broadcast sent to `{sent}` group(s).")

    @client.on(events.NewMessage(pattern=rf"^{pfx}antisafe(?:\s+(on|off))?$"))
    async def cmd_antisafe(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        mode = (event.pattern_match.group(1) or "").lower()
        if mode not in ("on", "off"):
            await _reply_temp(event,"Usage: `.antisafe on|off`")
            return
        ANTISAFE_ENABLED[owner_key] = mode == "on"
        await _reply_temp(event,f"🛡️ AntiSafe `{mode}`.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}approve(?:\s|$)"))
    async def cmd_approve(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        if not event.is_private:
            await _reply_temp(event,"⚠️ Ye command DM mein use karein.")
            return
        APPROVED_DMS.add((owner_key, event.chat_id))
        await _reply_temp(event,"✅ DM approved.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}setraid(?:\s+(.+))?$"))
    async def cmd_setraid(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        link = (event.pattern_match.group(1) or "").strip()
        if not link:
            await _reply_temp(event,"Usage: `.setraid <channel_link>`")
            return
        store.set_setting(f"craid_src:{owner_key}", link)
        await _reply_temp(event,f"✅ CRAID source set to `{link}`.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}craid(?:\s+(\d+))?$"))
    async def cmd_craid(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        count = min(int(event.pattern_match.group(1) or "10"), 100)
        src = store.get_setting(f"craid_src:{owner_key}", "")
        if not src:
            await _reply_temp(event,"⚠️ Pehle `.setraid <channel_link>` set karein.")
            return
        reply_to = event.reply_to_msg_id
        msgs = [m.text async for m in client.iter_messages(src, limit=count) if m.text]
        if not msgs:
            await _reply_temp(event,"⚠️ Source channel mein text messages nahi mile.")
            return
        for txt in msgs:
            await client.send_message(event.chat_id, txt, reply_to=reply_to)
            await asyncio.sleep(0.5)
        await _reply_temp(event,f"⚡ CRAID sent `{len(msgs)}` message(s).")

    @client.on(events.NewMessage(pattern=rf"^{pfx}autoreply(?:\s+(.+))?$"))
    async def cmd_autoreply_on(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        msg = (event.pattern_match.group(1) or "").strip()
        if not msg:
            await _reply_temp(event,"Usage: `.autoreply <message>`")
            return
        AUTOREPLY_MSG[owner_key] = msg
        await _reply_temp(event,_box("AutoReply", [("Status", "Enabled"), ("Trigger", "When you are mentioned")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}dautoreply(?:\s|$)"))
    async def cmd_autoreply_off(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        AUTOREPLY_MSG.pop(owner_key, None)
        await _reply_temp(event,_box("AutoReply", [("Status", "Disabled")]))

    @client.on(events.NewMessage(pattern=rf"^{pfx}clearall(?:\s+(confirm))?$"))
    async def cmd_clearall(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        conf = (event.pattern_match.group(1) or "").lower()
        if conf != "confirm":
            PENDING_CLEARALL[event.chat_id] = time.time() + 60
            await _reply_temp(event,"⚠️ 60s ke andar `.clearall confirm` bhejein history clear karne ke liye.")
            return
        exp = PENDING_CLEARALL.get(event.chat_id, 0)
        if time.time() > exp:
            await _reply_temp(event,"⚠️ Confirmation expire ho gaya. Dobara `.clearall` bhejein.")
            return
        PENDING_CLEARALL.pop(event.chat_id, None)
        ids = [m.id async for m in client.iter_messages(event.chat_id, from_user="me", limit=200)]
        await client.delete_messages(event.chat_id, ids)
        await _reply_temp(event,f"☢️ Deleted `{len(ids)}` of your messages.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}zup(?:\s|$)"))
    async def cmd_zup(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return
        ZUP_STATUS[owner_key] = not ZUP_STATUS.get(owner_key, False)
        await _reply_temp(event,f"🖤 ZUP status: `{'ON' if ZUP_STATUS[owner_key] else 'OFF'}`")

    # Native Telegram emoji effects: one evolving status message, then one
    # standalone emoji message, remove it, and finish the status message.
    async def _send_emoji_effect(event, title: str, stages: list[str], emoji: str,
                                 complete: str, delay: float = 0.82,
                                 emoji_hold: float = 2.0):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return

        replied = await event.get_reply_message() if event.is_reply else None
        reply_to = replied.id if replied else None

        status = await client.send_message(
            event.chat_id, stages[0], reply_to=reply_to,
            parse_mode=None, link_preview=False,
        )
        for stage in stages[1:]:
            await asyncio.sleep(delay)
            try:
                await status.edit(stage, parse_mode=None, link_preview=False)
            except Exception as exc:
                logger.debug("Effect stages stopped (%s): %s", title, exc)
                return

        # Keep the animated emoji completely alone so Telegram can render its
        # native large-emoji animation (where that emoji/client supports it).
        await asyncio.sleep(0.35)
        animated = await client.send_message(
            event.chat_id, emoji, reply_to=reply_to,
            parse_mode=None, link_preview=False,
        )
        await asyncio.sleep(emoji_hold)
        try:
            await animated.delete()
        except Exception as exc:
            logger.debug("Could not remove standalone emoji (%s): %s", title, exc)

        try:
            await status.edit(complete, parse_mode=None, link_preview=False)
        except Exception as exc:
            logger.debug("Could not post completion state (%s): %s", title, exc)

    @client.on(events.NewMessage(pattern=rf"^{pfx}(?:rocket|launch)(?:\s|$)"))
    async def cmd_rocket(event):
        await _send_emoji_effect(event, "launch", [
            "🚀  𝗣𝗥𝗘𝗣𝗔𝗥𝗜𝗡𝗚 𝗙𝗢𝗥 𝗟𝗔𝗨𝗡𝗖𝗛\n\n🛰️  Flight systems: checking",
            "𝗖𝗢𝗨𝗡𝗧𝗗𝗢𝗪𝗡 𝗦𝗧𝗔𝗥𝗧𝗘𝗗\n\nMission control is ready.",
            "𝟯",
            "𝟮",
            "𝟭",
        ], "🚀", "✅  𝗟𝗔𝗨𝗡𝗖𝗛 𝗖𝗢𝗠𝗣𝗟𝗘𝗧𝗘\n\n🌌  Mission successful.", delay=0.95, emoji_hold=2.5)

    @client.on(events.NewMessage(pattern=rf"^{pfx}(?:scan|hack)(?:\s|$)"))
    async def cmd_scan(event):
        await _send_emoji_effect(event, "scan", [
            "🔎  𝗦𝗬𝗦𝗧𝗘𝗠 𝗦𝗖𝗔𝗡\n\nPreparing diagnostic...",
            "𝗦𝗖𝗔𝗡 𝗜𝗡 𝗣𝗥𝗢𝗚𝗥𝗘𝗦𝗦\n\n▰▱▱▱▱▱▱▱  12%",
            "𝗖𝗛𝗘𝗖𝗞𝗜𝗡𝗚 𝗦𝗘𝗥𝗩𝗜𝗖𝗘𝗦\n\n▰▰▰▰▱▱▱▱  50%",
            "𝗩𝗘𝗥𝗜𝗙𝗬𝗜𝗡𝗚 𝗥𝗘𝗦𝗨𝗟𝗧𝗦\n\n▰▰▰▰▰▰▰▱  88%",
        ], "🔍", "✅  𝗦𝗖𝗔𝗡 𝗖𝗢𝗠𝗣𝗟𝗘𝗧𝗘\n\n🟢  Demo checks finished. No device or account was accessed.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}glitch(?:\s+(.+))?$"))
    async def cmd_glitch(event):
        value = (event.pattern_match.group(1) or "SIGNAL RESTORED").strip()[:65]
        await _send_emoji_effect(event, "glitch", [
            f"📡  𝗦𝗜𝗚𝗡𝗔𝗟 𝗟𝗜𝗡𝗞\n\n🟡  Establishing connection\n{value}",
            f"𝗦𝗜𝗚𝗡𝗔𝗟 𝗜𝗡𝗧𝗘𝗥𝗙𝗘𝗥𝗘𝗡𝗖𝗘\n\n🔴  Signal unstable\n{value}",
            f"𝗥𝗘𝗖𝗢𝗩𝗘𝗥𝗬 𝗣𝗥𝗢𝗧𝗢𝗖𝗢𝗟\n\n🟠  Reconnecting\n{value}",
            f"𝗦𝗜𝗚𝗡𝗔𝗟 𝗦𝗧𝗔𝗕𝗜𝗟𝗜𝗦𝗘𝗗\n\n🟢  Connection restored\n{value}",
        ], "⚡", f"✅  𝗦𝗜𝗚𝗡𝗔𝗟 𝗥𝗘𝗦𝗧𝗢𝗥𝗘𝗗\n\n📶  {value}")

    @client.on(events.NewMessage(pattern=rf"^{pfx}matrix(?:\s|$)"))
    async def cmd_matrix(event):
        await _send_emoji_effect(event, "matrix", [
            "💻  𝗠𝗔𝗧𝗥𝗜𝗫 𝗢𝗡𝗟𝗜𝗡𝗘\n\nInitialising data stream...",
            "𝗡𝗢𝗗𝗘 𝟬𝟭 𝗖𝗢𝗡𝗡𝗘𝗖𝗧𝗘𝗗\n\n01  ·  10  ·  01  ·  11",
            "𝗗𝗔𝗧𝗔 𝗦𝗧𝗥𝗘𝗔𝗠 𝗥𝗨𝗡𝗡𝗜𝗡𝗚\n\n10  ·  01  ·  11  ·  00",
            "𝗦𝗬𝗡𝗖𝗛𝗥𝗢𝗡𝗜𝗦𝗜𝗡𝗚 𝗡𝗢𝗗𝗘𝗦\n\n11  ·  00  ·  10  ·  01",
        ], "💻", "✅  𝗠𝗔𝗧𝗥𝗜𝗫 𝗦𝗬𝗡𝗖𝗘𝗗\n\n🟢  All demo nodes connected.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}bomb(?:\s|$)"))
    async def cmd_bomb(event):
        await _send_emoji_effect(event, "surprise", [
            "🎁  𝗦𝗨𝗥𝗣𝗥𝗜𝗦𝗘 𝗗𝗥𝗢𝗣\n\n👀  Something is on its way...",
            "𝗣𝗔𝗖𝗞𝗔𝗚𝗘 𝗜𝗡𝗖𝗢𝗠𝗜𝗡𝗚\n\n📦  Preparing the reveal...",
            "𝗙𝗜𝗡𝗔𝗟 𝗖𝗢𝗨𝗡𝗧𝗗𝗢𝗪𝗡\n\n𝟯  ·  𝟮  ·  𝟭",
        ], "🎉", "✨  𝗦𝗨𝗥𝗣𝗥𝗜𝗦𝗘 𝗗𝗘𝗟𝗜𝗩𝗘𝗥𝗘𝗗\n\n🎊  That's the whole surprise!")

    @client.on(events.NewMessage(pattern=rf"^{pfx}loading(?:\s+(.+))?$"))
    async def cmd_loading(event):
        label = (event.pattern_match.group(1) or "YOUR REQUEST").strip()[:55].upper()
        await _send_emoji_effect(event, "loading", [
            f"⏳  𝗣𝗥𝗘𝗣𝗔𝗥𝗜𝗡𝗚 𝗧𝗔𝗦𝗞\n\n{label}\n▱▱▱▱▱▱▱▱▱▱  0%",
            f"𝗣𝗥𝗢𝗖𝗘𝗦𝗦𝗜𝗡𝗚\n\n{label}\n▰▰▱▱▱▱▱▱▱▱  20%",
            f"𝗪𝗢𝗥𝗞𝗜𝗡𝗚\n\n{label}\n▰▰▰▰▰▱▱▱▱▱  50%",
            f"𝗙𝗜𝗡𝗔𝗟𝗜𝗦𝗜𝗡𝗚\n\n{label}\n▰▰▰▰▰▰▰▰▱▱  80%",
        ], "⏳", f"✅  𝗧𝗔𝗦𝗞 𝗖𝗢𝗠𝗣𝗟𝗘𝗧𝗘\n\n{label}\n▰▰▰▰▰▰▰▰▰▰  100%")

    @client.on(events.NewMessage(pattern=rf"^{pfx}heart(?:\s|$)"))
    async def cmd_heart(event):
        await _send_emoji_effect(event, "heartbeat", [
            "🩺  𝗛𝗘𝗔𝗥𝗧𝗕𝗘𝗔𝗧 𝗠𝗢𝗡𝗜𝗧𝗢𝗥\n\nStarting pulse check...",
            "𝗣𝗨𝗟𝗦𝗘 𝗗𝗘𝗧𝗘𝗖𝗧𝗘𝗗\n\n♡  ───╱╲────────",
            "𝗥𝗛𝗬𝗧𝗛𝗠 𝗦𝗧𝗔𝗕𝗟𝗘\n\n♡  ─╱╲╱╲╲╱─────",
        ], "❤️", "💗  𝗛𝗘𝗔𝗥𝗧𝗕𝗘𝗔𝗧 𝗖𝗢𝗠𝗣𝗟𝗘𝗧𝗘\n\n🩺  Status: steady.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}love(?:\s|$)"))
    async def cmd_love(event):
        await _send_emoji_effect(event, "love", [
            "💌  𝗟𝗢𝗩𝗘 𝗡𝗢𝗧𝗘\n\nPreparing something sweet...",
            "𝗣𝗔𝗖𝗞𝗜𝗡𝗚 𝗪𝗜𝗧𝗛 𝗖𝗔𝗥𝗘\n\n🌷  A little warmth, just for you.",
            "𝗗𝗘𝗟𝗜𝗩𝗘𝗥𝗬 𝗜𝗡 𝗣𝗥𝗢𝗚𝗥𝗘𝗦𝗦\n\n💗  Almost there...",
        ], "😍", "💌  𝗟𝗢𝗩𝗘 𝗗𝗘𝗟𝗜𝗩𝗘𝗥𝗘𝗗\n\n🌷  A little reminder: you are appreciated.")

    @client.on(events.NewMessage(pattern=rf"^{pfx}(?:duck|kitty|catnap|cat|bunny)(?:\s|$)"))
    async def cmd_pet(event):
        name = (event.raw_text or "").split(maxsplit=1)[0][len(CMD_PREFIX or "."):].lower()
        pets = {
            "duck": ("🦆", "𝗟𝗜𝗧𝗧𝗟𝗘 𝗗𝗨𝗖𝗞", "🌿  Your tiny visitor waddled by.", "🥳"),
            "bunny": ("🐰", "𝗟𝗜𝗧𝗧𝗟𝗘 𝗕𝗨𝗡𝗡𝗬", "🌸  Your little visitor says hello.", "😍"),
            "kitty": ("🐱", "𝗟𝗜𝗧𝗧𝗟𝗘 𝗞𝗜𝗧𝗧𝗬", "💗  A tiny purr for your day.", "❤️"),
            "catnap": ("🐈", "𝗖𝗔𝗧 𝗡𝗔𝗣", "💤  Nap time is complete.", "😴"),
            "cat": ("🐱", "𝗟𝗜𝗧𝗧𝗟𝗘 𝗖𝗔𝗧", "🐾  A little cat says hello.", "😍"),
        }
        animal, heading, done, animated_emoji = pets.get(name, pets["cat"])
        await _send_emoji_effect(event, "pet", [
            f"{animal}  {heading}\n\n👀  Something is approaching...",
            f"{animal}  {heading}\n\n🐾  Tiny footsteps...",
            f"{animal}  {heading}\n\n✨  Your little visitor is here!",
        ], animated_emoji, f"✨  𝗩𝗜𝗦𝗜𝗧 𝗖𝗢𝗠𝗣𝗟𝗘𝗧𝗘\n\n{done}")

    @client.on(events.NewMessage(pattern=rf"^{pfx}drama(?:\s|$)"))
    async def cmd_drama(event):
        self_id = await refresh_self_id()
        if not _is_authorized(event.sender_id, self_id):
            return

        # Accept scripts after the command or from a replied-to message.
        raw = event.raw_text or ""
        command_parts = raw.split(None, 1)
        script = command_parts[1].strip() if len(command_parts) > 1 else ""
        replied = await event.get_reply_message() if event.is_reply else None
        if not script and replied:
            script = (getattr(replied, "raw_text", None)
                      or getattr(replied, "message", None) or "").strip()

        # A single-line script may use | as a scene separator.
        source_lines = script.split("|") if script and "\n" not in script and "|" in script else script.splitlines()
        lines = [line.strip() for line in source_lines if line.strip()][:20]
        if not lines:
            prefix_text = CMD_PREFIX or "."
            await _reply_temp(
                event,
                f"Usage: {prefix_text}drama\nCharacter 1: dialogue\n"
                f"Character 2: dialogue\n\nOr reply to a message containing the script.",
            )
            return

        reply_to = replied.id if replied else None
        try:
            msg = await client.send_message(
                event.chat_id,
                "🎬  𝗗𝗥𝗔𝗠𝗔 𝗦𝗧𝗔𝗥𝗧𝗘𝗗\n\n"
                f"🎭  𝗦𝗖𝗘𝗡𝗘 𝟬𝟭\n{lines[0][:650]}",
                reply_to=reply_to, parse_mode=None, link_preview=False,
            )
        except Exception as exc:
            logger.warning("Drama could not start in chat %s: %s", event.chat_id, exc)
            await _reply_temp(event, f"Drama start failed: {type(exc).__name__}: {exc}")
            return

        rendered = [lines[0][:650]]
        for index, line in enumerate(lines[1:], start=2):
            await asyncio.sleep(0.9)
            scene = f"🎬  𝗗𝗥𝗔𝗠𝗔\n\n🎭  𝗦𝗖𝗘𝗡𝗘 {index:02d}\n{line[:650]}"
            try:
                await msg.edit(scene, parse_mode=None, link_preview=False)
                rendered.append(line[:650])
            except Exception as exc:
                # Continue if Telegram refuses to edit the current message.
                logger.info("Drama edit fallback at scene %s: %s", index, exc)
                try:
                    msg = await client.send_message(
                        event.chat_id, scene, reply_to=reply_to,
                        parse_mode=None, link_preview=False,
                    )
                    rendered.append(line[:650])
                except Exception as send_exc:
                    logger.warning("Drama stopped at scene %s: %s", index, send_exc)
                    await _reply_temp(event, f"Drama stopped at scene {index}: {type(send_exc).__name__}")
                    return

        # Leave the complete script visible after the scene animation.
        transcript = "🎬  𝗗𝗥𝗔𝗠𝗔 𝗖𝗢𝗠𝗣𝗟𝗘𝗧𝗘\n\n" + "\n\n".join(
            f"🎭  {line}" for line in rendered
        )
        if len(transcript) <= 4000:
            try:
                await msg.edit(transcript, parse_mode=None, link_preview=False)
            except Exception as exc:
                logger.debug("Drama final transcript edit skipped: %s", exc)

    @client.on(events.NewMessage(pattern=rf"^{pfx}pacman(?:\s+(.+))?$"))
    async def cmd_pacman(event):
        value = (event.pattern_match.group(1) or "ARCADE MODE").strip()[:60]
        await _send_emoji_effect(event, "pacman", [
            f"🕹️  𝗔𝗥𝗖𝗔𝗗𝗘 𝗠𝗢𝗗𝗘\n\nPreparing level...\n{value}",
            f"𝗟𝗘𝗩𝗘𝗟 𝟬𝟭\n\n🟡  ·  ·  ·  ·  ·\n{value}",
            f"𝗣𝗢𝗪𝗘𝗥 𝗨𝗣\n\n·  🟡  ·  ·  ·  ·\n{value}",
            f"𝗙𝗜𝗡𝗔𝗟 𝗦𝗧𝗥𝗘𝗧𝗖𝗛\n\n·  ·  🟡  ·  ·  ·\n{value}",
        ], "🏆", f"🏆  𝗟𝗘𝗩𝗘𝗟 𝗖𝗢𝗠𝗣𝗟𝗘𝗧𝗘\n\n✨  Nice run, {value}!")
    # Passive WordSeek tools; no automatic guesses are sent.
    from wordseek import register_wordseek_handlers
    register_wordseek_handlers(client, pfx, refresh_self_id, _is_authorized)

    @client.on(events.NewMessage(incoming=True))
    async def watcher_automation(event):
        self_id = await refresh_self_id()
        if not event.sender_id or event.sender_id == self_id:
            return

        # 1. Target Auto-Delete (GC + DM)
        sender_str = str(event.sender_id)
        should_delete = False
        if event.is_group:
            chat_str = str(event.chat_id)
            if chat_str in targets and sender_str in targets[chat_str]:
                should_delete = True
        elif event.is_private:
            if _is_user_targeted_anywhere(targets, sender_str):
                should_delete = True

        if should_delete:
            try:
                await event.delete()
                logger.info("[TARGET DELETED] chat=%s user=%s msg=%s", event.chat_id, sender_str, event.id)
                return
            except Exception as exc:
                logger.warning("[TARGET DELETE ERROR] chat=%s user=%s err=%s", event.chat_id, sender_str, exc)

        # 2. Auto-React
        react_emoji = AUTO_REACT_TARGETS.get((event.chat_id, event.sender_id))
        if not react_emoji and event.sender_id:
            for (c_id, u_id), em in list(AUTO_REACT_TARGETS.items()):
                if u_id == event.sender_id and (c_id == event.chat_id or abs(c_id) == abs(event.chat_id)):
                    react_emoji = em
                    break
        if react_emoji:
            try:
                peer = await event.get_input_chat()
                await client(
                    SendReactionRequest(
                        peer=peer,
                        msg_id=event.id,
                        reaction=[ReactionEmoji(emoticon=react_emoji)],
                        big=False,
                        add_to_recent=True,
                    )
                )
            except Exception as exc:
                logger.warning("Auto-react error for user=%s chat=%s: %s", event.sender_id, event.chat_id, exc)

        # 3. Reply Raid
        rr_key = (event.chat_id, event.sender_id)
        if rr_key in REPLY_RAID_TARGETS:
            rem = REPLY_RAID_TARGETS.get(rr_key)
            tag = REPLY_RAID_TAGS.get(rr_key)
            if not tag:
                try:
                    u = await client.get_entity(event.sender_id)
                    tag = _format_user_tag(u)
                except Exception:
                    tag = f"[User](tg://user?id={event.sender_id})"

            send_times = rem if (isinstance(rem, int) and rem > 0) else 1
            for idx in range(send_times):
                line = store.get_random_item("replyraid") or store.get_random_item("raid")
                if line:
                    await _reply_temp(event,f"{tag} {line}".strip(), link_preview=False)
                if idx + 1 < send_times:
                    await asyncio.sleep(0.35)

            if isinstance(rem, int):
                REPLY_RAID_TARGETS.pop(rr_key, None)
                REPLY_RAID_TAGS.pop(rr_key, None)

        # 4. AntiSafe DM Hold
        if event.is_private and ANTISAFE_ENABLED.get(owner_key):
            if (owner_key, event.chat_id) not in APPROVED_DMS:
                await _reply_temp(event,"🛡️ AntiSafe active: Owner ke approve karne tak DMs hold par hain.")
                return

        # 5. Mention AutoReply
        ar_txt = AUTOREPLY_MSG.get(owner_key)
        if ar_txt and event.mentioned:
            await _reply_temp(event,ar_txt)


async def start_session_for_user(tg_user_id: int, session_string: str) -> bool:
    session_clean = (session_string or "").strip()
    if not (API_ID and API_HASH and session_clean):
        return False

    lock = CLIENT_LOCKS.setdefault(tg_user_id, asyncio.Lock())
    async with lock:
        existing = ACTIVE_CLIENTS.get(tg_user_id)
        if existing and existing.is_connected():
            return True

        client = TelegramClient(StringSession(session_clean), API_ID, API_HASH)
        _register_handlers(client, owner_key=tg_user_id)
        await client.connect()
        if not await client.is_user_authorized():
            await client.disconnect()
            return False

        ACTIVE_CLIENTS[tg_user_id] = client
        logger.info("Userbot started for tg_user_id=%s", tg_user_id)
        return True


async def stop_session_for_user(tg_user_id: int, delete_db: bool = False) -> None:
    lock = CLIENT_LOCKS.setdefault(tg_user_id, asyncio.Lock())
    async with lock:
        client = ACTIVE_CLIENTS.pop(tg_user_id, None)
        if client and client.is_connected():
            await client.disconnect()
    if delete_db:
        store.delete_user_session(tg_user_id)


async def start_all_configured_userbots() -> None:
    async with _MANAGER_LOCK:
        if not (API_ID and API_HASH):
            logger.warning("Userbot credentials missing (API_ID/API_HASH); starting bot UI only.")
            return

        started = 0
        if SESSION_STRING:
            env_key = OWNER_ID or 0
            if await start_session_for_user(env_key, SESSION_STRING):
                started += 1

        for row in store.list_active_sessions_with_strings():
            uid = int(row["tg_user_id"])
            s_str = str(row["session_string"] or "")
            if s_str and uid not in ACTIVE_CLIENTS:
                try:
                    if await start_session_for_user(uid, s_str):
                        started += 1
                except Exception as exc:
                    logger.warning("Failed to start saved session for %s: %s", uid, exc)

        logger.info("Active userbot clients running: %s", started)


async def stop_all_userbots() -> None:
    async with _MANAGER_LOCK:
        uids = list(ACTIVE_CLIENTS.keys())
        for uid in uids:
            await stop_session_for_user(uid, delete_db=False)