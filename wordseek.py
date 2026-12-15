"""WordSeek integration for the multi-session Telethon userbot."""
from __future__ import annotations

import asyncio
import re
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

from telethon import events

DICT_URL = "https://raw.githubusercontent.com/dwyl/english-words/master/words_alpha.txt"
DICT_FILE = Path(__file__).resolve().with_name("words_alpha.txt")
MIN_LENGTH, MAX_LENGTH = 3, 7
STATUS_GREEN = {"correct", "match", "green"}
STATUS_YELLOW = {"yellow", "present", "misplaced", "wrong_position"}
STATUS_RED = {"absent", "red", "wrong", "gray", "grey"}
ALL_STATUSES = STATUS_GREEN | STATUS_YELLOW | STATUS_RED
WIN_KEYWORDS = ("congrats", "congratulations", "guessed the word", "guessed it",
                "the word was", "correct word", "won!", "you win")
END_KEYWORDS = ("game over", "no guesses left", "30/30 guesses")
INVALID_KEYWORDS = ("is not a valid", "not a valid word", "invalid word")

ALL_WORDS: set[str] = set()
_WORD_FREQUENCY: Counter[str] = Counter()
_LEXICON_LOCK = asyncio.Lock()
_LEXICON_READY = False
_ACTIVE_GAMES: set[tuple[int, int]] = set()


