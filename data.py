def to_small_caps(text: str) -> str:
    normal = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    small = "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"
    return text.translate(str.maketrans(normal, small))


def _btn_label(emoji: str, title: str) -> str:
    return f"{emoji} {to_small_caps(title)}"


CATEGORIES = {
    "spam": (
        _btn_label("📨", "SPAM"),
        (
            "📨 Spam — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".spam <count> [chatid] <message> [@username]  |  .stopspam\n\n"
            "📝 Explanation\n"
            "Opt-in test messages ke liye limited message task start karein; .stopspam running task ko rokta hai.\n\n"
            "💡 Example\n"
            ".spam 2 Hello!  →  .stopspam\n\n"
            "⚠️ Note\n"
            "Unsolicited bulk messages ya repeated targeting ke liye use na karein.\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "tspam": (
        _btn_label("⏲️", "TIMED SPAM"),
        (
            "⏲️ Timed Spam — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".tspam <time> [chatid/@username] <count> <message>\n\n"
            "📝 Explanation\n"
            "Messages ke beech specified integer delay ke saath repeat kare.\n\n"
            "💡 Example\n"
            ".tspam 1 @username 5 Test\n\n"
            "⚠️ Note\n"
            "<time> integer seconds mein liya jata hai.\n\n"
            "2. Command\n"
            ".stopspam [id]\n\n"
            "📝 Explanation\n"
            "Running timed-spam task ko stop kare.\n\n"
            "💡 Example\n"
            ".stopspam 456\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "raid": (
        _btn_label("💥", "RAID"),
        (
            "💥 Raid — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".raid <count> [chatid] [@username]  |  .stopraid\n\n"
            "📝 Explanation\n"
            "Configured content sequence ko start/stop karta hai. Sirf consent-based, permitted chats mein use karein; kisi ko target ya disturb na karein.\n\n"
            "💡 Example\n"
            ".raid <count>  →  .stopraid\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "sraid": (
        _btn_label("💌", "SHAYARI RAID"),
        (
            "💌 Shayari Raid — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".sraid <count> [username/userid]  |  .stopsraid\n\n"
            "📝 Explanation\n"
            "Shayari sequence ko start/stop karta hai. Sirf recipient ki permission ke saath use karein.\n\n"
            "💡 Example\n"
            ".sraid <count>  →  .stopsraid\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "replyraid": (
        _btn_label("✦", "REPLY AUTOMATION"),
        (
            "✦ 𝗥𝗘𝗣𝗟𝗬 𝗔𝗨𝗧𝗢𝗠𝗔𝗧𝗜𝗢𝗡\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "𝗖𝗢𝗠𝗠𝗔𝗡𝗗𝗦\n"
            "`.replyraid <username/ID>`  — Enable\n"
            "`.dreplyraid <username/ID>` — Disable\n\n"
            "𝗢𝗩𝗘𝗥𝗩𝗜𝗘𝗪\n"
            "Manage the recipient-specific automatic reply setting.\n\n"
            "𝗨𝗦𝗔𝗚𝗘\n"
            "Reply to the person's message, or provide their username/ID.\n\n"
            "𝗡𝗢𝗧𝗘\n"
            "Use this only when the recipient has agreed to receive automated replies.\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "‹ 𝗕𝗔𝗖𝗞 𝗧𝗢 𝗖𝗔𝗧𝗘𝗚𝗢𝗥𝗜𝗘𝗦"
        ),
    ),
    "tagging": (
        _btn_label("🔔", "TAGGING"),
        (
            "🔔 Tagging — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".tagall\n\n"
            "📝 Explanation\n"
            "Group members ko mention karne ka task start kare.\n\n"
            "💡 Example\n"
            ".tagall\n\n"
            "2. Command\n"
            ".stoptagall [id]\n\n"
            "📝 Explanation\n"
            "Running member-tagging task ko stop kare.\n\n"
            "💡 Example\n"
            ".stoptagall 101\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "welcome": (
        _btn_label("🎉", "WELCOME"),
        (
            "🎉 Welcome — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".setwlcm <message>\n\n"
            "📝 Explanation\n"
            "New members ke liye custom welcome message set kare.\n\n"
            "💡 Example\n"
            ".setwlcm Welcome to our group!\n\n"
            "2. Command\n"
            ".stopwlcm\n\n"
            "📝 Explanation\n"
            "Welcome messages disable kare.\n\n"
            "💡 Example\n"
            ".stopwlcm\n\n"
            "3. Command\n"
            ".wlcmmssg\n\n"
            "📝 Explanation\n"
            "Current welcome message configuration show/reset kare.\n\n"
            "💡 Example\n"
            ".wlcmmssg\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "moderation": (
        _btn_label("🚫", "MODERATION"),
        (
            "🚫 Moderation — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".ban @username [reason]\n\n"
            "📝 Explanation\n"
            "User ko group se ban kare.\n\n"
            "💡 Example\n"
            ".ban @username Spamming\n\n"
            "2. Command\n"
            ".unban @username\n\n"
            "📝 Explanation\n"
            "Previously banned user ka ban remove kare.\n\n"
            "💡 Example\n"
            ".unban @username\n\n"
            "3. Command\n"
            ".mute @username [time(s/m/h/d)] [reason]\n\n"
            "📝 Explanation\n"
            "User ki messaging permission restrict kare.\n\n"
            "💡 Example\n"
            ".mute @username 1h Spamming\n\n"
            "4. Command\n"
            ".unmute @username\n\n"
            "📝 Explanation\n"
            "Muted user ki messaging permission restore kare.\n\n"
            "💡 Example\n"
            ".unmute @username\n\n"
            "5. Command\n"
            ".kick @username [reason]\n\n"
            "📝 Explanation\n"
            "User ko current group se remove kare.\n\n"
            "💡 Example\n"
            ".kick @username Disruptive behaviour\n\n"
            "6. Command\n"
            ".clear <count>\n\n"
            "📝 Explanation\n"
            "Specified number of messages delete kare.\n\n"
            "💡 Example\n"
            ".clear 10\n\n"
            "7. Command\n"
            ".rmall\n\n"
            "📝 Explanation\n"
            "Group members ko bulk remove kare.\n\n"
            "💡 Example\n"
            ".rmall\n\n"
            "8. Command\n"
            "/invall <group_link/@username>\n\n"
            "📝 Explanation\n"
            "Source group/channel ke members ko current chat mein add karne ka attempt kare.\n\n"
            "💡 Example\n"
            "/invall @PublicGroup\n\n"
            "9. Command\n"
            ".add @username1 [@username2 ...]\n\n"
            "📝 Explanation\n"
            "Ek ya multiple users ko current group mein add kare.\n\n"
            "💡 Example\n"
            ".add @User1 @User2\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "fun": (
        _btn_label("😂", "FUN"),
        (
            "😂 Fun & Visual Effects — Commands\\n\\n"
            "━━━━━━━━━━━━━━━━━━━━\\n\\n"
            "1. Command\\n"
            ".joke\\n\\n"
            "📝 Explanation\\n"
            "Pool se random joke display kare.\\n\\n"
            "💡 Example\\n"
            ".joke\\n\\n"
            "2. Command\\n"
            ".flip <text>\\n\\n"
            "📝 Explanation\\n"
            "Diye gaye text ko upside-down style mein convert kare.\\n\\n"
            "💡 Example\\n"
            ".flip Hello\\n\\n"
            "3. Command\\n"
            ".roll <number>\\n\\n"
            "📝 Explanation\\n"
            "Specified number ke according random roll generate kare.\\n\\n"
            "💡 Example\\n"
            ".roll 6\\n\\n"
            "4. Command\\n"
            ".rps <rock|paper|scissors>\\n\\n"
            "📝 Explanation\\n"
            "Rock, paper, scissors game play kare.\\n\\n"
            "💡 Example\\n"
            ".rps rock\\n\\n"
            "5. Command\\n"
            ".calc <expression>\\n\\n"
            "📝 Explanation\\n"
            "Mathematical expression calculate kare.\\n\\n"
            "💡 Example\\n"
            ".calc 2 + 3\\n\\n"
            "6. Command\\n"
            ".rocket  /  .launch\\n\\n"
            "📝 Explanation\\n"
            "Single message mein animated rocket launch effect dikhaye.\\n\\n"
            "💡 Example\\n"
            ".rocket\\n\\n"
            "7. Command\\n"
            ".scan  /  .hack\\n\\n"
            "📝 Explanation\\n"
            "Sirf demo-style cyber scan animation dikhaye; kisi system ko access nahi karta.\\n\\n"
            "💡 Example\\n"
            ".scan\\n\\n"
            "8. Command\\n"
            ".glitch [text]\\n\\n"
            "📝 Explanation\\n"
            "Text ko glitch-style characters mein badle.\\n\\n"
            "💡 Example\\n"
            ".glitch HELLO\\n\\n"
            "9. Command\\n"
            ".matrix\\n\\n"
            "📝 Explanation\\n"
            "Matrix-style animated number stream dikhaye.\\n\\n"
            "💡 Example\\n"
            ".matrix\\n\\n"
            "10. Command\\n"
            ".bomb\\n\\n"
            "📝 Explanation\\n"
            "Harmless cartoon countdown aur pop animation dikhaye.\\n\\n"
            "💡 Example\\n"
            ".bomb\\n\\n"
            "11. Command\\n"
            ".loading [text]\\n\\n"
            "📝 Explanation\\n"
            "Custom label ke saath animated loading progress dikhaye.\\n\\n"
            "💡 Example\\n"
            ".loading Please wait\\n\\n"
            "12. Command\\n"
            ".heart\\n\\n"
            "📝 Explanation\\n"
            "Single message mein animated heart pulse dikhaye.\\n\\n"
            "💡 Example\\n"
            ".heart\\n\\n"
            "13. Command\\n"
            ".love\\n\\n"
            "📝 Explanation\\n"
            "Animated love-themed text effect dikhaye.\\n\\n"
            "💡 Example\\n"
            ".love\\n\\n"
            "14. Command\\n"
            ".duck  /  .kitty  /  .cat  /  .catnap  /  .bunny\\n\\n"
            "📝 Explanation\\n"
            "Selected cute animal ka small text-art display kare.\\n\\n"
            "💡 Example\\n"
            ".kitty\\n\\n"
            "15. Command\\n"
            ".drama\\n"
            "Character 1: Hello\\n"
            "Character 2: Hi\\n\\n"
            "📝 Explanation\\n"
            "Di hui dialogue lines ko ek message mein sequence ke saath animate kare.\\n\\n"
            "💡 Example\\n"
            ".drama\\n"
            "Hero: We meet again.\\n"
            "Friend: Finally!\\n\\n"
            "16. Command\\n"
            ".pacman [text]\\n\\n"
            "📝 Explanation\\n"
            "Text ke saath Pac-Man style animated effect dikhaye.\\n\\n"
            "💡 Example\\n"
            ".pacman HELLO\\n\\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "customization": (
        _btn_label("✍️", "CUSTOMIZATION"),
        (
            "✍️ Customization — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".stylish <name>\n\n"
            "📝 Explanation\n"
            "Diye gaye text/name ke stylish variations generate kare.\n\n"
            "💡 Example\n"
            ".stylish Aditya\n\n"
            "2. Command\n"
            ".changeowner @username\n\n"
            "📝 Explanation\n"
            "Ping message mein display hone wala owner username change kare.\n\n"
            "💡 Example\n"
            ".changeowner @NewOwner\n\n"
            "3. Command\n"
            ".setemoji <emoji>\n\n"
            "📝 Explanation\n"
            "Ping message mein display hone wala custom emoji set kare.\n\n"
            "💡 Example\n"
            ".setemoji ⚡\n\n"
            "4. Command\n"
            ".setemoji off\n\n"
            "📝 Explanation\n"
            "Ping message se custom emoji remove kare.\n\n"
            "💡 Example\n"
            ".setemoji off\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "clone": (
        _btn_label("👤", "PROFILE CLONE"),
        (
            "👤 Profile Clone — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".clone [username]\n\n"
            "📝 Explanation\n"
            "Original profile ka backup save karke selected user's profile clone kare.\n\n"
            "💡 Example\n"
            ".clone @username\n\n"
            "2. Command\n"
            ".dclone\n\n"
            "📝 Explanation\n"
            "Saved backup se original profile restore kare.\n\n"
            "💡 Example\n"
            ".dclone\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "general": (
        _btn_label("ℹ️", "GENERAL"),
        (
            "ℹ️ General — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".ping\n\n"
            "📝 Explanation\n"
            "Userbot ka response time check kare.\n\n"
            "💡 Example\n"
            ".ping\n\n"
            "2. Command\n"
            ".uptime\n\n"
            "📝 Explanation\n"
            "Userbot ka running duration display kare.\n\n"
            "💡 Example\n"
            ".uptime\n\n"
            "3. Command\n"
            ".info [@username]\n\n"
            "📝 Explanation\n"
            "User ya chat ki information display kare.\n\n"
            "💡 Example\n"
            ".info @username\n\n"
            "4. Command\n"
            ".logout\n\n"
            "📝 Explanation\n"
            "Userbot session logout kare.\n\n"
            "💡 Example\n"
            ".logout\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "admin": (
        _btn_label("🔧", "ADMIN"),
        (
            "🔧 Admin — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".addsudo @username\n\n"
            "📝 Explanation\n"
            "Trusted user ko sudo access de.\n\n"
            "💡 Example\n"
            ".addsudo @username\n\n"
            "2. Command\n"
            ".rmsudo @username\n\n"
            "📝 Explanation\n"
            "User ka sudo access remove kare.\n\n"
            "💡 Example\n"
            ".rmsudo @username\n\n"
            "3. Command\n"
            ".activeusers\n\n"
            "📝 Explanation\n"
            "Active sessions ki list display kare.\n\n"
            "💡 Example\n"
            ".activeusers\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "sd": (
        _btn_label("💾", "SAVE DISAPPEARING"),
        (
            "💾 Save Disappearing — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".sd\n\n"
            "📝 Explanation\n"
            "Replied message/media ko Saved Messages mein save kare.\n\n"
            "💡 Example\n"
            ".sd  (message par reply karke)\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "broadcast": (
        _btn_label("📢", "BROADCAST"),
        (
            "📢 Broadcast — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".broadcast <message>\n\n"
            "📝 Explanation\n"
            "Groups/chats mein announcement bheje.\n\n"
            "💡 Example\n"
            ".broadcast Hello everyone!\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "antisafe": (
        _btn_label("🛡️", "ANTISAFE"),
        (
            "🛡️ AntiSafe — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".antisafe on\n\n"
            "📝 Explanation\n"
            "Unapproved incoming DMs ke liye AntiSafe enable kare.\n\n"
            "💡 Example\n"
            ".antisafe on\n\n"
            "2. Command\n"
            ".antisafe off\n\n"
            "📝 Explanation\n"
            "AntiSafe disable kare.\n\n"
            "💡 Example\n"
            ".antisafe off\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "approve": (
        _btn_label("✅", "APPROVE"),
        (
            "✅ Approve — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".approve\n\n"
            "📝 Explanation\n"
            "Current DM user ko AntiSafe se approve/exempt kare.\n\n"
            "💡 Example\n"
            ".approve  (DM mein)\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "craid": (
        _btn_label("⚡", "CRAID"),
        (
            "⚡ CRAID — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".craid <count>\n\n"
            "📝 Explanation\n"
            "Configured source channel ke messages se reply raid task start kare.\n\n"
            "💡 Example\n"
            ".craid 50  (target message par reply karke)\n\n"
            "2. Command\n"
            ".setraid <channel_link>\n\n"
            "📝 Explanation\n"
            "CRAID ke liye source channel set kare.\n\n"
            "💡 Example\n"
            ".setraid https://t.me/+abc123\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "autoreply": (
        _btn_label("🤖", "AUTOREPLY"),
        (
            "🤖 AutoReply — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".autoreply <message>\n\n"
            "📝 Explanation\n"
            "@mention hone par custom automatic reply enable kare.\n\n"
            "💡 Example\n"
            ".autoreply Abhi busy hoon, baad mein reply karunga.\n\n"
            "2. Command\n"
            ".dautoreply\n\n"
            "📝 Explanation\n"
            "Mention-based automatic reply disable kare.\n\n"
            "💡 Example\n"
            ".dautoreply\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "clearall": (
        _btn_label("☢️", "NUCLEAR CLEAR"),
        (
            "☢️ Nuclear Clear — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".clearall\n\n"
            "📝 Explanation\n"
            "History-clearing confirmation prompt start kare.\n\n"
            "💡 Example\n"
            ".clearall\n\n"
            "2. Command\n"
            ".clearall confirm\n\n"
            "📝 Explanation\n"
            "Pending history-clearing confirm kare.\n\n"
            "💡 Example\n"
            ".clearall confirm\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "zup": (
        _btn_label("🖤", "ZUP STATUS"),
        (
            "🖤 ZUP Status — Commands\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".zup\n\n"
            "📝 Explanation\n"
            "ZUP / automation status check kare.\n\n"
            "💡 Example\n"
            ".zup\n\n"
            "↩️ Categories par wapas jaane ke liye Back button dabayein."
        ),
    ),
    "targeting": (
        _btn_label("🎯", "TARGET & REACTION TOOLS"),
        (
            "🎯 TARGET & REACTION TOOLS\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "1. Command\n"
            ".t <user>\n\n"
            "Purpose: Add a user to the target list for the current group.\n"
            "Example: Reply to a message and send .t\n\n"
            "2. Command\n"
            ".r <user>\n\n"
            "Purpose: Remove a user from the current group's target list.\n"
            "Example: Reply to the user and send .r\n\n"
            "3. Command\n"
            ".targets\n\n"
            "Purpose: Show the users currently listed for this group.\n\n"
            "Use targeting and reaction features only for legitimate moderation or consent-based group workflows.\n"
            "━━━━━━━━━━━━━━━━━━━━"
        ),
    ),

    "system": (
        _btn_label("⚙️", "SYSTEM & ACCOUNT"),
        (
            "⚙️ SYSTEM & ACCOUNT\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            ".ping — Check response latency.\n"
            ".uptime — Show how long the userbot has been running.\n"
            ".info <username/ID> — Display available public profile information.\n"
            ".logout — Stop the active userbot session and remove its saved login.\n"
            ".activeusers — Show saved/active account sessions.\n"
            ".sd — Save the replied-to message or media to Saved Messages.\n\n"
            "SUDO ACCESS\n"
            ".addsudo <user> — Grant sudo command access.\n"
            ".rmsudo <user> — Revoke sudo command access.\n\n"
            "PROFILE CONTROL\n"
            ".dclone — Restore the previously saved profile backup.\n\n"
            "For task start/stop pairs, see their dedicated categories to avoid duplicate entries.\n\n"
            "Use account and access controls only on accounts you own or administer.\n"
            "━━━━━━━━━━━━━━━━━━━━"
        ),
    ),

}
