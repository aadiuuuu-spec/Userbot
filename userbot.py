import ast
import asyncio
import html
import logging
import operator
import random
import re
import time

from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.functions.account import UpdateProfileRequest
from telethon.tl.functions.channels import EditBannedRequest, InviteToChannelRequest
from telethon.tl.functions.messages import DeleteHistoryRequest
from telethon.tl.functions.photos import UploadProfilePhotoRequest
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import ChatBannedRights

from config import API_HASH, API_ID, CMD_PREFIX, OWNER_ID, OWNER_USERNAME, SESSION_STRING
from shayari_store import ShayariStore

logger = logging.getLogger(__name__)
store = ShayariStore()
START_TIME = time.monotonic()

ACTIVE_TASKS: dict[int, asyncio.Task] = {}
REPLY_RAID_TARGETS: set[int] = set()
APPROVED_DMS: set[int] = set()
PENDING_CLEARALL: set[int] = set()
SUDO_USERS: set[int] = set()

_TASK_SEQ = 0

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _next_task_id() -> int:
    global _TASK_SEQ
    _TASK_SEQ += 1
    return _TASK_SEQ


def _cancel_task(task_id: int | None) -> bool:
    if task_id is not None and task_id in ACTIVE_TASKS:
        ACTIVE_TASKS[task_id].cancel()
        ACTIVE_TASKS.pop(task_id, None)
        return True
    if ACTIVE_TASKS:
        last_id = next(reversed(ACTIVE_TASKS))
        ACTIVE_TASKS[last_id].cancel()
        ACTIVE_TASKS.pop(last_id, None)
        return True
    return False


def _eval_math(expr: str) -> float | int:
    node = ast.parse(expr, mode="eval").body

    def _eval(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.UnaryOp) and type(n.op) in _SAFE_OPS:
            return _SAFE_OPS[type(n.op)](_eval(n.operand))
        if isinstance(n, ast.BinOp) and type(n.op) in _SAFE_OPS:
            return _SAFE_OPS[type(n.op)](_eval(n.left), _eval(n.right))
        raise ValueError("Unsupported expression")

    return _eval(node)


def _format_uptime(seconds: float) -> str:
    mins, sec = divmod(int(seconds), 60)
    hrs, mins = divmod(mins, 60)
    days, hrs = divmod(hrs, 24)
    return f"{days}d {hrs}h {mins}m {sec}s"


def _parse_duration_seconds(token: str) -> int:
    m = re.fullmatch(r"(\d+)([smhd])", token.lower())
    if not m:
        return 3600
    val = int(m.group(1))
    unit = m.group(2)
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    return val * mult


def _stylish_text(text: str) -> str:
    normal = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    fancy = "𝒶𝒷𝒸𝒹𝑒𝒻𝑔𝒽𝒾𝒿𝓀𝓁𝓂𝓃𝑜𝓅𝓆𝓇𝓈𝓉𝓊𝓋𝓌𝓍𝓎𝓏𝒜𝐵𝒞𝒟𝐸𝐹𝒢𝐻𝐼𝒥𝒦𝐿𝑀𝒩𝒪𝒫𝒬𝑅𝒮𝒯𝒰𝒱𝒲𝒳𝒴𝒵"
    return text.translate(str.maketrans(normal, fancy))


async def _backup_own_profile(client: TelegramClient, owner_id: int) -> None:
    me_full = await client(GetFullUserRequest("me"))
    me_user = me_full.users[0] if me_full.users else None
    backup_data = {
        "first_name": getattr(me_user, "first_name", "") or "",
        "last_name": getattr(me_user, "last_name", "") or "",
        "about": getattr(me_full.full_user, "about", "") or "",
    }
    store.save_profile_backup(owner_id=owner_id, backup_data=backup_data)