def _read_word_file(path: Path) -> set[str]:
    result = set()
    with path.open("r", encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            word = line.strip().upper()
            if MIN_LENGTH <= len(word) <= MAX_LENGTH and word.isalpha():
                result.add(word)
    return result


def load_max_lexicon() -> set[str]:
    """Load the supplied list or fetch it; NLTK is strictly optional."""
    words = set()
    if DICT_FILE.is_file() and DICT_FILE.stat().st_size:
        try:
            words = _read_word_file(DICT_FILE)
        except OSError as exc:
            print(f"[WORDSEEK] Local dictionary read failed: {exc}")

    if not words:
        try:
            request = urllib.request.Request(
                DICT_URL, headers={"User-Agent": "WordSeek/1.0"}
            )
            with urllib.request.urlopen(request, timeout=25) as response:
                payload = response.read()
            words = {
                line.decode("ascii", errors="ignore").strip().upper()
                for line in payload.splitlines()
            }
            words = {
                word for word in words
                if MIN_LENGTH <= len(word) <= MAX_LENGTH and word.isalpha()
            }
            if words:
                try:
                    DICT_FILE.write_bytes(payload)
                except OSError as exc:
                    print(f"[WORDSEEK] Dictionary cache failed: {exc}")
        except Exception as exc:
            print(f"[WORDSEEK] Dictionary download failed: {exc}")

    if not words:
        try:
            from nltk.corpus import words as nltk_words
            words = {
                word.upper() for word in nltk_words.words()
                if MIN_LENGTH <= len(word) <= MAX_LENGTH and word.isalpha()
            }
        except Exception as exc:
            print(f"[WORDSEEK] Optional NLTK fallback unavailable: {exc}")

    if not words:
        raise RuntimeError(
            "No word list loaded. Deploy words_alpha.txt or allow Railway "
            "to download the dictionary source."
        )

    additions = set()
    for word in words:
        if len(word) <= 6:
            additions.add(word + "S")
        if len(word) <= 5:
            additions.update((word + "ED", word + "ER"))
            if word.endswith("E"):
                additions.update((word + "D", word + "R"))
        if len(word) <= 4:
            additions.add(word + "ING")
            if word.endswith("E"):
                additions.add(word[:-1] + "ING")
    words.update(
        word for word in additions
        if MIN_LENGTH <= len(word) <= MAX_LENGTH and word.isalpha()
    )
    return words


async def ensure_lexicon() -> bool:
    global ALL_WORDS, _WORD_FREQUENCY, _LEXICON_READY
    if _LEXICON_READY and ALL_WORDS:
        return True
    async with _LEXICON_LOCK:
        if _LEXICON_READY and ALL_WORDS:
            return True
        try:
            loaded = await asyncio.to_thread(load_max_lexicon)
            if not loaded:
                return False
            ALL_WORDS = loaded
            _WORD_FREQUENCY = Counter(
                letter for word in loaded for letter in set(word)
            )
            _LEXICON_READY = True
            print(f"[WORDSEEK] Loaded {len(ALL_WORDS):,} words (3-7 letters)")
            return True
        except Exception as exc:
            print(f"[WORDSEEK] Lexicon unavailable: {exc}")
            return False


def _button_text_rows(msg) -> list[list[str]]:
    markup = getattr(msg, "reply_markup", None)
    result = []
    for row in getattr(markup, "rows", []) or []:
        values = [
            str(getattr(button, "text"))
            for button in (getattr(row, "buttons", []) or [])
            if getattr(button, "text", None)
        ]
        if values:
            result.append(values)
    return result


def detect_word_length(msg, total_tokens: int = 0) -> int:
    """Infer board size only from explicit or unambiguous evidence."""
    if msg is None:
        return 0
    text_blob = " ".join((getattr(msg, "raw_text", "") or "", getattr(msg, "message", "") or ""))
    match = re.search(r"\b([3-7])\s*-?\s*letter(?:\s+word)?\b", text_blob, re.IGNORECASE)
    if match:
        return int(match.group(1))
    guess_match = re.search(r"(\d+)\s*/\s*\d+\s*guesses?", text_blob, re.IGNORECASE)
    if guess_match and total_tokens:
        guess_count = int(guess_match.group(1))
        if guess_count and total_tokens % guess_count == 0:
            candidate = total_tokens // guess_count
            if MIN_LENGTH <= candidate <= MAX_LENGTH:
                return candidate
    row_sizes = [len(getattr(row, "buttons", []) or []) for row in getattr(getattr(msg, "reply_markup", None), "rows", []) or [] if MIN_LENGTH <= len(getattr(row, "buttons", []) or []) <= MAX_LENGTH]
    if not row_sizes:
        row_sizes = [len(row) for row in _button_text_rows(msg) if MIN_LENGTH <= len(row) <= MAX_LENGTH]
    if row_sizes:
        counts = Counter(row_sizes)
        length, count = counts.most_common(1)[0]
        if len(counts) == 1 or count > len(row_sizes) / 2:
            return length
    return 0


def _extract_status_tokens(raw_bytes: bytes) -> list[tuple[str, str]]:
    labels = b"|".join(
        label.encode("ascii")
        for label in sorted(ALL_STATUSES, key=len, reverse=True)
    )
    pattern = rb"(?:[A-Za-z0-9_]{1,40}:)?(" + labels + rb"):([A-Za-z])(?![A-Za-z])"
    result = []
    for status_b, letter_b in re.findall(pattern, raw_bytes, re.IGNORECASE):
        result.append((
            status_b.decode("ascii", errors="ignore").lower(),
            letter_b.decode("ascii", errors="ignore").upper(),
        ))
    return result


def extract_from_raw_bytes(msg, length_hint=None):
    """Extract callback tiles without collapsing repeated letters or rows."""
    if msg is None:
        return [], (length_hint or 0)
    button_rows = []
    markup = getattr(msg, "reply_markup", None)
    for row in getattr(markup, "rows", []) or []:
        parsed = []
        for button in getattr(row, "buttons", []) or []:
            data = getattr(button, "data", None)
            if isinstance(data, str):
                data = data.encode("utf-8", errors="ignore")
            if isinstance(data, bytes):
                parsed.extend(_extract_status_tokens(data))
        if parsed:
            button_rows.append(parsed)
    # Structured callback data is the authoritative source. Parsing bytes too
    # would double-count the same Telegram button payload.
    if button_rows:
        total = sum(len(row) for row in button_rows)
        length = length_hint or detect_word_length(msg, total)
        if not length:
            sizes = [len(row) for row in button_rows if MIN_LENGTH <= len(row) <= MAX_LENGTH]
            counts = Counter(sizes)
            if counts:
                candidate, count = counts.most_common(1)[0]
                if len(counts) == 1 or count > len(sizes) / 2:
                    length = candidate
        if not length:
            return [], 0
        return [row for row in button_rows if len(row) == length], length
    try:
        raw_bytes = bytes(msg)
    except Exception:
        try:
            raw_bytes = str(msg.to_dict()).encode("utf-8", errors="ignore")
        except Exception:
            raw_bytes = b""
    tokens = _extract_status_tokens(raw_bytes)
    if not tokens:
        return [], (length_hint or detect_word_length(msg))
    length = length_hint or detect_word_length(msg, len(tokens))
    if not length:
        divisors = [size for size in range(MIN_LENGTH, MAX_LENGTH + 1) if len(tokens) >= size and len(tokens) % size == 0]
        if len(divisors) == 1:
            length = divisors[0]
        else:
            return [], 0
    if len(tokens) % length:
        return [], length
    return [tokens[i:i + length] for i in range(0, len(tokens), length)], length


def solve_wordseek(length, green_pat, minimum_counts, maximum_counts=None, bad_positions=None):
    if not MIN_LENGTH <= length <= MAX_LENGTH:
        return []
    maximum_counts = maximum_counts or {}
    bad_positions = bad_positions or {}
    results = []
    for word in ALL_WORDS:
        if len(word) != length:
            continue
        if any(green_pat[pos] != "." and word[pos] != green_pat[pos]
               for pos in range(length)):
            continue
        counts = Counter(word)
        if any(counts[letter] < needed for letter, needed in minimum_counts.items()):
            continue
        if any(counts[letter] > maximum for letter, maximum in maximum_counts.items()):
            continue
        if any(word[pos] in letters for pos, letters in bad_positions.items()):
            continue
        results.append(word)

    frequency = _WORD_FREQUENCY or Counter("ETAOINSHRDLU")
    results.sort(key=lambda word: (
        len(set(word)) != len(word),
        -sum(frequency.get(letter, 0) for letter in set(word)),
        word,
    ))
    return results


def get_matches_from_board(game_rows, length):
    if not MIN_LENGTH <= length <= MAX_LENGTH:
        return [], [], set(), set()

    green = ["."] * length
    minimum_counts = Counter()
    maximum_counts = {}
    bad_positions = defaultdict(set)
    raw_reds = set()

    for row in game_rows:
        if len(row) != length:
            continue
        row_present = Counter()
        row_absent = Counter()
        for position, (status, letter) in enumerate(row):
            status, letter = (status or "").lower(), (letter or "").upper()
            if len(letter) != 1 or not letter.isalpha():
                continue
            if status in STATUS_GREEN:
                if green[position] not in (".", letter):
                    return [], green, set(minimum_counts), raw_reds
                green[position] = letter
                row_present[letter] += 1
            elif status in STATUS_YELLOW:
                row_present[letter] += 1
                bad_positions[position].add(letter)
            elif status in STATUS_RED:
                row_absent[letter] += 1
                bad_positions[position].add(letter)

        # Across guesses take the strongest per-row minimum, not a sum.
        for letter, count in row_present.items():
            minimum_counts[letter] = max(minimum_counts[letter], count)
        for letter in row_absent:
            maximum_counts[letter] = min(
                maximum_counts.get(letter, length),
                row_present.get(letter, 0),
            )
            if row_present.get(letter, 0) == 0:
                raw_reds.add(letter)

    for position, letter in enumerate(green):
        if letter != ".":
            bad_positions[position].discard(letter)

    yellows = {
        letter for letter, count in minimum_counts.items()
        if count > green.count(letter)
    }
    reds = raw_reds - set(green) - yellows
    matches = solve_wordseek(
        length, green, minimum_counts, maximum_counts, bad_positions
    )
    return matches, green, yellows, reds


def _signature(message):
    try:
        payload = bytes(message)
    except Exception:
        payload = (getattr(message, "raw_text", "") or "").encode(
            "utf-8", errors="ignore"
        )
    return getattr(message, "raw_text", "") or "", payload


async def _log_saved(user_client, message):
    try:
        await user_client.send_message("me", message)
    except Exception as exc:
        print(f"[WORDSEEK] Saved Messages log failed: {exc}")


async def _find_latest_board(user_client, chat_id, limit=25, include_empty=False, length_hint=None):
    async for message in user_client.iter_messages(chat_id, limit=limit):
        rows, length = extract_from_raw_bytes(message, length_hint=length_hint)
        if rows and length:
            return message, rows, length
        if include_empty and length and (getattr(message, "reply_markup", None) or "word" in (message.raw_text or "").lower()):
            return message, [], length
    return None, [], 0


async def _wait_for_update(user_client, chat_id, sent, current,
                           previous_signature, board_sender_id, game_key=None,
                           length_hint=None, timeout=16):
    for _ in range(timeout * 2):
        if game_key is not None and game_key not in _ACTIVE_GAMES:
            return None, "STOPPED"
        await asyncio.sleep(0.5)
        if game_key is not None and game_key not in _ACTIVE_GAMES:
            return None, "STOPPED"
        # Some WordSeek bots edit the original board message in place.
        if current is not None:
            try:
                refreshed = await user_client.get_messages(chat_id, ids=current.id)
                if refreshed and _signature(refreshed) != previous_signature:
                    text = (refreshed.raw_text or "").lower()
                    if any(word in text for word in WIN_KEYWORDS):
                        return refreshed, "WIN"
                    if any(word in text for word in INVALID_KEYWORDS):
                        return refreshed, "INVALID"
                    if any(word in text for word in END_KEYWORDS):
                        return refreshed, "END"
                    rows, length = extract_from_raw_bytes(refreshed, length_hint=length_hint)
                    if rows and length:
                        return refreshed, "BOARD"
            except Exception:
                pass
        async for message in user_client.iter_messages(chat_id, limit=12):
            if message.id <= sent.id:
                continue
            if board_sender_id is not None and message.sender_id != board_sender_id:
                continue
            text = (message.raw_text or "").lower()
            if any(word in text for word in WIN_KEYWORDS):
                return message, "WIN"
            if any(word in text for word in INVALID_KEYWORDS):
                return message, "INVALID"
            if any(word in text for word in END_KEYWORDS):
                return message, "END"
            rows, length = extract_from_raw_bytes(message, length_hint=length_hint)
            if rows and length:
                return message, "BOARD"
    return None, "TIMEOUT"


def register_wordseek_handlers(user_client, prefix, refresh_self_id, is_authorized):
    """Register commands using closures bound to one user session."""
    client_key = id(user_client)

    async def allowed(event):
        self_id = await refresh_self_id()
        return is_authorized(event.sender_id, self_id)

    @user_client.on(events.NewMessage(outgoing=True, pattern=rf"(?i)^{prefix}search(?:\s+([3-7]))?$"))
    async def search_handler(event):
        if not await allowed(event):
            return
        if not await ensure_lexicon():
            await event.reply("WordSeek dictionary is unavailable. Check Railway network access or deploy words_alpha.txt.")
            return
        override = event.pattern_match.group(1)
        length_hint = int(override) if override else None
        target = await event.get_reply_message() if event.is_reply else None
        rows, length = extract_from_raw_bytes(target, length_hint=length_hint) if target else ([], 0)
        if not rows:
            target, rows, length = await _find_latest_board(
                user_client, event.chat_id, length_hint=length_hint
            )
        if override:
            length = length_hint
        if not rows or not length:
            await event.reply("Board detect nahi hua. Active WordSeek grid par reply karke .search bhejein. .raw se diagnostics dekhein.")
            return
        matches, green, yellow, red = get_matches_from_board(rows, length)
        if not matches:
            await event.reply(
                f"No candidates for {length}L board.\n"
                f"Pattern: {''.join(green)}\n"
                f"Present: {''.join(sorted(yellow)) or '-'}\n"
                f"Excluded: {''.join(sorted(red)) or '-'}"
            )
            return
        choices = ", ".join(matches[:12])
        await event.reply(
            f"WordSeek · {length} letters\nBest: {matches[0]}\n"
            f"Candidates ({len(matches)}): {choices}"
        )

    @user_client.on(events.NewMessage(outgoing=True, pattern=rf"(?i)^{prefix}g(?:\s+([3-7]))?$"))
    async def auto_game_handler(event):
        if not await allowed(event):
            return
        if not await ensure_lexicon():
            await event.reply("WordSeek dictionary is unavailable. Check Railway network access or deploy words_alpha.txt.")
            return
        chat_id = event.chat_id
        game_key = (client_key, chat_id)
        if game_key in _ACTIVE_GAMES:
            await event.reply("WordSeek is already running here. Use .s to stop.")
            return

        override = event.pattern_match.group(1)
        length_hint = int(override) if override else None
        target = await event.get_reply_message() if event.is_reply else None
        rows, length = extract_from_raw_bytes(target, length_hint=length_hint) if target else ([], 0)
        if not rows:
            target, rows, length = await _find_latest_board(
                user_client, chat_id, include_empty=True, length_hint=length_hint
            )
        if override:
            length = length_hint
        if target is None or not length:
            await event.reply("Active WordSeek board nahi mila. Board par reply karke .g bhejein.")
            return

        _ACTIVE_GAMES.add(game_key)
        tried = set()
        current = target
        board_sender_id = target.sender_id
        try:
            for _turn in range(30):
                if game_key not in _ACTIVE_GAMES:
                    break
                current_text = (current.raw_text or "").lower()
                if any(word in current_text for word in WIN_KEYWORDS):
                    await _log_saved(user_client, f"WordSeek finished in chat {chat_id}.")
                    break
                if any(word in current_text for word in END_KEYWORDS):
                    await _log_saved(user_client, f"WordSeek game already ended in chat {chat_id}; no further guesses sent.")
                    break

                rows, detected = extract_from_raw_bytes(current, length_hint=length)
                if rows and detected:
                    if detected != length:
                        await _log_saved(user_client, f"WordSeek board length changed unexpectedly in chat {chat_id}: {length} -> {detected}; stopped safely.")
                        break
                    length = detected
                if not MIN_LENGTH <= length <= MAX_LENGTH:
                    await _log_saved(user_client, f"WordSeek could not confirm word length in chat {chat_id}.")
                    break

                if rows:
                    candidates, green, yellow, red = get_matches_from_board(rows, length)
                else:
                    candidates = solve_wordseek(length, ["."] * length, Counter(), {}, {})
                    candidates = [word for word in candidates if len(set(word)) == len(word)]
                    green, yellow, red = ["."] * length, set(), set()
                candidates = [word for word in candidates if word not in tried]
                if not candidates:
                    await _log_saved(
                        user_client,
                        f"WordSeek stopped: no candidates ({length}L) in chat {chat_id}. "
                        f"Pattern: {''.join(green)}; present: {''.join(sorted(yellow)) or '-'}",
                    )
                    break

                guess = candidates[0]
                tried.add(guess)
                previous = _signature(current)
                sent = await user_client.send_message(chat_id, guess)
                updated, state = await _wait_for_update(
                    user_client, chat_id, sent, current, previous,
                    board_sender_id, game_key=game_key, length_hint=length,
                )
                if state == "WIN":
                    await _log_saved(user_client, f"WordSeek solved in chat {chat_id}: {guess}.")
                    break
                if state == "END":
                    await _log_saved(user_client, f"WordSeek game ended in chat {chat_id}; solver stopped.")
                    break
                if state == "INVALID":
                    continue
                if state == "STOPPED":
                    break
                if state != "BOARD" or updated is None:
                    await _log_saved(
                        user_client,
                        f"WordSeek got no board update after {guess} in chat {chat_id}; stopped safely.",
                    )
                    break
                current = updated
                await asyncio.sleep(1.0)
        except Exception as exc:
            await _log_saved(
                user_client,
                f"WordSeek error in chat {chat_id}: {type(exc).__name__}: {exc}",
            )
            raise
        finally:
            _ACTIVE_GAMES.discard(game_key)

    @user_client.on(events.NewMessage(outgoing=True, pattern=rf"(?i)^{prefix}s$"))
    async def stop_handler(event):
        if not await allowed(event):
            return
        game_key = (client_key, event.chat_id)
        if game_key in _ACTIVE_GAMES:
            _ACTIVE_GAMES.discard(game_key)
            await event.reply("WordSeek solver stopped.")
        else:
            await event.reply("No WordSeek solver is running in this chat.")

    @user_client.on(events.NewMessage(outgoing=True, pattern=rf"(?i)^{prefix}raw$"))
    async def raw_handler(event):
        if not await allowed(event):
            return
        target = await event.get_reply_message() if event.is_reply else None
        if target is None:
            target, _, _ = await _find_latest_board(user_client, event.chat_id)
        if target is None:
            await event.reply("Reply to a WordSeek grid with .raw; no recent board was found.")
            return
        rows, length = extract_from_raw_bytes(target)
        button_rows = _button_text_rows(target)
        button_text = " | ".join(" / ".join(row) for row in button_rows[:8]) or "none"
        statuses = " ".join(f"{status}:{letter}" for row in rows for status, letter in row) or "none"
        try:
            raw_bytes = bytes(target)
        except Exception:
            raw_bytes = b""
        raw_parts = re.findall(rb"[A-Za-z0-9_:]{2,}", raw_bytes)
        raw_dump = ", ".join(part.decode("utf-8", errors="replace") for part in raw_parts[:45]) or "none"
        await event.reply(
            f"WordSeek diagnostics\\nMessage: {target.id}\\n"
            f"Sender: {target.sender_id}\\nLength: {length or 'unknown'}\\n"
            f"Rows: {len(rows)}\\nStatuses: {statuses[:650]}\\n"
            f"Buttons: {button_text[:500]}\\nRaw packet: {raw_dump[:900]}"
        )

    return True
