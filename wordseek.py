import os
import urllib.request
import asyncio
import re
import traceback
from collections import defaultdict
from telethon import events
try:
    import nltk
except ImportError:
    nltk = None

# ==========================================
# 1. MAX LEXICON LOADER (3.7 LAKH+ WORDS)
# ==========================================
DICT_FILE = "words_alpha.txt"
DICT_URL = "https://raw.githubusercontent.com/dwyl/english-words/master/words_alpha.txt"


def load_max_lexicon():
    lexicon = set()

    if not os.path.exists(DICT_FILE):
        print("⚡ Downloading 370k+ Master Lexicon...")
        try:
            urllib.request.urlretrieve(DICT_URL, DICT_FILE)
        except Exception as e:
            print(f"⚠️ Lexicon download skipped ({e}), using NLTK + WordNet fallback.")

    if os.path.exists(DICT_FILE):
        with open(DICT_FILE, "r", encoding="utf-8") as f:
            for line in f:
                w = line.strip().upper()
                if 3 <= len(w) <= 7 and w.isalpha():
                    lexicon.add(w)

    try:
        if nltk is None:
            raise LookupError('NLTK is not installed')
        from nltk.corpus import words, wordnet
        lexicon.update(w.upper() for w in words.words() if 3 <= len(w) <= 7 and w.isalpha())
        lexicon.update(w.upper() for w in wordnet.all_lemma_names() if 3 <= len(w) <= 7 and w.isalpha())
    except LookupError:
        if nltk is not None:
            nltk.download('words', quiet=True)
            nltk.download('wordnet', quiet=True)
            from nltk.corpus import words, wordnet
            lexicon.update(w.upper() for w in words.words() if 3 <= len(w) <= 7 and w.isalpha())
            lexicon.update(w.upper() for w in wordnet.all_lemma_names() if 3 <= len(w) <= 7 and w.isalpha())

    # Generate common inflections cleanly
    base_words = list(lexicon)
    for w in base_words:
        if len(w) <= 6:
            lexicon.add(w + "S")
        if len(w) <= 5:
            lexicon.add(w + "ED")
            lexicon.add(w + "ER")
            if w.endswith("E"):
                lexicon.add(w + "D")
                lexicon.add(w + "R")
        if len(w) <= 4:
            lexicon.add(w + "ING")
            if w.endswith("E"):
                lexicon.add(w[:-1] + "ING")

    return {w for w in lexicon if 3 <= len(w) <= 7}


try:
    ALL_WORDS = load_max_lexicon()
except Exception as exc:
    ALL_WORDS = set()
    print(f"[WORDSEEK] Dictionary load failed: {exc}")

active_games = set()

WIN_KEYWORDS = (
    "congrats",
    "guessed the word",
    "guessed it",
    "game over",
    "30/30 guesses",
    "the word was",
    "correct word",
    "won!",
    "you win",
)


async def log_to_saved(text: str):
    """Send all errors/halts directly to Saved Messages silently."""
    try:
        await client.send_message("me", text)
    except Exception:
        print(f"[SAVED_LOG_FAILED] {text}")


# ==========================================
# 2. PACKET & BOARD PARSER (3-7 LETTERS)
# ==========================================
def detect_word_length(msg, total_tokens=0):
    if not msg:
        return 0

    # 1. Exact button column count (most reliable for 4, 5, 6, 7 letter grids)
    if getattr(msg, 'reply_markup', None):
        rows = getattr(msg.reply_markup, 'rows', [])
        for r in rows:
            btns = getattr(r, 'buttons', [])
            if 3 <= len(btns) <= 7:
                return len(btns)

    text_blob = (getattr(msg, 'raw_text', '') or '') + " " + (getattr(msg, 'message', '') or '')

    # 2. Explicit "4-letter" / "4 letter" text match
    len_match = re.search(r'([3-7])\s*-?\s*letter', text_blob, re.IGNORECASE)
    if len_match:
        return int(len_match.group(1))

    # 3. Guess counter math (e.g., 5/30 guesses with 20 tokens -> 20 // 5 = 4)
    guess_match = re.search(r'(\d+)\s*/\s*\d+\s*guess', text_blob, re.IGNORECASE)
    if guess_match and total_tokens > 0:
        num_guesses = int(guess_match.group(1))
        if num_guesses > 0 and total_tokens % num_guesses == 0:
            calc_len = total_tokens // num_guesses
            if 3 <= calc_len <= 7:
                return calc_len

    return 0


