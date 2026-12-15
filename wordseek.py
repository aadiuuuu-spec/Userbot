"""Passive WordSeek board inspection and candidate search commands."""
from __future__ import annotations
import asyncio
import re
import urllib.request
from collections import defaultdict
from pathlib import Path
from telethon import events

_DICT_URL = "https://raw.githubusercontent.com/dwyl/english-words/master/words_alpha.txt"
_DICT_PATH = Path("data/wordseek_words.txt")
_WORDS = None
_WORD_LOCK = asyncio.Lock()
_GREEN = {"correct", "match", "green"}
_RED = {"absent", "red", "wrong"}
_YELLOW = {"present", "misplaced", "yellow", "almost"}

def _load_words_sync():
    global _WORDS
    if _WORDS is not None:
        return _WORDS
    _DICT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not _DICT_PATH.exists():
        try:
            with urllib.request.urlopen(_DICT_URL, timeout=15) as response:
                payload = response.read(12 * 1024 * 1024 + 1)
            if len(payload) > 12 * 1024 * 1024:
                raise ValueError("dictionary download exceeded size limit")
            _DICT_PATH.write_bytes(payload)
        except Exception as exc:
            raise RuntimeError("Word list unavailable; check server internet access and retry.") from exc
    words = set()
    with _DICT_PATH.open("r", encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            word = line.strip().upper()
            if 3 <= len(word) <= 7 and word.isalpha():
                words.add(word)
    if not words:
        raise RuntimeError("Cached WordSeek dictionary is empty or invalid.")
    _WORDS = words
    return words

async def _get_words():
    async with _WORD_LOCK:
        return await asyncio.to_thread(_load_words_sync)

def _message_bytes(message):
    try:
        return bytes(message)
    except Exception:
        try:
            return str(message.to_dict()).encode("utf-8", errors="ignore")
        except Exception:
            return b""

def _extract_board(message):
    if not message:
        return [], 0
    raw = _message_bytes(message)
    tokens = re.findall(rb"[A-Za-z0-9_]{1,12}:([A-Za-z_]+):([A-Za-z])(?![A-Za-z0-9_])", raw)
    items = [(s.decode("ascii", "ignore").lower(), c.decode("ascii").upper()) for s, c in tokens]
    text = getattr(message, "raw_text", None) or getattr(message, "message", "") or ""
    match = re.search(r"([3-7])\s*-?\s*letter", text, re.IGNORECASE)
    length = int(match.group(1)) if match else 0
    markup = getattr(message, "reply_markup", None)
    for row in getattr(markup, "rows", None) or []:
        count = len(getattr(row, "buttons", []) or [])
        if not length and 3 <= count <= 7:
            length = count
            break
    if not length and items:
        for candidate in (4, 5, 6, 7, 3):
            if len(items) >= candidate and len(items) % candidate == 0:
                length = candidate
                break
    if not length:
        return [], 0
    board = [items[i:i + length] for i in range(0, len(items), length) if len(items[i:i + length]) == length]
    return board, length

def _solve(board, length, words):
    greens = ["."] * length
    yellows, reds = set(), set()
    excluded = defaultdict(set)
    for row in board:
        row_present = set()
        for pos, (status, letter) in enumerate(row[:length]):
            if status in _GREEN:
                greens[pos] = letter
                row_present.add(letter)
            elif status in _YELLOW:
                yellows.add(letter)
                excluded[pos].add(letter)
                row_present.add(letter)
            elif status in _RED:
                excluded[pos].add(letter)
        for status, letter in row[:length]:
            if status in _RED and letter not in row_present:
                reds.add(letter)
    reds -= (set(greens) - {"."}) | yellows
    required = (set(greens) - {"."}) | yellows
    pattern = re.compile("^" + "".join(re.escape(c) if c != "." else "." for c in greens) + "$")
    matches = []
    for word in words:
        if len(word) != length or not pattern.fullmatch(word):
            continue
        if any(ch in word for ch in reds) or not required.issubset(set(word)):
            continue
        if any(word[pos] in chars for pos, chars in excluded.items()):
            continue
        matches.append(word)
    common = set("ETAOINSHRDLU")
    matches.sort(key=lambda w: (len(set(w)) != len(w), -sum(c in common for c in w), w))
    return matches, greens, yellows, reds

def register_wordseek_handlers(client, prefix, refresh_self_id, is_authorized):
    pfx = re.escape(prefix or ".")

    @client.on(events.NewMessage(pattern=rf"^{pfx}search(?:\s+([3-7]))?$"))
    async def wordseek_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        override = event.pattern_match.group(1)
        target = await event.get_reply_message() if event.is_reply else None
        board, length = _extract_board(target) if target else ([], 0)
        if not board:
            async for message in client.iter_messages(event.chat_id, limit=20):
                board, length = _extract_board(message)
                if board:
                    break
        if not board:
            await event.reply(f"WordSeek board nahi mila. Board par reply karke {prefix or '.'}search bhejein.")
            return
        if override:
            length = int(override)
            board = [row[:length] for row in board if len(row) >= length]
        try:
            words = await _get_words()
            matches, greens, yellows, reds = _solve(board, length, words)
        except Exception as exc:
            await event.reply(f"WordSeek dictionary error: {str(exc)[:220]}")
            return
        if not matches:
            await event.reply(f"No candidate found ({length}-letter). Green: {''.join(greens)} | Present: {''.join(sorted(yellows)) or '-'} | Excluded: {''.join(sorted(reds)) or '-'}")
            return
        alternatives = ", ".join(matches[1:12]) or "None"
        await event.reply(f"WordSeek candidates ({length}-letter)\nBest: {matches[0]}\nOther: {alternatives}\nTotal: {len(matches)}")

    @client.on(events.NewMessage(pattern=rf"^{pfx}raw$"))
    async def wordseek_raw(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.reply(f"Reply to a WordSeek board and send {prefix or '.'}raw.")
            return
        message = await event.get_reply_message()
        raw = _message_bytes(message)
        strings = re.findall(rb"[A-Za-z0-9_:]{2,}", raw)
        decoded = [item.decode("utf-8", errors="ignore") for item in strings[:45]]
        board, length = _extract_board(message)
        await event.reply(f"WordSeek raw diagnostic\nLength: {length or 'unknown'}\nRows: {len(board)}\nTokens: {', '.join(decoded)[:2500] or 'none'}")
