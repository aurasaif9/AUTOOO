"""Inline keyboards with Telegram's coloured button styles (Bot API 9.4+).

Styles: "success" = green, "primary" = blue, "danger" = red.
"""
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .config import settings

GREEN, BLUE, RED = "success", "primary", "danger"


def _btn(text: str, data: str | None = None, style: str | None = None, url: str | None = None):
    kwargs = {"url": url} if url else {"callback_data": data}
    if not style:
        return InlineKeyboardButton(text, **kwargs)
    try:
        return InlineKeyboardButton(text, style=style, **kwargs)
    except TypeError:  # older python-telegram-bot: pass the field straight to the Bot API
        return InlineKeyboardButton(text, api_kwargs={"style": style}, **kwargs)


def _kb(rows):
    return InlineKeyboardMarkup([[_btn(*cell) for cell in row] for row in rows])


def start_keyboard():
    rows = [
        [("🚀 𝗦𝗧𝗔𝗥𝗧 𝗟𝗜𝗩𝗘 𝗦𝗘𝗦𝗦𝗜𝗢𝗡", "go:live", GREEN)],
        [("🔮 𝗙𝗨𝗧𝗨𝗥𝗘 𝗦𝗜𝗚𝗡𝗔𝗟", "go:future", BLUE), ("🔍 𝗖𝗛𝗘𝗖𝗞𝗘𝗥", "go:checker", BLUE)],
    ]
    if settings.signal_channel_url:
        rows.append([("📢 𝗝𝗢𝗜𝗡 𝗦𝗜𝗚𝗡𝗔𝗟 𝗖𝗛𝗔𝗡𝗡𝗘𝗟", None, GREEN, settings.signal_channel_url)])
    return _kb(rows)


def join_keyboard():
    """JOIN CHANNEL 1 / JOIN CHANNEL 2 ... + VERIFY."""
    rows = [[(f"📢 𝗝𝗢𝗜𝗡 𝗖𝗛𝗔𝗡𝗡𝗘𝗟 {bold_digit(i)}", None, BLUE, "https://t.me/" + name[1:])]
            for i, name in enumerate(settings.required_channels, 1)]
    rows.append([("✅ 𝗩𝗘𝗥𝗜𝗙𝗬", "join:verify", GREEN)])
    return _kb(rows)


def bold_digit(n: int) -> str:
    return "".join(chr(0x1D7EC + int(d)) for d in str(n))


def market_mode_keyboard(prefix: str):
    return _kb([
        [("📊 𝗢𝗧𝗖 𝗢𝗡𝗟𝗬", f"{prefix}:otc", BLUE)],
        [("📈 𝗥𝗘𝗔𝗟 𝗠𝗔𝗥𝗞𝗘𝗧", f"{prefix}:real", GREEN)],
        [("🌐 𝗠𝗜𝗫𝗘𝗗 𝗠𝗔𝗥𝗞𝗘𝗧", f"{prefix}:mixed", BLUE)],
        [("❌ 𝗖𝗔𝗡𝗖𝗘𝗟", "flow:cancel", RED)],
    ])


def mtg_keyboard(prefix: str):
    return _kb([
        [("🛡️ 𝗡𝗢𝗡 𝗠𝗧𝗚", f"{prefix}:0", GREEN)],
        [("⚡ 𝗠𝗧𝗚 𝟭", f"{prefix}:1", BLUE)],
        [("🔥 𝗠𝗧𝗚 𝟮", f"{prefix}:2", BLUE)],
        [("❌ 𝗖𝗔𝗡𝗖𝗘𝗟", "flow:cancel", RED)],
    ])


def partial_keyboard(prefix: str):
    """How often the combined result summary (partial) is posted during a live session."""
    return _kb([
        [("⏱ 𝗘𝗩𝗘𝗥𝗬 𝟭𝟬 𝗠𝗜𝗡", f"{prefix}:10", BLUE), ("⏱ 𝗘𝗩𝗘𝗥𝗬 𝟮𝟬 𝗠𝗜𝗡", f"{prefix}:20", BLUE)],
        [("⏱ 𝗘𝗩𝗘𝗥𝗬 𝟯𝟬 𝗠𝗜𝗡", f"{prefix}:30", BLUE), ("⏰ 𝗘𝗩𝗘𝗥𝗬 𝟭 𝗛𝗢𝗨𝗥", f"{prefix}:60", GREEN)],
        [("🚫 𝗡𝗢 𝗣𝗔𝗥𝗧𝗜𝗔𝗟", f"{prefix}:0", RED)],
        [("❌ 𝗖𝗔𝗡𝗖𝗘𝗟", "flow:cancel", RED)],
    ])


def stop_keyboard():
    return _kb([[("🛑 𝗦𝗧𝗢𝗣 𝗦𝗘𝗦𝗦𝗜𝗢𝗡", "session:stop", RED)]])