def extract_from_raw_bytes(msg):
    if not msg:
        return [], 0

    try:
        raw_bytes = bytes(msg)
    except Exception:
        raw_bytes = str(msg.to_dict()).encode('utf-8', errors='ignore')

    tokens = re.findall(rb'[A-Za-z0-9_]{1,6}:([A-Za-z_]+):([A-Za-z])(?![A-Za-z0-9_])', raw_bytes)

    parsed_items = []
    for status_b, letter_b in tokens:
        status = status_b.decode('utf-8', errors='ignore').lower()
        letter = letter_b.decode('utf-8', errors='ignore').upper()
        if letter.isalpha() and len(letter) == 1:
            parsed_items.append((status, letter))

    detected_len = detect_word_length(msg, len(parsed_items))

    # Fallback divisibility check (4 prioritized properly)
    if not detected_len and parsed_items:
        for candidate_len in (4, 5, 6, 7, 3):
            if len(parsed_items) % candidate_len == 0:
                detected_len = candidate_len
                break

    if not detected_len:
        detected_len = 4

    game_rows = []
    if parsed_items:
        for i in range(0, len(parsed_items), detected_len):
            chunk = parsed_items[i:i + detected_len]
            if len(chunk) == detected_len:
                game_rows.append(chunk)

    return game_rows, detected_len


def solve_wordseek(length, green_pat, yellow_letters, red_letters, bad_positions):
    regex = re.compile("^" + "".join(green_pat) + "$")
    y_set = set(yellow_letters)
    r_set = set(red_letters)

    results = []
    for w in ALL_WORDS:
        if len(w) != length:
            continue
        if not regex.match(w):
            continue
        if r_set and any(ch in r_set for ch in w):
            continue
        if y_set and not y_set.issubset(set(w)):
            continue
        if any(w[pos] in bad_chars for pos, bad_chars in bad_positions.items()):
            continue
        results.append(w)

    common_chars = set("ETAOINSHRDLU")
    results.sort(
        key=lambda w: (
            len(set(w)) != len(w),
            -sum(1 for c in w if c in common_chars),
            w
        )
    )
    return results


def get_matches_from_board(game_rows, length):
    known_green = ['.'] * length
    yellows = set()
    raw_reds = set()
    bad_positions = defaultdict(set)

    for row in game_rows:
        row_active = set()
        for pos, (status, letter) in enumerate(row):
            if pos >= length:
                continue
            if status in ("correct", "match", "green"):
                known_green[pos] = letter
                row_active.add(letter)
            elif status not in ("absent", "red", "wrong"):
                yellows.add(letter)
                bad_positions[pos].add(letter)
                row_active.add(letter)

        for pos, (status, letter) in enumerate(row):
            if pos >= length:
                continue
            if status in ("absent", "red", "wrong"):
                bad_positions[pos].add(letter)
                if letter not in row_active:
                    raw_reds.add(letter)

    confirmed_present = set(known_green) | yellows
    reds = raw_reds - confirmed_present
    matches = solve_wordseek(length, known_green, yellows, reds, bad_positions)
    return matches, known_green, yellows, reds





