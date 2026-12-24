"""Inline keyboards with Telegram's coloured button styles (Bot API 9.4+).

Styles: "success" = green, "primary" = blue, "danger" = red.
"""
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .config import settings
from .markets import PAIRS, display_pair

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


def bs(text: str) -> str:
    """ASCII letters / digits -> bold sans (the button font)."""
    out = []
    for ch in str(text):
        if "A" <= ch <= "Z":
            out.append(chr(0x1D5D4 + ord(ch) - 65))
        elif "a" <= ch <= "z":
            out.append(chr(0x1D5EE + ord(ch) - 97))
        elif "0" <= ch <= "9":
            out.append(chr(0x1D7EC + ord(ch) - 48))
        else:
            out.append(ch)
    return "".join(out)


def start_keyboard(admin: bool = False):
    rows = [
        [("🚀 𝗦𝗧𝗔𝗥𝗧 𝗟𝗜𝗩𝗘 𝗦𝗘𝗦𝗦𝗜𝗢𝗡", "go:live", GREEN)],
        [("🔮 𝗙𝗨𝗧𝗨𝗥𝗘 𝗦𝗜𝗚𝗡𝗔𝗟", "go:future", BLUE), ("🔍 𝗖𝗛𝗘𝗖𝗞𝗘𝗥", "go:checker", BLUE)],
        [("💎 " + bs("PLANS"), "go:plans", GREEN), ("👤 " + bs("MY PLAN"), "go:me", BLUE)],
    ]
    if settings.support_url:
        rows.append([("🆘 " + bs("SUPPORT"), None, GREEN, settings.support_url)])
    if admin:
        rows.append([("🛠 " + bs("ADMIN PANEL"), "go:admin", RED)])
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
        [("🎯 " + bs("SELECT PAIRS"), f"{prefix}:custom", GREEN)],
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


def pairs_keyboard(prefix: str, selected=()):
    """Manual pair selection: tap to tick / untick, then DONE."""
    chosen = set(selected)
    cells = [(("✅ " if p in chosen else "") + display_pair(p), f"{prefix}:{i}", GREEN if p in chosen else None)
             for i, p in enumerate(PAIRS)]
    rows = [cells[i:i + 3] for i in range(0, len(cells), 3)]
    rows.append([(f"✅ {bs('DONE')} ({len(chosen)})", f"{prefix}:done", GREEN)])
    rows.append([("❌ 𝗖𝗔𝗡𝗖𝗘𝗟", "flow:cancel", RED)])
    return _kb(rows)


def day_keyboard(prefix: str):
    """Checker: which date the pasted list belongs to."""
    return _kb([
        [("📅 " + bs("TODAY"), f"{prefix}:0", GREEN), ("🗓 " + bs("YESTERDAY"), f"{prefix}:1", BLUE)],
        [("❌ 𝗖𝗔𝗡𝗖𝗘𝗟", "flow:cancel", RED)],
    ])


# ------------------------------------------------------------------ plans / payment / admin
BACK = ("⬅️ " + bs("MENU"), "go:menu", BLUE)


def plans_keyboard(plans):
    rows = [[(f"🛒 {bs('BUY ' + p['name'])} — {p['price']:g}$", f"pl:buy:{p['key']}", GREEN)]
            for p in plans if p["key"] != "free"]
    return _kb(rows + [[BACK]])


def upgrade_keyboard():
    return _kb([[("💎 " + bs("SEE PLANS"), "go:plans", GREEN)]])


def gateways_keyboard(plan_key: str, gateways):
    rows = [[(f"💳 {gw['name']}", f"pl:gw:{plan_key}:{gw['id']}", BLUE)] for gw in gateways]
    return _kb(rows + [[("❌ 𝗖𝗔𝗡𝗖𝗘𝗟", "flow:cancel", RED)]])


def cancel_keyboard():
    return _kb([[("❌ 𝗖𝗔𝗡𝗖𝗘𝗟", "flow:cancel", RED)]])


def order_keyboard(oid: int):
    return _kb([[("✅ " + bs("APPROVE"), f"od:ok:{oid}", GREEN), ("❌ " + bs("REJECT"), f"od:no:{oid}", RED)]])


def admin_keyboard(pending: int = 0):
    return _kb([
        [("💎 " + bs("PLANS & LIMITS"), "ad:plans", GREEN)],
        [("💳 " + bs("PAYMENT GATEWAYS"), "ad:gws", BLUE)],
        [(f"🧾 {bs('PENDING ORDERS')} ({pending})", "ad:orders", BLUE)],
        [("👥 " + bs("USERS"), "ad:users", BLUE), ("🎁 " + bs("GIVE PLAN"), "ad:give", GREEN)],
        [BACK],
    ])


def admin_plans_keyboard(plans):
    return _kb([[(f"✏️ {p['name']}", f"ad:plan:{p['key']}", BLUE)] for p in plans]
               + [[("⬅️ " + bs("ADMIN PANEL"), "go:admin", BLUE)]])


def admin_plan_keyboard(key: str):
    rows = [
        [("🚀 " + bs("LIVE / DAY"), f"ad:set:{key}:live", BLUE), ("🔮 " + bs("FUTURE / DAY"), f"ad:set:{key}:future", BLUE)],
        [("🔍 " + bs("CHECKS / DAY"), f"ad:set:{key}:checks", BLUE)],
    ]
    if key != "free":
        rows.append([("💵 " + bs("PRICE"), f"ad:set:{key}:price", GREEN), ("📆 " + bs("DAYS"), f"ad:set:{key}:days", GREEN)])
    rows.append([("🏷 " + bs("NAME"), f"ad:set:{key}:name", BLUE)])
    rows.append([("⬅️ " + bs("ALL PLANS"), "ad:plans", BLUE)])
    return _kb(rows)


def admin_gateways_keyboard(gateways):
    rows = [[(f"🗑 {bs('DELETE')} {gw['name']}", f"ad:gwdel:{gw['id']}", RED)] for gw in gateways]
    rows.append([("➕ " + bs("ADD GATEWAY"), "ad:gwadd", GREEN)])
    rows.append([("⬅️ " + bs("ADMIN PANEL"), "go:admin", BLUE)])
    return _kb(rows)
