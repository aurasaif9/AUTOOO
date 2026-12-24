"""Plans, daily limits, payment (send money + TRX ID -> admin approval) and the admin panel."""
import html
import logging

from telegram.constants import ParseMode
from telegram.error import TelegramError

from . import store
from .config import settings
from .keyboards import (admin_gateways_keyboard, admin_keyboard, admin_plan_keyboard, admin_plans_keyboard,
                        cancel_keyboard, gateways_keyboard, order_keyboard, plans_keyboard, upgrade_keyboard)
from .signals import BRAND_FOOTER, card, note

log = logging.getLogger(__name__)
HTML = ParseMode.HTML
KIND_NAMES = {"live": "LIVE SESSION SIGNALS", "future": "FUTURE SIGNALS", "checks": "CHECKS"}
FIELD_NAMES = {"live": "LIVE SIGNALS / DAY", "future": "FUTURE SIGNALS / DAY", "checks": "CHECKS / DAY",
               "price": "PRICE ($)", "days": "DAYS", "name": "NAME"}
PLAN_ICONS = {"free": "🆓", "starter": "🥉", "plus": "🥈", "infinity": "👑"}


def lim(value) -> str:
    return "UNLIMITED" if value is None or value < 0 else str(value)


def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def plan_block(p: dict) -> list[str]:
    head = f"{PLAN_ICONS.get(p['key'], '💎')} {_esc(p['name'])}"
    if p["key"] != "free":
        head += f" — {p['price']:g}$ / {p['days']} DAYS"
    return [head,
            f"🚀 LIVE SESSION SIGNALS / DAY : {lim(p['live'])}",
            f"🔮 FUTURE SIGNALS / DAY : {lim(p['future'])}",
            f"🔍 CHECKS / DAY : {lim(p['checks'])}"]


def plans_text() -> str:
    return card("PREMIUM PLANS", *[plan_block(p) for p in store.list_plans()],
                ["🛒 TAP A BUY BUTTON, SEND THE MONEY, THEN SEND YOUR TRX ID",
                 "✅ YOUR PLAN STARTS WHEN THE ADMIN APPROVES THE ORDER",
                 f"🆘 SUPPORT : {_esc(settings.support)}"], left="💎", right="💎")


def my_plan_text(uid: int) -> str:
    plan, until = store.user_plan(uid)
    rows = []
    for kind, label in KIND_NAMES.items():
        left = store.remaining(uid, kind)
        rows.append(f"{label} LEFT TODAY : {lim(left)}" + ("" if left is None else f" / {lim(plan[kind])}"))
    head = [f"{PLAN_ICONS.get(plan['key'], '💎')} PLAN : {_esc(plan['name'])}",
            "⏳ VALID UNTIL : " + (until.strftime("%Y-%m-%d %H:%M") + " (UTC+6)" if until else "NO EXPIRY")]
    if store.is_admin(uid):
        head.append("🛠 ADMIN : UNLIMITED")
    if store.has_pending_order(uid):
        head.append("🧾 YOU HAVE AN ORDER WAITING FOR ADMIN APPROVAL")
    return card("MY PLAN", head, ["🚀 " + rows[0], "🔮 " + rows[1], "🔍 " + rows[2]], left="👤", right="👤")


def limit_text(uid: int, kind: str) -> str:
    plan, _ = store.user_plan(uid)
    return note(f"⛔ DAILY LIMIT REACHED : {KIND_NAMES[kind]}",
                f"📦 YOUR PLAN : {_esc(plan['name'])} ({lim(plan[kind])} / DAY)",
                "🔁 THE LIMIT RESETS AT 00:00 (UTC+6)",
                "💎 UPGRADE YOUR PLAN TO GET MORE")


async def send_limit(bot, chat_id, uid, kind):
    await bot.send_message(chat_id, limit_text(uid, kind), parse_mode=HTML, reply_markup=upgrade_keyboard())


def order_text(order: dict, heading: str = "NEW PLAN ORDER") -> str:
    plan = store.get_plan(order["plan"]) or {"name": order["plan"]}
    user = store.get_user(order["uid"])
    who = _esc(user.get("name") or "USER") + (f" (@{_esc(user['username'])})" if user.get("username") else "")
    return card(heading,
                [f"🧾 ORDER : #{order['id']}", f"👤 USER : {who}", f"🆔 USER ID : <code>{order['uid']}</code>"],
                [f"📦 PLAN : {_esc(plan['name'])}", f"💵 AMOUNT : {order['amount']:g}$",
                 f"💳 GATEWAY : {_esc(order['gateway'])} — <code>{_esc(order['number'])}</code>",
                 f"🔖 TRX ID : <code>{_esc(order['trx'])}</code>"], left="🧾", right="🧾")