def build_userbot_client() -> TelegramClient | None:
    if not (API_ID and API_HASH and SESSION_STRING):
        logger.warning("Userbot credentials missing; starting bot UI only.")
        return None

    client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

    @client.on(events.NewMessage(incoming=True))
    async def incoming_automation(event: events.NewMessage.Event):
        sender_id = event.sender_id

        if sender_id and sender_id in REPLY_RAID_TARGETS:
            line = store.get_random_item("replyraid") or store.get_random_item("raid") or "!"
            await event.reply(line)

        autoreply_msg = store.get_setting("autoreply_msg", "")
        if autoreply_msg and event.mentioned and not event.is_private:
            await event.reply(autoreply_msg)

        antisafe_on = store.get_setting("antisafe_enabled", "0") == "1"
        if antisafe_on and event.is_private and sender_id and sender_id != OWNER_ID and sender_id not in APPROVED_DMS:
            await event.delete()

    @client.on(events.ChatAction)
    async def welcome_handler(event: events.ChatAction.Event):
        if not (event.user_joined or event.user_added):
            return
        if store.get_setting("welcome_enabled", "0") != "1":
            return
        wlcm_text = store.get_setting("welcome_msg", "Welcome {name}!")
        for usr in event.users:
            name = getattr(usr, "first_name", "User") or "User"
            await event.reply(wlcm_text.replace("{name}", name))

    @client.on(events.NewMessage(outgoing=True))
    async def command_router(event: events.NewMessage.Event):
        sender = event.sender_id or 0
        if OWNER_ID and sender != OWNER_ID and sender not in SUDO_USERS:
            return

        raw = (event.raw_text or "").strip()
        if not raw.startswith(CMD_PREFIX):
            return

        body = raw[len(CMD_PREFIX):].strip()
        if not body:
            return

        parts = body.split(maxsplit=1)
        cmd = parts[0].lower()
        args = parts[1].strip() if len(parts) > 1 else ""
        actor_id = sender or OWNER_ID or 0

        if cmd == "ping":
            t0 = time.perf_counter()
            msg = await event.edit("🏓 Pong!")
            dt_ms = (time.perf_counter() - t0) * 1000
            owner_disp = store.get_setting("custom_owner", OWNER_USERNAME)
            emoji_disp = store.get_setting("custom_emoji", "⚡")
            await msg.edit(
                f"{html.escape(emoji_disp)} <b>Pong:</b> <code>{dt_ms:.1f} ms</code>\n"
                f"👑 <b>Owner:</b> @{html.escape(owner_disp)}",
                parse_mode="html",
            )

        elif cmd == "uptime":
            await event.edit(f"⏱️ <b>Uptime:</b> <code>{_format_uptime(time.monotonic() - START_TIME)}</code>", parse_mode="html")

        elif cmd == "flip":
            await event.edit(f"🪙 <b>Coin:</b> {random.choice(['Heads', 'Tails'])}", parse_mode="html")

        elif cmd == "roll":
            try:
                sides = int(args) if args else 6
                if sides < 1:
                    raise ValueError
                await event.edit(f"🎲 <b>Rolled (1-{sides}):</b> <code>{random.randint(1, sides)}</code>", parse_mode="html")
            except ValueError:
                await event.edit("Usage: <code>.roll 6</code>", parse_mode="html")

        elif cmd == "rps":
            choice = args.lower()
            valid = ["rock", "paper", "scissors"]
            if choice not in valid:
                await event.edit("Usage: <code>.rps rock|paper|scissors</code>", parse_mode="html")
                return
            bot_pick = random.choice(valid)
            wins = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
            result = "Draw" if choice == bot_pick else ("You Win" if wins[choice] == bot_pick else "Bot Wins")
            await event.edit(f"✊ <b>You:</b> {choice} | <b>Bot:</b> {bot_pick}\n<b>Result:</b> {result}", parse_mode="html")

        elif cmd == "calc":
            if not args:
                await event.edit("Usage: <code>.calc 2 + 3</code>", parse_mode="html")
                return
            try:
                ans = _eval_math(args)
                await event.edit(f"🧮 <code>{html.escape(args)}</code> = <code>{ans}</code>", parse_mode="html")
            except Exception:
                await event.edit("❌ Invalid math expression.", parse_mode="html")

        elif cmd == "joke":
            joke_txt = store.get_random_item("joke") or "😂 Pool mein abhi koi joke add nahi hua hai (/admin se add karein)."
            await event.edit(joke_txt)

        elif cmd == "info":
            target = args.strip() or event.sender_id or "me"
            ent = await client.get_entity(target)
            uid = getattr(ent, "id", 0)
            fname = getattr(ent, "first_name", "") or getattr(ent, "title", "") or "Unknown"
            uname = getattr(ent, "username", None)
            await event.edit(
                f"ℹ️ <b>Info</b>\n• <b>Name:</b> {html.escape(fname)}\n• <b>ID:</b> <code>{uid}</code>\n• <b>Username:</b> @{html.escape(uname)}" if uname else f"ℹ️ <b>Info</b>\n• <b>Name:</b> {html.escape(fname)}\n• <b>ID:</b> <code>{uid}</code>",
                parse_mode="html",
            )

        elif cmd == "spam":
            tokens = args.split()
            if len(tokens) < 2:
                await event.edit("Usage: <code>.spam 5 Hello!</code>", parse_mode="html")
                return
            try:
                count = int(tokens[0])
                if count < 1:
                    raise ValueError
            except ValueError:
                await event.edit("⚠️ Count positive integer hona chahiye.", parse_mode="html")
                return
            text_body = " ".join(tokens[1:])
            tid = _next_task_id()

            async def _run_spam():
                for _ in range(count):
                    await client.send_message(event.chat_id, text_body)
                    await asyncio.sleep(0.2)
                ACTIVE_TASKS.pop(tid, None)

            await event.delete()
            ACTIVE_TASKS[tid] = asyncio.create_task(_run_spam())

        elif cmd == "tspam":
            tokens = args.split()
            if len(tokens) < 3:
                await event.edit("Usage: <code>.tspam 1 @username 5 Test</code>", parse_mode="html")
                return
            try:
                delay_sec = int(tokens[0])
                if delay_sec < 0:
                    raise ValueError
            except ValueError:
                await event.edit("⚠️ Time integer hona chahiye (jaise <code>1</code>).", parse_mode="html")
                return

            idx = 1
            target_entity = event.chat_id
            if len(tokens) >= 4 and (tokens[1].startswith("@") or tokens[1].lstrip("-").isdigit()):
                target_entity = int(tokens[1]) if tokens[1].lstrip("-").isdigit() else tokens[1]
                idx = 2

            if len(tokens) <= idx + 1:
                await event.edit("Usage: <code>.tspam 1 @username 5 Test</code>", parse_mode="html")
                return

            try:
                count = int(tokens[idx])
                if count < 1:
                    raise ValueError
            except ValueError:
                await event.edit("⚠️ Count positive integer hona chahiye.", parse_mode="html")
                return

            msg_text = " ".join(tokens[idx + 1 :])
            tid = _next_task_id()

            async def _run_tspam():
                for _ in range(count):
                    await client.send_message(target_entity, msg_text)
                    if delay_sec > 0:
                        await asyncio.sleep(delay_sec)
                ACTIVE_TASKS.pop(tid, None)

            await event.delete()
            ACTIVE_TASKS[tid] = asyncio.create_task(_run_tspam())

        elif cmd in ("stopspam", "stopraid", "stopsraid", "stoptagall"):
            req_id = int(args) if args.isdigit() else None
            stopped = _cancel_task(req_id)
            await event.edit("🛑 Task stopped." if stopped else "ℹ️ Koi active task nahi mila.")

        elif cmd == "raid":
            tokens = args.split()
            if not tokens:
                await event.edit("Usage: <code>.raid 10 @username</code>", parse_mode="html")
                return
            try:
                count = int(tokens[0])
                if count < 1:
                    raise ValueError
            except ValueError:
                await event.edit("⚠️ Count positive integer hona chahiye.", parse_mode="html")
                return

            mention = ""
            for tok in tokens[1:]:
                if tok.startswith("@"):
                    mention = tok + " "
                    break

            tid = _next_task_id()

            async def _run_raid():
                for _ in range(count):
                    line = store.get_random_item("raid") or "Raid line missing (/admin -> .raid)"
                    await client.send_message(event.chat_id, f"{mention}{line}".strip())
                    await asyncio.sleep(0.3)
                ACTIVE_TASKS.pop(tid, None)

            await event.delete()
            ACTIVE_TASKS[tid] = asyncio.create_task(_run_raid())

        elif cmd == "sraid":
            tokens = args.split()
            if not tokens:
                await event.edit("Usage: <code>.sraid 5 @username</code>", parse_mode="html")
                return
            try:
                count = int(tokens[0])
                if count < 1:
                    raise ValueError
            except ValueError:
                await event.edit("⚠️ Count positive integer hona chahiye.", parse_mode="html")
                return

            mention = tokens[1] + " " if len(tokens) > 1 and tokens[1].startswith("@") else ""
            tid = _next_task_id()

            async def _run_sraid():
                for _ in range(count):
                    line = store.get_random_item("sraid") or store.get_random_item("shayari") or "Shayari pool empty."
                    await client.send_message(event.chat_id, f"{mention}{line}".strip())
                    await asyncio.sleep(0.4)
                ACTIVE_TASKS.pop(tid, None)

            await event.delete()
            ACTIVE_TASKS[tid] = asyncio.create_task(_run_sraid())

        elif cmd == "replyraid":
            reply_msg = await event.get_reply_message()
            target_id = reply_msg.sender_id if reply_msg else None
            if not target_id and args:
                ent = await client.get_entity(args.strip())
                target_id = getattr(ent, "id", None)
            if not target_id:
                await event.edit("Usage: <code>.replyraid @username</code> ya reply karein.", parse_mode="html")
                return
            REPLY_RAID_TARGETS.add(int(target_id))
            await event.edit(f"🎯 ReplyRaid enabled for <code>{target_id}</code>.", parse_mode="html")

        elif cmd == "dreplyraid":
            reply_msg = await event.get_reply_message()
            target_id = reply_msg.sender_id if reply_msg else None
            if not target_id and args:
                ent = await client.get_entity(args.strip())
                target_id = getattr(ent, "id", None)
            if target_id and int(target_id) in REPLY_RAID_TARGETS:
                REPLY_RAID_TARGETS.remove(int(target_id))
                await event.edit(f"✅ ReplyRaid disabled for <code>{target_id}</code>.", parse_mode="html")
            else:
                await event.edit("ℹ️ Target reply raid list mein nahi mila.")

        elif cmd == "tagall":
            tid = _next_task_id()

            async def _run_tagall():
                mentions = []
                async for usr in client.iter_participants(event.chat_id, limit=200):
                    if getattr(usr, "bot", False) or getattr(usr, "deleted", False):
                        continue
                    fname = getattr(usr, "first_name", "User") or "User"
                    mentions.append(f"[{fname}](tg://user?id={usr.id})")
                    if len(mentions) == 5:
                        await client.send_message(event.chat_id, " ".join(mentions))
                        mentions = []
                        await asyncio.sleep(1.0)
                if mentions:
                    await client.send_message(event.chat_id, " ".join(mentions))
                ACTIVE_TASKS.pop(tid, None)

            await event.delete()
            ACTIVE_TASKS[tid] = asyncio.create_task(_run_tagall())

        elif cmd == "setwlcm":
            if not args:
                await event.edit("Usage: <code>.setwlcm Welcome {name}!</code>", parse_mode="html")
                return
            store.set_setting("welcome_msg", args)
            store.set_setting("welcome_enabled", "1")
            await event.edit("✅ Welcome message set & enabled.")

        elif cmd == "stopwlcm":
            store.set_setting("welcome_enabled", "0")
            await event.edit("🛑 Welcome disabled.")

        elif cmd == "wlcmmssg":
            msg_curr = store.get_setting("welcome_msg", "Welcome {name}!")
            state_curr = "ON" if store.get_setting("welcome_enabled", "0") == "1" else "OFF"
            await event.edit(f"🎉 <b>Welcome ({state_curr}):</b>\n<code>{html.escape(msg_curr)}</code>", parse_mode="html")

        elif cmd == "ban":
            tokens = args.split(maxsplit=1)
            if not tokens:
                await event.edit("Usage: <code>.ban @username [reason]</code>", parse_mode="html")
                return
            rights = ChatBannedRights(until_date=None, view_messages=True)
            await client(EditBannedRequest(event.chat_id, tokens[0], rights))
            await event.edit(f"🔨 Banned <code>{html.escape(tokens[0])}</code>", parse_mode="html")

        elif cmd == "unban":
            if not args:
                await event.edit("Usage: <code>.unban @username</code>", parse_mode="html")
                return
            rights = ChatBannedRights(until_date=None, view_messages=False)
            await client(EditBannedRequest(event.chat_id, args.strip(), rights))
            await event.edit(f"✅ Unbanned <code>{html.escape(args.strip())}</code>", parse_mode="html")

        elif cmd == "mute":
            tokens = args.split()
            if not tokens:
                await event.edit("Usage: <code>.mute @username [1h]</code>", parse_mode="html")
                return
            sec = _parse_duration_seconds(tokens[1]) if len(tokens) > 1 else 3600
            rights = ChatBannedRights(until_date=int(time.time()) + sec, send_messages=True)
            await client(EditBannedRequest(event.chat_id, tokens[0], rights))
            await event.edit(f"🔇 Muted <code>{html.escape(tokens[0])}</code> for {sec}s", parse_mode="html")

        elif cmd == "unmute":
            if not args:
                await event.edit("Usage: <code>.unmute @username</code>", parse_mode="html")
                return
            rights = ChatBannedRights(until_date=None, send_messages=False)
            await client(EditBannedRequest(event.chat_id, args.strip(), rights))
            await event.edit(f"🔊 Unmuted <code>{html.escape(args.strip())}</code>", parse_mode="html")

        elif cmd == "kick":
            if not args:
                await event.edit("Usage: <code>.kick @username</code>", parse_mode="html")
                return
            await client.kick_participant(event.chat_id, args.split()[0])
            await event.edit(f"👢 Kicked <code>{html.escape(args.split()[0])}</code>", parse_mode="html")

        elif cmd == "clear":
            try:
                cnt = int(args)
                if cnt < 1:
                    raise ValueError
            except ValueError:
                await event.edit("Usage: <code>.clear 10</code>", parse_mode="html")
                return
            ids = [m.id async for m in client.iter_messages(event.chat_id, limit=cnt + 1)]
            await client.delete_messages(event.chat_id, ids)

        elif cmd == "rmall":
            removed = 0
            rights = ChatBannedRights(until_date=None, view_messages=True)
            async for usr in client.iter_participants(event.chat_id):
                if getattr(usr, "id", 0) == actor_id:
                    continue
                try:
                    await client(EditBannedRequest(event.chat_id, usr.id, rights))
                    removed += 1
                    await asyncio.sleep(0.3)
                except Exception:
                    continue
            await event.edit(f"🧹 Bulk action completed on {removed} members.")

        elif cmd == "invall":
            if not args:
                await event.edit("Usage: <code>/invall @PublicGroup</code>", parse_mode="html")
                return
            added = 0
            async for usr in client.iter_participants(args.strip(), limit=50):
                if getattr(usr, "bot", False) or getattr(usr, "deleted", False):
                    continue
                try:
                    await client(InviteToChannelRequest(event.chat_id, [usr.id]))
                    added += 1
                    await asyncio.sleep(1.0)
                except Exception:
                    continue
            await event.edit(f"➕ Invited {added} members.")

        elif cmd == "add":
            users = args.split()
            if not users:
                await event.edit("Usage: <code>.add @User1 @User2</code>", parse_mode="html")
                return
            await client(InviteToChannelRequest(event.chat_id, users))
            await event.edit("✅ Add request processed.")

        elif cmd == "stylish":
            if not args:
                await event.edit("Usage: <code>.stylish Aditya</code>", parse_mode="html")
                return
            await event.edit(f"✨ <code>{html.escape(_stylish_text(args))}</code>", parse_mode="html")

        elif cmd == "changeowner":
            if not args:
                await event.edit("Usage: <code>.changeowner @NewOwner</code>", parse_mode="html")
                return
            store.set_setting("custom_owner", args.lstrip("@"))
            await event.edit(f"✅ Owner display updated to @{html.escape(args.lstrip('@'))}", parse_mode="html")

        elif cmd == "setemoji":
            if not args:
                await event.edit("Usage: <code>.setemoji ⚡</code> ya <code>.setemoji off</code>", parse_mode="html")
                return
            if args.lower() == "off":
                store.set_setting("custom_emoji", "⚡")
                await event.edit("✅ Custom ping emoji reset.")
            else:
                store.set_setting("custom_emoji", args.split()[0])
                await event.edit(f"✅ Custom ping emoji set: {html.escape(args.split()[0])}", parse_mode="html")

        elif cmd == "clone":
            target = args.strip()
            reply_msg = await event.get_reply_message() if not target else None
            if not target and not reply_msg:
                await event.edit("Usage: <code>.clone @username</code> ya reply karein.", parse_mode="html")
                return
            await _backup_own_profile(client, owner_id=actor_id)
            entity = target if target else reply_msg.sender_id
            full_target = await client(GetFullUserRequest(entity))
            target_user = full_target.users[0] if full_target.users else None
            if not target_user:
                await event.edit("❌ Target user nahi mila.")
                return
            await client(
                UpdateProfileRequest(
                    first_name=getattr(target_user, "first_name", "") or "",
                    last_name=getattr(target_user, "last_name", "") or "",
                    about=getattr(full_target.full_user, "about", "") or "",
                )
            )
            photo_path = await client.download_profile_photo(target_user, file="clone_avatar.jpg")
            if photo_path:
                uploaded = await client.upload_file(photo_path)
                await client(UploadProfilePhotoRequest(file=uploaded))
            await event.edit("✅ Profile cloned (original backup saved for <code>.dclone</code>).", parse_mode="html")

        elif cmd == "dclone":
            backup = store.get_profile_backup(owner_id=actor_id)
            if not backup:
                await event.edit("⚠️ Koi saved profile backup nahi mila.")
                return
            await client(
                UpdateProfileRequest(
                    first_name=backup.get("first_name", ""),
                    last_name=backup.get("last_name", ""),
                    about=backup.get("about", ""),
                )
            )
            await event.edit("✅ Original profile restore ho gaya.", parse_mode="html")

        elif cmd == "addsudo":
            if OWNER_ID and sender != OWNER_ID:
                await event.edit("⛔ Sirf owner sudo add kar sakta hai.")
                return
            if not args:
                await event.edit("Usage: <code>.addsudo @username</code>", parse_mode="html")
                return
            ent = await client.get_entity(args.strip())
            SUDO_USERS.add(int(ent.id))
            await event.edit(f"✅ Added sudo: <code>{ent.id}</code>", parse_mode="html")

        elif cmd == "rmsudo":
            if OWNER_ID and sender != OWNER_ID:
                await event.edit("⛔ Sirf owner sudo remove kar sakta hai.")
                return
            if not args:
                await event.edit("Usage: <code>.rmsudo @username</code>", parse_mode="html")
                return
            ent = await client.get_entity(args.strip())
            SUDO_USERS.discard(int(ent.id))
            await event.edit(f"🗑️ Removed sudo: <code>{ent.id}</code>", parse_mode="html")

        elif cmd == "activeusers":
            sessions = store.list_active_sessions()
            if not sessions:
                await event.edit("📭 Koi saved session nahi mila.")
                return
            lines = ["👥 <b>Active Saved Sessions:</b>"]
            for s in sessions:
                lines.append(f"• ID: <code>{s['tg_user_id']}</code> | Phone: <code>{s['phone']}</code>")
            await event.edit("\n".join(lines), parse_mode="html")

        elif cmd == "logout":
            store.delete_user_session(actor_id)
            await event.edit("🚪 Session logout/removed.")

        elif cmd == "sd":
            reply_msg = await event.get_reply_message()
            if not reply_msg:
                await event.edit("Usage: kisi message par <code>.sd</code> reply karein.", parse_mode="html")
                return
            await client.send_message("me", reply_msg)
            await event.edit("💾 Saved Messages mein save kar diya gaya.")

        elif cmd == "broadcast":
            if not args:
                await event.edit("Usage: <code>.broadcast Hello!</code>", parse_mode="html")
                return
            sent_cnt = 0
            async for dlg in client.iter_dialogs():
                if dlg.is_group:
                    try:
                        await client.send_message(dlg.id, args)
                        sent_cnt += 1
                        await asyncio.sleep(0.5)
                    except Exception:
                        continue
            await event.edit(f"📢 Broadcast sent to {sent_cnt} groups.")

        elif cmd == "antisafe":
            mode = args.lower()
            if mode == "on":
                store.set_setting("antisafe_enabled", "1")
                await event.edit("🛡️ AntiSafe enabled.")
            elif mode == "off":
                store.set_setting("antisafe_enabled", "0")
                await event.edit("🛡️ AntiSafe disabled.")
            else:
                await event.edit("Usage: <code>.antisafe on|off</code>", parse_mode="html")

        elif cmd == "approve":
            if event.is_private and event.chat_id:
                APPROVED_DMS.add(int(event.chat_id))
                await event.edit("✅ User approved for AntiSafe.")
            else:
                await event.edit("⚠️ Ye command DM mein use karein.")

        elif cmd == "setraid":
            if not args:
                await event.edit("Usage: <code>.setraid https://t.me/+abc123</code>", parse_mode="html")
                return
            store.set_setting("craid_channel", args.strip())
            await event.edit("✅ CRAID source channel set ho gaya.")

        elif cmd == "craid":
            reply_msg = await event.get_reply_message()
            src = store.get_setting("craid_channel", "")
            if not reply_msg or not src:
                await event.edit("⚠️ Pehle <code>.setraid &lt;channel_link&gt;</code> set karein aur target message par reply karein.", parse_mode="html")
                return
            try:
                cnt = int(args) if args else 5
            except ValueError:
                cnt = 5
            msgs = [m async for m in client.iter_messages(src, limit=max(cnt, 1))]
            if not msgs:
                await event.edit("❌ Source channel mein messages nahi mile.")
                return
            await event.delete()
            for i in range(cnt):
                m_pick = msgs[i % len(msgs)]
                if m_pick.text:
                    await client.send_message(event.chat_id, m_pick.text, reply_to=reply_msg.id)
                    await asyncio.sleep(0.3)

        elif cmd == "autoreply":
            if not args:
                await event.edit("Usage: <code>.autoreply Busy right now</code>", parse_mode="html")
                return
            store.set_setting("autoreply_msg", args)
            await event.edit("🤖 Mention AutoReply enabled.")

        elif cmd == "dautoreply":
            store.set_setting("autoreply_msg", "")
            await event.edit("🤖 Mention AutoReply disabled.")

        elif cmd == "clearall":
            if args.lower() == "confirm":
                if actor_id not in PENDING_CLEARALL:
                    await event.edit("⚠️ Pehle <code>.clearall</code> bhejein.", parse_mode="html")
                    return
                PENDING_CLEARALL.discard(actor_id)
                peer = await client.get_input_entity(event.chat_id)
                await client(DeleteHistoryRequest(peer=peer, max_id=0, just_clear=True, revoke=False))
            else:
                PENDING_CLEARALL.add(actor_id)
                await event.edit("⚠️ Confirm karne ke liye <code>.clearall confirm</code> bhejein.", parse_mode="html")

        elif cmd == "zup":
            await event.edit(
                f"🖤 <b>ZUP Status:</b> Active\n"
                f"• <b>AntiSafe:</b> {'ON' if store.get_setting('antisafe_enabled', '0') == '1' else 'OFF'}\n"
                f"• <b>AutoReply:</b> {'ON' if store.get_setting('autoreply_msg', '') else 'OFF'}\n"
                f"• <b>Welcome:</b> {'ON' if store.get_setting('welcome_enabled', '0') == '1' else 'OFF'}",
                parse_mode="html",
            )

    return client