def register_wordseek_handlers(user_client, prefix, refresh_self_id, is_authorized):
    global client
    client = user_client
    # ==========================================
    # 3. /SEARCH COMMAND
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=rf'(?i)^{prefix}search(?:\s+([3-7]))?))
    async def handle_auto_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        try:
            override_len = event.pattern_match.group(1)
            game_rows = []
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                game_rows, length = extract_from_raw_bytes(reply)
    
            if not game_rows:
                async for msg in client.iter_messages(event.chat_id, limit=15):
                    game_rows, length = extract_from_raw_bytes(msg)
                    if game_rows:
                        break
    
            if override_len:
                length = int(override_len)
    
            if not game_rows:
                await event.delete()
                await log_to_saved("⚠️ **`[NO_BOARD_DETECTED]`** — Reply to an active WordSeek grid.")
                return
    
            matches, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
            if not matches:
                await event.delete()
                await log_to_saved(
                    f"🚫 **`[LEXICON_EXHAUSTED // {length}L]`**\n"
                    f"▸ **Pattern:** `{''.join(known_green)}`\n"
                    f"▸ **Present:** `{''.join(sorted(yellows)) or 'NONE'}`\n"
                    f"▸ **Excluded:** `{''.join(sorted(reds)) or 'NONE'}`"
                )
                return
    
            best = matches[0]
            alternatives = ", ".join(f"`{w}`" for w in matches[1:12])
    
            response = f"🎯 **Optimal Match ({length}-Letter):** `{best}`"
            if alternatives:
                response += f"\n⚡ **Candidates ({len(matches)}):** {alternatives}"
    
            await event.reply(response)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[SEARCH_FAULT]`**\n`{str(e)}`")
    
    
    # ==========================================
    # 4. /G AUTO-SOLVER ENGINE
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=rf'(?i)^{prefix}g(?:\s+([3-7]))?))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=rf'(?i)^{prefix}s))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=rf'(?i)^{prefix}raw))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        try:
            override_len = event.pattern_match.group(1)
            game_rows = []
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                game_rows, length = extract_from_raw_bytes(reply)
    
            if not game_rows:
                async for msg in client.iter_messages(event.chat_id, limit=15):
                    game_rows, length = extract_from_raw_bytes(msg)
                    if game_rows:
                        break
    
            if override_len:
                length = int(override_len)
    
            if not game_rows:
                await event.delete()
                await log_to_saved("⚠️ **`[NO_BOARD_DETECTED]`** — Reply to an active WordSeek grid.")
                return
    
            matches, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
            if not matches:
                await event.delete()
                await log_to_saved(
                    f"🚫 **`[LEXICON_EXHAUSTED // {length}L]`**\n"
                    f"▸ **Pattern:** `{''.join(known_green)}`\n"
                    f"▸ **Present:** `{''.join(sorted(yellows)) or 'NONE'}`\n"
                    f"▸ **Excluded:** `{''.join(sorted(reds)) or 'NONE'}`"
                )
                return
    
            best = matches[0]
            alternatives = ", ".join(f"`{w}`" for w in matches[1:12])
    
            response = f"🎯 **Optimal Match ({length}-Letter):** `{best}`"
            if alternatives:
                response += f"\n⚡ **Candidates ({len(matches)}):** {alternatives}"
    
            await event.reply(response)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[SEARCH_FAULT]`**\n`{str(e)}`")
    
    
    # ==========================================
    # 4. /G AUTO-SOLVER ENGINE
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/g(?:\s+([3-7]))?$'))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        try:
            override_len = event.pattern_match.group(1)
            game_rows = []
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                game_rows, length = extract_from_raw_bytes(reply)
    
            if not game_rows:
                async for msg in client.iter_messages(event.chat_id, limit=15):
                    game_rows, length = extract_from_raw_bytes(msg)
                    if game_rows:
                        break
    
            if override_len:
                length = int(override_len)
    
            if not game_rows:
                await event.delete()
                await log_to_saved("⚠️ **`[NO_BOARD_DETECTED]`** — Reply to an active WordSeek grid.")
                return
    
            matches, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
            if not matches:
                await event.delete()
                await log_to_saved(
                    f"🚫 **`[LEXICON_EXHAUSTED // {length}L]`**\n"
                    f"▸ **Pattern:** `{''.join(known_green)}`\n"
                    f"▸ **Present:** `{''.join(sorted(yellows)) or 'NONE'}`\n"
                    f"▸ **Excluded:** `{''.join(sorted(reds)) or 'NONE'}`"
                )
                return
    
            best = matches[0]
            alternatives = ", ".join(f"`{w}`" for w in matches[1:12])
    
            response = f"🎯 **Optimal Match ({length}-Letter):** `{best}`"
            if alternatives:
                response += f"\n⚡ **Candidates ({len(matches)}):** {alternatives}"
    
            await event.reply(response)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[SEARCH_FAULT]`**\n`{str(e)}`")
    
    
    # ==========================================
    # 4. /G AUTO-SOLVER ENGINE
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/g(?:\s+([3-7]))?$'))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        try:
            override_len = event.pattern_match.group(1)
            game_rows = []
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                game_rows, length = extract_from_raw_bytes(reply)
    
            if not game_rows:
                async for msg in client.iter_messages(event.chat_id, limit=15):
                    game_rows, length = extract_from_raw_bytes(msg)
                    if game_rows:
                        break
    
            if override_len:
                length = int(override_len)
    
            if not game_rows:
                await event.delete()
                await log_to_saved("⚠️ **`[NO_BOARD_DETECTED]`** — Reply to an active WordSeek grid.")
                return
    
            matches, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
            if not matches:
                await event.delete()
                await log_to_saved(
                    f"🚫 **`[LEXICON_EXHAUSTED // {length}L]`**\n"
                    f"▸ **Pattern:** `{''.join(known_green)}`\n"
                    f"▸ **Present:** `{''.join(sorted(yellows)) or 'NONE'}`\n"
                    f"▸ **Excluded:** `{''.join(sorted(reds)) or 'NONE'}`"
                )
                return
    
            best = matches[0]
            alternatives = ", ".join(f"`{w}`" for w in matches[1:12])
    
            response = f"🎯 **Optimal Match ({length}-Letter):** `{best}`"
            if alternatives:
                response += f"\n⚡ **Candidates ({len(matches)}):** {alternatives}"
    
            await event.reply(response)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[SEARCH_FAULT]`**\n`{str(e)}`")
    
    
    # ==========================================
    # 4. /G AUTO-SOLVER ENGINE
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/g(?:\s+([3-7]))?$'))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        try:
            override_len = event.pattern_match.group(1)
            game_rows = []
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                game_rows, length = extract_from_raw_bytes(reply)
    
            if not game_rows:
                async for msg in client.iter_messages(event.chat_id, limit=15):
                    game_rows, length = extract_from_raw_bytes(msg)
                    if game_rows:
                        break
    
            if override_len:
                length = int(override_len)
    
            if not game_rows:
                await event.delete()
                await log_to_saved("⚠️ **`[NO_BOARD_DETECTED]`** — Reply to an active WordSeek grid.")
                return
    
            matches, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
            if not matches:
                await event.delete()
                await log_to_saved(
                    f"🚫 **`[LEXICON_EXHAUSTED // {length}L]`**\n"
                    f"▸ **Pattern:** `{''.join(known_green)}`\n"
                    f"▸ **Present:** `{''.join(sorted(yellows)) or 'NONE'}`\n"
                    f"▸ **Excluded:** `{''.join(sorted(reds)) or 'NONE'}`"
                )
                return
    
            best = matches[0]
            alternatives = ", ".join(f"`{w}`" for w in matches[1:12])
    
            response = f"🎯 **Optimal Match ({length}-Letter):** `{best}`"
            if alternatives:
                response += f"\n⚡ **Candidates ({len(matches)}):** {alternatives}"
    
            await event.reply(response)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[SEARCH_FAULT]`**\n`{str(e)}`")
    
    
    # ==========================================
    # 4. /G AUTO-SOLVER ENGINE
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/g(?:\s+([3-7]))?$'))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        try:
            override_len = event.pattern_match.group(1)
            game_rows = []
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                game_rows, length = extract_from_raw_bytes(reply)
    
            if not game_rows:
                async for msg in client.iter_messages(event.chat_id, limit=15):
                    game_rows, length = extract_from_raw_bytes(msg)
                    if game_rows:
                        break
    
            if override_len:
                length = int(override_len)
    
            if not game_rows:
                await event.delete()
                await log_to_saved("⚠️ **`[NO_BOARD_DETECTED]`** — Reply to an active WordSeek grid.")
                return
    
            matches, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
            if not matches:
                await event.delete()
                await log_to_saved(
                    f"🚫 **`[LEXICON_EXHAUSTED // {length}L]`**\n"
                    f"▸ **Pattern:** `{''.join(known_green)}`\n"
                    f"▸ **Present:** `{''.join(sorted(yellows)) or 'NONE'}`\n"
                    f"▸ **Excluded:** `{''.join(sorted(reds)) or 'NONE'}`"
                )
                return
    
            best = matches[0]
            alternatives = ", ".join(f"`{w}`" for w in matches[1:12])
    
            response = f"🎯 **Optimal Match ({length}-Letter):** `{best}`"
            if alternatives:
                response += f"\n⚡ **Candidates ({len(matches)}):** {alternatives}"
    
            await event.reply(response)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[SEARCH_FAULT]`**\n`{str(e)}`")
    
    
    # ==========================================
    # 4. /G AUTO-SOLVER ENGINE
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/g(?:\s+([3-7]))?$'))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        try:
            override_len = event.pattern_match.group(1)
            game_rows = []
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                game_rows, length = extract_from_raw_bytes(reply)
    
            if not game_rows:
                async for msg in client.iter_messages(event.chat_id, limit=15):
                    game_rows, length = extract_from_raw_bytes(msg)
                    if game_rows:
                        break
    
            if override_len:
                length = int(override_len)
    
            if not game_rows:
                await event.delete()
                await log_to_saved("⚠️ **`[NO_BOARD_DETECTED]`** — Reply to an active WordSeek grid.")
                return
    
            matches, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
            if not matches:
                await event.delete()
                await log_to_saved(
                    f"🚫 **`[LEXICON_EXHAUSTED // {length}L]`**\n"
                    f"▸ **Pattern:** `{''.join(known_green)}`\n"
                    f"▸ **Present:** `{''.join(sorted(yellows)) or 'NONE'}`\n"
                    f"▸ **Excluded:** `{''.join(sorted(reds)) or 'NONE'}`"
                )
                return
    
            best = matches[0]
            alternatives = ", ".join(f"`{w}`" for w in matches[1:12])
    
            response = f"🎯 **Optimal Match ({length}-Letter):** `{best}`"
            if alternatives:
                response += f"\n⚡ **Candidates ({len(matches)}):** {alternatives}"
    
            await event.reply(response)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[SEARCH_FAULT]`**\n`{str(e)}`")
    
    
    # ==========================================
    # 4. /G AUTO-SOLVER ENGINE
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/g(?:\s+([3-7]))?$'))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        try:
            override_len = event.pattern_match.group(1)
            game_rows = []
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                game_rows, length = extract_from_raw_bytes(reply)
    
            if not game_rows:
                async for msg in client.iter_messages(event.chat_id, limit=15):
                    game_rows, length = extract_from_raw_bytes(msg)
                    if game_rows:
                        break
    
            if override_len:
                length = int(override_len)
    
            if not game_rows:
                await event.delete()
                await log_to_saved("⚠️ **`[NO_BOARD_DETECTED]`** — Reply to an active WordSeek grid.")
                return
    
            matches, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
            if not matches:
                await event.delete()
                await log_to_saved(
                    f"🚫 **`[LEXICON_EXHAUSTED // {length}L]`**\n"
                    f"▸ **Pattern:** `{''.join(known_green)}`\n"
                    f"▸ **Present:** `{''.join(sorted(yellows)) or 'NONE'}`\n"
                    f"▸ **Excluded:** `{''.join(sorted(reds)) or 'NONE'}`"
                )
                return
    
            best = matches[0]
            alternatives = ", ".join(f"`{w}`" for w in matches[1:12])
    
            response = f"🎯 **Optimal Match ({length}-Letter):** `{best}`"
            if alternatives:
                response += f"\n⚡ **Candidates ({len(matches)}):** {alternatives}"
    
            await event.reply(response)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[SEARCH_FAULT]`**\n`{str(e)}`")
    
    
    # ==========================================
    # 4. /G AUTO-SOLVER ENGINE
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/g(?:\s+([3-7]))?$'))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
))
    async def handle_auto_search(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        try:
            override_len = event.pattern_match.group(1)
            game_rows = []
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                game_rows, length = extract_from_raw_bytes(reply)
    
            if not game_rows:
                async for msg in client.iter_messages(event.chat_id, limit=15):
                    game_rows, length = extract_from_raw_bytes(msg)
                    if game_rows:
                        break
    
            if override_len:
                length = int(override_len)
    
            if not game_rows:
                await event.delete()
                await log_to_saved("⚠️ **`[NO_BOARD_DETECTED]`** — Reply to an active WordSeek grid.")
                return
    
            matches, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
            if not matches:
                await event.delete()
                await log_to_saved(
                    f"🚫 **`[LEXICON_EXHAUSTED // {length}L]`**\n"
                    f"▸ **Pattern:** `{''.join(known_green)}`\n"
                    f"▸ **Present:** `{''.join(sorted(yellows)) or 'NONE'}`\n"
                    f"▸ **Excluded:** `{''.join(sorted(reds)) or 'NONE'}`"
                )
                return
    
            best = matches[0]
            alternatives = ", ".join(f"`{w}`" for w in matches[1:12])
    
            response = f"🎯 **Optimal Match ({length}-Letter):** `{best}`"
            if alternatives:
                response += f"\n⚡ **Candidates ({len(matches)}):** {alternatives}"
    
            await event.reply(response)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[SEARCH_FAULT]`**\n`{str(e)}`")
    
    
    # ==========================================
    # 4. /G AUTO-SOLVER ENGINE
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/g(?:\s+([3-7]))?$'))
    async def handle_auto_game(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        chat_id = event.chat_id
        if chat_id in active_games:
            await event.delete()
            await log_to_saved(f"⚙️ **`[ENGINE_BUSY]`** — Already running in chat `{chat_id}`. Use `/s` to stop.")
            return
    
        try:
            override_len = event.pattern_match.group(1)
            target_msg = None
            length = 0
    
            if event.is_reply:
                reply = await event.get_reply_message()
                r_rows, r_len = extract_from_raw_bytes(reply)
                if r_rows or re.search(r'[3-7]\s*-?\s*letter', (reply.raw_text or ""), re.IGNORECASE):
                    target_msg = reply
                    length = r_len
    
            if not target_msg:
                async for msg in client.iter_messages(chat_id, limit=15):
                    r_rows, r_len = extract_from_raw_bytes(msg)
                    if r_rows or re.search(r'[3-7]\s*-?\s*letter', (msg.raw_text or ""), re.IGNORECASE):
                        target_msg = msg
                        length = r_len
                        break
    
            await event.delete()
    
            if not target_msg:
                await log_to_saved(f"⚠️ **`[TARGET_NOT_FOUND]`** — No active 3–7L session in `{chat_id}`.")
                return
    
            if override_len:
                length = int(override_len)
    
            if not (3 <= length <= 7):
                length = 4
    
            active_games.add(chat_id)
            tried_words = set()
            current_msg = target_msg
    
            while chat_id in active_games:
                raw_txt = (current_msg.raw_text or "").lower()
    
                # Stop cleanly if game already completed
                if any(k in raw_txt for k in WIN_KEYWORDS):
                    break
    
                game_rows, detected_len = extract_from_raw_bytes(current_msg)
                if not override_len and (3 <= detected_len <= 7):
                    length = detected_len
    
                if not game_rows:
                    candidates = [w for w in ALL_WORDS if len(w) == length and len(set(w)) == length]
                    candidates.sort(key=lambda w: sum(1 for c in w if c in "ETAOINSR"), reverse=True)
                    known_green, yellows, reds = ['.'] * length, set(), set()
                else:
                    candidates, known_green, yellows, reds = get_matches_from_board(game_rows, length)
    
                candidates = [w for w in candidates if w not in tried_words]
    
                if not candidates:
                    await log_to_saved(
                        f"🚫 **`[SOLVER_HALTED // {length}L]`** (Chat `{chat_id}`)\n"
                        f"▸ **Mask:** `{''.join(known_green)}` | **In:** `{''.join(sorted(yellows)) or '-'}`"
                    )
                    break
    
                best_word = candidates[0]
                tried_words.add(best_word)
    
                sent_msg = await client.send_message(chat_id, best_word)
    
                next_msg = None
                game_finished = False
    
                for _ in range(16):
                    if chat_id not in active_games:
                        break
                    await asyncio.sleep(0.5)
                    async for msg in client.iter_messages(chat_id, limit=6):
                        if msg.id > sent_msg.id:
                            m_text = (msg.raw_text or "").lower()
                            if any(k in m_text for k in WIN_KEYWORDS):
                                game_finished = True
                                next_msg = msg
                                break
                            if "is not a valid" in m_text:
                                next_msg = "INVALID"
                                break
                            new_rows, _ = extract_from_raw_bytes(msg)
                            if new_rows or "guesses" in m_text:
                                next_msg = msg
                                break
                    if next_msg:
                        break
    
                if game_finished or chat_id not in active_games:
                    break
    
                if next_msg == "INVALID":
                    continue
                elif next_msg is None:
                    await log_to_saved(f"⏱️ **`[TIMEOUT]`** — WordSeek bot unresponsive in `{chat_id}`. Stopped.")
                    break
                else:
                    current_msg = next_msg
                    await asyncio.sleep(1.8)
    
        except Exception as e:
            print(traceback.format_exc())
            await log_to_saved(f"💥 **`[ENGINE_EXCEPTION]`** (Chat `{chat_id}`)\n`{str(e)}`")
        finally:
            active_games.discard(chat_id)
    
    
    # ==========================================
    # 5. /S (STOP) & /RAW COMMANDS
    # ==========================================
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/s$'))
    async def stop_game_handler(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        await event.delete()
        if event.chat_id in active_games:
            active_games.discard(event.chat_id)
            await log_to_saved(f"🛑 **`[PROCESS_ABORTED]`** — Stopped manually in `{event.chat_id}`.")
        else:
            await log_to_saved(f"ℹ️ **`[IDLE]`** — No active solver running in `{event.chat_id}`.")
    
    
    @client.on(events.NewMessage(outgoing=True, pattern=r'(?i)^/raw$'))
    async def inspect_raw_packet(event):
        self_id = await refresh_self_id()
        if not is_authorized(event.sender_id, self_id):
            return
        if not event.is_reply:
            await event.delete()
            await log_to_saved("⚠️ **`[USAGE]`** — Reply to a WordSeek message with `/raw`.")
            return
    
        reply = await event.get_reply_message()
        raw_bytes = bytes(reply)
        strings = re.findall(rb'[A-Za-z0-9_:]{2,}', raw_bytes)
        decoded = [s.decode('utf-8', errors='ignore') for s in strings]
        await event.delete()
        await log_to_saved(f"📦 **`[RAW_PACKET_DUMP]`**\n`{', '.join(decoded[:45])}`")
    