def admin_text() -> str:
    paid = len(store.list_users(100000, paid_only=True))
    return card("ADMIN PANEL", [f"👥 TOTAL USERS : {store.user_count()}", f"💎 PAID USERS : {paid}",
                                f"🧾 PENDING ORDERS : {len(store.pending_orders(1000))}",
                                f"💳 PAYMENT GATEWAYS : {len(store.list_gateways())}"], left="🛠", right="🛠")


def gateways_text() -> str:
    gws = store.list_gateways()
    blocks = [[f"💳 {_esc(g['name'])} : <code>{_esc(g['number'])}</code>"] + ([f"ℹ️ {_esc(g['info'])}"] if g["info"] else [])
              for g in gws] or ["❌ NO PAYMENT GATEWAY ADDED YET"]
    return card("PAYMENT GATEWAYS", *blocks, left="💳", right="💳")


def users_text() -> str:
    lines = []
    for u in store.list_users(30):
        tag = f"@{_esc(u['username'])}" if u.get("username") else _esc(u.get("name") or "USER")
        lines.append(f"<code>{u['uid']}</code> {tag} — {_esc(u['plan']).upper()}")
    return card("USERS", [f"👥 TOTAL : {store.user_count()}", "🕒 NEWEST 30 USERS 👇"], lines or ["—"], left="👥", right="👥")


def admin_plan_text(key: str) -> str:
    return card("EDIT PLAN", plan_block(store.get_plan(key)),
                ["✏️ TAP WHAT YOU WANT TO CHANGE 👇"], left="✏️", right="✏️")


async def _edit(q, text, markup=None):
    try:
        await q.edit_message_text(text, parse_mode=HTML, reply_markup=markup)
    except TelegramError:
        await q.get_bot().send_message(q.message.chat.id, text, parse_mode=HTML, reply_markup=markup)


async def show(kind: str, context, uid: int, chat_id: int):
    """/plans, /myplan, /admin and the matching menu buttons."""
    bot = context.bot
    if kind == "plans":
        return await bot.send_message(chat_id, plans_text(), parse_mode=HTML, reply_markup=plans_keyboard(store.list_plans()))
    if kind == "me":
        return await bot.send_message(chat_id, my_plan_text(uid), parse_mode=HTML, reply_markup=upgrade_keyboard())
    if kind == "admin":
        if not store.is_admin(uid):
            return await bot.send_message(chat_id, note("⛔ ADMIN ONLY"), parse_mode=HTML)
        return await bot.send_message(chat_id, admin_text(), parse_mode=HTML,
                                      reply_markup=admin_keyboard(len(store.pending_orders(1000))))


# ------------------------------------------------------------------ buttons
async def handle_callback(q, context, state: dict, data: str, uid: int) -> bool:
    """True when the button belonged to plans / orders / admin."""
    bot = context.bot
    if data.startswith("pl:buy:"):
        plan = store.get_plan(data[7:])
        if not plan or plan["key"] == "free":
            return True
        if store.has_pending_order(uid):
            await _edit(q, note("🧾 YOU ALREADY HAVE AN ORDER WAITING FOR ADMIN APPROVAL", f"🆘 SUPPORT : {_esc(settings.support)}"))
            return True
        gws = store.list_gateways()
        if not gws:
            await _edit(q, note("❌ NO PAYMENT METHOD IS ADDED YET", f"🆘 CONTACT SUPPORT : {_esc(settings.support)}"))
            return True
        await _edit(q, card("BUY PLAN", plan_block(plan), ["💳 SELECT A PAYMENT METHOD 👇"], left="🛒", right="🛒"),
                    gateways_keyboard(plan["key"], gws))
        return True

    if data.startswith("pl:gw:"):
        key, _, gid = data[6:].partition(":")
        plan, gw = store.get_plan(key), store.get_gateway(int(gid)) if gid.isdigit() else None
        if not plan or not gw:
            await _edit(q, note("⌛ THIS STEP EXPIRED", "👉 SEND /plans TO START AGAIN"))
            return True
        state.clear()
        state.update(flow="pay_trx", plan=key, gateway=gw["id"])
        await _edit(q, card("PAYMENT",
                            [f"📦 PLAN : {_esc(plan['name'])}", f"💵 AMOUNT : {plan['price']:g}$"],
                            [f"💳 {_esc(gw['name'])} NUMBER : <code>{_esc(gw['number'])}</code>"]
                            + ([f"ℹ️ {_esc(gw['info'])}"] if gw["info"] else []),
                            ["1️⃣ SEND THE MONEY TO THE NUMBER ABOVE", "2️⃣ THEN SEND YOUR TRX ID HERE 👇"],
                            left="💳", right="💳"), cancel_keyboard())
        return True

    if data.startswith("od:"):
        if not store.is_admin(uid):
            return True
        approve, oid = data[3:5] == "ok", data[6:]
        order = store.decide_order(int(oid), approve) if oid.isdigit() else None
        if order is None:
            await _edit(q, note("ℹ️ THIS ORDER WAS ALREADY HANDLED"))
            return True
        await _edit(q, order_text(order, "ORDER APPROVED ✅" if approve else "ORDER REJECTED ❌"))
        plan = store.get_plan(order["plan"]) or {"name": order["plan"]}
        try:
            if approve:
                until = order.get("expires")
                await bot.send_message(order["uid"], card(
                    "PLAN ACTIVATED",
                    [f"✅ YOUR ORDER #{order['id']} IS APPROVED", f"📦 PLAN : {_esc(plan['name'])}",
                     "⏳ VALID UNTIL : " + (until.strftime("%Y-%m-%d %H:%M") + " (UTC+6)" if until else "NO EXPIRY")],
                    footer=BRAND_FOOTER, left="🎉", right="🎉"), parse_mode=HTML)
            else:
                await bot.send_message(order["uid"], note(
                    f"❌ YOUR ORDER #{order['id']} WAS REJECTED", "🔖 THE TRX ID COULD NOT BE CONFIRMED",
                    f"🆘 SUPPORT : {_esc(settings.support)}"), parse_mode=HTML)
        except TelegramError as exc:
            log.warning("Could not notify user %s about order %s: %s", order["uid"], order["id"], exc)
        return True

    if not data.startswith("ad:"):
        return False
    if not store.is_admin(uid):
        return True
    arg = data[3:]
    if arg == "plans":
        await _edit(q, card("PLANS & LIMITS", *[plan_block(p) for p in store.list_plans()], left="💎", right="💎"),
                    admin_plans_keyboard(store.list_plans()))
    elif arg.startswith("plan:") and store.get_plan(arg[5:]):
        await _edit(q, admin_plan_text(arg[5:]), admin_plan_keyboard(arg[5:]))
    elif arg.startswith("set:"):
        key, _, field = arg[4:].partition(":")
        if store.get_plan(key) and field in FIELD_NAMES:
            state.clear()
            state.update(flow="ad_set", plan=key, field=field)
            hint = {"name": "✍️ SEND THE NEW NAME", "price": "✍️ SEND THE PRICE IN $ — EXAMPLE : <code>15</code>",
                    "days": "✍️ SEND HOW MANY DAYS THE PLAN LASTS — EXAMPLE : <code>30</code>"}.get(
                field, "✍️ SEND A NUMBER — EXAMPLE : <code>10</code>\n♾ SEND <code>U</code> FOR UNLIMITED")
            await _edit(q, note(f"✏️ {_esc(store.get_plan(key)['name'])} → {FIELD_NAMES[field]}", hint), cancel_keyboard())
    elif arg == "gws":
        await _edit(q, gateways_text(), admin_gateways_keyboard(store.list_gateways()))
    elif arg == "gwadd":
        state.clear()
        state["flow"] = "ad_gw"
        await _edit(q, note("➕ SEND THE GATEWAY LIKE THIS 👇", "<code>NAME | NUMBER | NOTE</code>",
                            "✍️ EXAMPLE : <code>bKash | 01700000000 | Send Money, 1$ = 125 TK</code>",
                            "ℹ️ THE NOTE IS OPTIONAL"), cancel_keyboard())
    elif arg.startswith("gwdel:") and arg[6:].isdigit():
        store.delete_gateway(int(arg[6:]))
        await _edit(q, gateways_text(), admin_gateways_keyboard(store.list_gateways()))
    elif arg == "orders":
        orders = store.pending_orders()
        if not orders:
            await _edit(q, note("✅ NO PENDING ORDERS"), admin_keyboard(0))
        for order in orders:
            await bot.send_message(q.message.chat.id, order_text(order, "PENDING ORDER"), parse_mode=HTML,
                                   reply_markup=order_keyboard(order["id"]))
    elif arg == "users":
        await _edit(q, users_text(), admin_keyboard(len(store.pending_orders(1000))))
    elif arg == "give":
        state.clear()
        state["flow"] = "ad_give"
        keys = " / ".join(p["key"] for p in store.list_plans())
        await _edit(q, note("🎁 SEND : <code>USER_ID PLAN DAYS</code>", f"📦 PLANS : {keys}",
                            "✍️ EXAMPLE : <code>123456789 plus 30</code>"), cancel_keyboard())
    return True


# ------------------------------------------------------------------ typed steps
async def handle_text(msg, context, state: dict, text: str, uid: int) -> bool:
    """True when the message was a step of the payment / admin flows."""
    flow = state.get("flow")
    if flow == "pay_trx":
        trx = text.strip()
        if not (4 <= len(trx) <= 64) or "\n" in trx:
            await msg.reply_text(note("❌ INVALID TRX ID", "✍️ SEND ONLY THE TRX ID"), parse_mode=HTML)
            return True
        gw = store.get_gateway(state.get("gateway", 0))
        if gw is None:
            state.clear()
            await msg.reply_text(note("⌛ THIS STEP EXPIRED", "👉 SEND /plans TO START AGAIN"), parse_mode=HTML)
            return True
        oid = store.create_order(uid, state["plan"], gw, trx)
        if oid is None:
            await msg.reply_text(note("❌ THIS TRX ID WAS ALREADY USED", "✍️ SEND THE CORRECT TRX ID"), parse_mode=HTML)
            return True
        state.clear()
        order = store.get_order(oid)
        await msg.reply_text(note(f"✅ ORDER #{oid} RECEIVED", f"🔖 TRX ID : <code>{_esc(trx)}</code>",
                                  "⏳ YOUR PLAN WILL BE ACTIVE WHEN THE ADMIN APPROVES IT"), parse_mode=HTML)
        for admin in settings.admin_ids:
            try:
                await context.bot.send_message(admin, order_text(order), parse_mode=HTML, reply_markup=order_keyboard(oid))
            except TelegramError as exc:
                log.warning("Could not send order %s to admin %s: %s", oid, admin, exc)
        return True

    if flow not in ("ad_set", "ad_gw", "ad_give"):
        return False
    if not store.is_admin(uid):
        state.clear()
        return True

    if flow == "ad_set":
        key, field = state["plan"], state["field"]
        raw = text.strip()
        if field == "name":
            value = raw[:40].upper()
        elif field == "price":
            try:
                value = float(raw.replace("$", ""))
            except ValueError:
                value = None
        elif field in store.KINDS and raw.upper() in ("U", "UNLIMITED", "-1"):
            value = store.UNLIMITED
        else:
            value = int(raw) if raw.isdigit() else None
        if value is None or value == "" or (field == "price" and value < 0):
            await msg.reply_text(note("❌ INVALID VALUE — SEND IT AGAIN"), parse_mode=HTML)
            return True
        store.update_plan(key, field, value)
        state.clear()
        await msg.reply_text(note("✅ SAVED") + "\n" + admin_plan_text(key), parse_mode=HTML,
                             reply_markup=admin_plan_keyboard(key))
        return True

    if flow == "ad_gw":
        parts = [p.strip() for p in text.split("|")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            await msg.reply_text(note("❌ USE : <code>NAME | NUMBER | NOTE</code>"), parse_mode=HTML)
            return True
        store.add_gateway(parts[0][:30], parts[1][:60], " | ".join(parts[2:])[:200])
        state.clear()
        await msg.reply_text(note("✅ GATEWAY ADDED") + "\n" + gateways_text(), parse_mode=HTML,
                             reply_markup=admin_gateways_keyboard(store.list_gateways()))
        return True

    parts = text.split()  # ad_give
    plan = store.get_plan(parts[1].lower()) if len(parts) >= 2 else None
    if not plan or not parts[0].isdigit() or (len(parts) >= 3 and not parts[2].isdigit()):
        await msg.reply_text(note("❌ USE : <code>USER_ID PLAN DAYS</code>"), parse_mode=HTML)
        return True
    target = int(parts[0])
    until = store.activate_plan(target, plan["key"], int(parts[2]) if len(parts) >= 3 else None)
    state.clear()
    valid = until.strftime("%Y-%m-%d %H:%M") if until else "NO EXPIRY"
    await msg.reply_text(note(f"✅ <code>{target}</code> → {_esc(plan['name'])}", f"⏳ VALID UNTIL : {valid}"), parse_mode=HTML)
    try:
        await context.bot.send_message(target, note(f"🎁 YOUR PLAN IS NOW : {_esc(plan['name'])}", f"⏳ VALID UNTIL : {valid}"),
                                       parse_mode=HTML)
    except TelegramError:
        pass
    return True
