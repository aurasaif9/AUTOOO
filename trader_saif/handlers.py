"""Telegram handlers: Live Session wizard + loop, Future Signal Generator, Checker."""
import asyncio
import html
import logging
import os
from datetime import datetime, timedelta

from telegram import Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import ContextTypes

from . import account, store, strategy
from .chart import make_prediction_chart, make_result_chart
from .checker import evaluate_checker_signal, parse_signals
from .config import settings
from .future import pick_future_signals, required_rate
from .history import claim_event
from .keyboards import (day_keyboard, join_keyboard, market_mode_keyboard, mtg_keyboard, pairs_keyboard, partial_keyboard,
                        start_keyboard, stop_keyboard)
from .market_data import MarketDataError, find_candle, has_later_candle, merge_candles, minute_floor, now_local
from .markets import PAIRS, display_pair, pairs_for_mode
from .signals import (BRAND_FOOTER, MODE_LABELS, MTG_LABELS, PARTIAL_LABELS, bold_serif, candle_outcome, card, chance_rate,
                      format_future_signals, format_partial, format_prediction, format_result, next_signal_times, normalize_channel, note,
                      result_icon, settle)

log = logging.getLogger(__name__)
HTML = ParseMode.HTML



def welcome_text(first_name: str = "") -> str:
    name = html.escape(bold_serif((first_name or "TRADER").upper()))
    return "\n".join([
        f"👑 <b>{bold_serif('TRADER SAIF PREMIUM')}</b> 👑",
        f"💎 <b>{bold_serif('FUTURE SIGNAL BOT')}</b> 💎",
        note(f"👋 WELCOME, {name} !", "✨ YOUR PREMIUM M1 SIGNAL ASSISTANT IS READY"),
        note(
            "🚀 LIVE SESSION — AUTO SIGNAL + RESULT IN YOUR CHANNEL",
            "🔮 FUTURE SIGNAL — BACK-TESTED LIST FOR NON MTG / MTG 1 / MTG 2",
            "🔍 CHECKER — NON MTG / MTG 1 / MTG 2 CHECK OF ANY SIGNAL LIST",
            "💎 PLANS — /plans   •   👤 MY PLAN — /myplan",
            "🛑 STOP SESSION — /stop",
        ),
        note(
            f"🆘 SUPPORT : {html.escape(settings.support)}",
            "⌛️ TIMEFRAME : M1   •   🕒 TIME : UTC+6",
        ),
        f"👇 <b>{bold_serif('CHOOSE AN OPTION BELOW')}</b> 👇",
        f"⚡️ <b>{bold_serif(BRAND_FOOTER)}</b> ⚡️",
    ])


CHANNEL_PROMPT = card(
    "SEND YOUR CHANNEL USERNAME",
    [
        "✍️ EXAMPLE : <code>@TRADER_SAIF</code>  /  <code>t.me/channel</code>",
        "🤖 THE BOT MUST BE AN ADMIN OF THAT CHANNEL",
    ],
    left="📡", right="📡",
)
FUTURE_START_PROMPT = card(
    "FUTURE SIGNAL",
    ["⏰ SEND START TIME", "🕒 FORMAT : HH:MM (24H, UTC+6)", "✍️ EXAMPLE : <code>13:55</code>"],
    left="🔮", right="🔮",
)
FUTURE_END_PROMPT = card(
    "FUTURE SIGNAL",
    ["⏰ SEND END TIME", "🕒 FORMAT : HH:MM (24H, UTC+6)", "✍️ EXAMPLE : <code>14:30</code>"],
    left="🔮", right="🔮",
)
CHECKER_PROMPT = card(
    "SIGNAL CHECKER",
    ["📋 PASTE YOUR SIGNAL LIST", "✍️ EXAMPLE : <code>M1 EURUSD  23:50 BUY</code>"],
    left="🔍", right="🔍",
)
CHECKER_MTG_PROMPT = card(
    "SIGNAL CHECKER",
    ["🫯 SELECT HOW THE LIST MUST BE CHECKED 👇", "🛡️ NON MTG  •  ⚡ MTG 1  •  🔥 MTG 2"],
    left="🔍", right="🔍",
)


def join_text(missing: list[int] | None = None, problem: bool = False) -> str:
    """Join gate. `missing`: 1-based numbers of the channels that are not joined yet."""
    lines = [f"📢 JOIN CHANNEL {i} : {html.escape(name)}" for i, name in enumerate(settings.required_channels, 1)]
    blocks = [["🔒 JOIN OUR CHANNELS TO USE THE BOT"] + lines,
              ["1️⃣ TAP EVERY JOIN BUTTON AND JOIN", "2️⃣ THEN TAP ✅ VERIFY"]]
    if problem:
        blocks.append(["⚠️ JOIN CHECK IS NOT WORKING RIGHT NOW", "🤖 THE BOT MUST BE AN ADMIN OF EVERY CHANNEL"])
    elif missing:
        blocks.append([f"❌ NOT JOINED YET : CHANNEL {i}" for i in missing])
    return card("JOIN REQUIRED", *blocks, left="🔐", right="🔐")


CHECKER_DAY_PROMPT = card(
    "SIGNAL CHECKER",
    ["🗓 WHICH DAY IS THE LIST FROM ? 👇", "📅 TODAY  •  🗓 YESTERDAY"],
    left="🔍", right="🔍",
)
PAIRS_PROMPT = note("🎯 TAP THE PAIRS YOU WANT (ONE OR MORE)", "✅ THEN TAP DONE 👇")
MARKET_PROMPT = note("🌐 SELECT MARKET MODE 👇")
MTG_PROMPT = note("🫯 SELECT MTG MODE 👇")
PARTIAL_PROMPT = note("📋 SEND PARTIAL (ALL RESULTS IN ONE MESSAGE) 👇")
NO_SESSION = note("ℹ️ NO ACTIVE SESSION FOUND")


def session_started_text(channel, mode, mtg, partial=0) -> str:
    return card(
        "LIVE SESSION STARTED",
        [
            f"📢 CHANNEL : {html.escape(channel)}",
            f"🌐 MARKET : {MODE_LABELS[mode]}",
            "⌛️ TIMEFRAME : M1",
            f"🫯 MODE : {MTG_LABELS[mtg]}",
            f"📋 PARTIAL : {PARTIAL_LABELS.get(partial, f'EVERY {partial} MIN')}",
        ],
        footer=BRAND_FOOTER, left="🚀", right="🚀",
    )


class Progress:
    """Animated block-bar message: it is edited while the markets are downloaded and analysed."""
    WIDTH, FRAMES = 12, "◐◓◑◒"

    def __init__(self, bot, chat_id, title: str, interval: float = 1.2):
        self.bot, self.chat_id, self.title, self.interval = bot, chat_id, title, interval
        self.done, self.total, self.label = 0, 1, "STARTING..."
        self._msg = self._task = None
        self._tick = 0

    def set(self, done=None, total=None, label=None):
        """Safe to call from a worker thread: it only stores numbers, the ticker draws them."""
        if total is not None:
            self.total = max(1, total)
        if done is not None:
            self.done = min(done, self.total)
        if label is not None:
            self.label = label

    def step(self, label=None):
        self.set(self.done + 1, label=label)

    def text(self) -> str:
        share = self.done / self.total
        filled = int(round(share * self.WIDTH))
        bar = "█" * filled + "▒" * (self.WIDTH - filled)
        return note(f"{self.FRAMES[self._tick % len(self.FRAMES)]} {self.title}",
                    f"<code>{bar}</code> {share * 100:.0f}%",
                    f"🔎 {html.escape(self.label)}")

    async def start(self):
        try:
            self._msg = await self.bot.send_message(self.chat_id, self.text(), parse_mode=HTML)
        except Exception:  # a progress bar must never break the real work
            self._msg = None
        if getattr(self._msg, "message_id", None):
            self._task = asyncio.create_task(self._run())
        return self

    async def _run(self):
        last = None
        while True:
            await asyncio.sleep(self.interval)
            self._tick += 1
            text = self.text()
            if text == last:
                continue
            last = text
            try:
                await self.bot.edit_message_text(text, chat_id=self.chat_id, message_id=self._msg.message_id,
                                                 parse_mode=HTML)
            except Exception:
                pass

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except BaseException:
                pass
            try:
                await self.bot.delete_message(self.chat_id, self._msg.message_id)
            except Exception:
                pass
        self._task = None


def _state(context, uid) -> dict:
    return context.application.bot_data.setdefault("user_states", {}).setdefault(uid, {})


def _sessions(app) -> dict:
    return app.bot_data.setdefault("sessions", {})


def _allowed(uid) -> bool:
    """Everyone may use the bot; ADMIN_IDS only decides who sees the admin panel."""
    return True


def _pairs_line(pairs) -> str:
    return "🎯 PAIRS : " + ", ".join(display_pair(p) for p in pairs)


def _touch(user):
    store.touch_user(user.id, getattr(user, "first_name", "") or "", getattr(user, "username", "") or "")


async def _sleep_until(dt: datetime):
    delay = (dt - now_local()).total_seconds()
    if delay > 0:
        await asyncio.sleep(delay)


# ------------------------------------------------------------------ join gate
JOINED = ("member", "administrator", "creator")


async def check_membership(bot, uid: int):
    """Ask Telegram whether `uid` is in every required channel.

    Returns (missing, problem): missing = 1-based channel numbers the user has not joined,
    problem = True when Telegram refused the check (the bot is not an admin of that channel).
    A channel that cannot be checked counts as NOT joined - nobody is let in on a guess.
    """
    missing, problem = [], False
    for i, name in enumerate(settings.required_channels, 1):
        try:
            member = await bot.get_chat_member(name, uid)
        except TelegramError as exc:
            log.warning("Join check failed for %s: %s (is the bot an admin there?)", name, exc)
            missing.append(i)
            problem = True
            continue
        joined = member.status in JOINED or (member.status == "restricted" and getattr(member, "is_member", False))
        if not joined:
            missing.append(i)
    return missing, problem


async def is_verified(context, uid: int, force: bool = False):
    """(ok, missing, problem). A successful check is remembered for VERIFY_TTL_SECONDS."""
    if not settings.required_channels:
        return True, [], False
    cache = context.application.bot_data.setdefault("verified", {})
    now = asyncio.get_running_loop().time()
    if not force and uid in cache and now - cache[uid] < settings.verify_ttl:
        return True, [], False
    missing, problem = await check_membership(context.bot, uid)
    if missing:
        cache.pop(uid, None)
        return False, missing, problem
    cache[uid] = now
    return True, [], False


async def _gate(context, uid: int, chat_id: int) -> bool:
    """True when the user may use the bot; otherwise the join message is sent."""
    ok, _, problem = await is_verified(context, uid)
    if not ok:
        _state(context, uid).clear()
        await context.bot.send_message(chat_id, join_text(problem=problem), parse_mode=HTML,
                                       reply_markup=join_keyboard())
    return ok


# ------------------------------------------------------------------ entry points
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not _allowed(update.effective_user.id):
        return
    _state(context, update.effective_user.id).clear()
    _touch(update.effective_user)
    if not await _gate(context, update.effective_user.id, update.effective_chat.id):
        return
    await update.message.reply_text(welcome_text(update.effective_user.first_name), parse_mode=HTML,
                                    reply_markup=start_keyboard(store.is_admin(update.effective_user.id)))


async def _begin(kind: str, context, uid: int, chat_id: int):
    if not await _gate(context, uid, chat_id):
        return
    state = _state(context, uid)
    state.clear()
    if kind in ("plans", "me", "admin"):
        return await account.show(kind, context, uid, chat_id)
    quota = {"live": "live", "future": "future"}.get(kind, "checks")
    if store.remaining(uid, quota) == 0:
        return await account.send_limit(context.bot, chat_id, uid, quota)
    if kind == "live":
        state["flow"] = "live_channel"
        await context.bot.send_message(chat_id, CHANNEL_PROMPT, parse_mode=HTML)
    elif kind == "future":
        state["flow"] = "future_start"
        await context.bot.send_message(chat_id, FUTURE_START_PROMPT, parse_mode=HTML)
    else:
        state["flow"] = "checker_mtg"
        await context.bot.send_message(chat_id, CHECKER_MTG_PROMPT, parse_mode=HTML, reply_markup=mtg_keyboard("cg"))


async def live_command(update, context):
    if update.message and _allowed(update.effective_user.id):
        await _begin("live", context, update.effective_user.id, update.effective_chat.id)


async def future_command(update, context):
    if update.message and _allowed(update.effective_user.id):
        await _begin("future", context, update.effective_user.id, update.effective_chat.id)


async def checker_command(update, context):
    if update.message and _allowed(update.effective_user.id):
        await _begin("checker", context, update.effective_user.id, update.effective_chat.id)


async def plans_command(update, context):
    if update.message:
        _touch(update.effective_user)
        await _begin("plans", context, update.effective_user.id, update.effective_chat.id)


async def myplan_command(update, context):
    if update.message:
        _touch(update.effective_user)
        await _begin("me", context, update.effective_user.id, update.effective_chat.id)


async def admin_command(update, context):
    if update.message:
        _touch(update.effective_user)
        await _begin("admin", context, update.effective_user.id, update.effective_chat.id)


async def stop_command(update, context):
    if not update.message:
        return
    stopped = stop_session(context.application, update.effective_user.id)
    await update.message.reply_text(note("🛑 SESSION STOPPED") if stopped else NO_SESSION, parse_mode=HTML)


def stop_session(app, uid: int) -> bool:
    session = _sessions(app).pop(uid, None)
    if session and not session["task"].done():
        session["task"].cancel()
        return True
    return False


# ------------------------------------------------------------------ wizard: text steps
async def verify_channel(bot, target, uid: int):
    """Returns (chat_id, label, None) or (None, None, reason)."""
    try:
        chat = await bot.get_chat(target)
        me = await bot.get_chat_member(chat.id, bot.id)
    except TelegramError as exc:
        return None, None, f"CHANNEL NOT REACHABLE ({html.escape(str(exc)[:80])})\n➕ ADD THE BOT TO THE CHANNEL FIRST"
    if chat.type == "channel":
        if me.status not in ("administrator", "creator") or getattr(me, "can_post_messages", True) is False:
            return None, None, "THE BOT IS NOT AN ADMIN WITH POST MESSAGES PERMISSION IN THAT CHANNEL"
    elif me.status in ("left", "kicked"):
        return None, None, "THE BOT IS NOT A MEMBER OF THAT CHAT"
    if chat.type != "private":
        try:
            user = await bot.get_chat_member(chat.id, uid)
            is_admin = user.status in ("administrator", "creator")
        except TelegramError:
            is_admin = False
        if not is_admin:
            return None, None, "ONLY AN ADMIN OF THAT CHANNEL CAN START A SESSION THERE"
    label = f"@{chat.username}" if chat.username else (chat.title or str(chat.id))
    return chat.id, label, None


async def text_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or not msg.text or not _allowed(update.effective_user.id):
        return
    uid = update.effective_user.id
    state = _state(context, uid)
    text = msg.text.strip()
    flow = state.get("flow")
    if not await _gate(context, uid, msg.chat.id):
        return

    _touch(update.effective_user)
    if await account.handle_text(msg, context, state, text, uid):
        return

    if flow == "live_channel":
        target = normalize_channel(text)
        if target is None:
            return await msg.reply_text(note("❌ INVALID CHANNEL USERNAME") + "\n" + CHANNEL_PROMPT, parse_mode=HTML)
        chat_id, label, reason = await verify_channel(context.bot, target, uid)
        if reason:
            return await msg.reply_text(note(f"❌ {reason}", "🔁 SEND THE CHANNEL USERNAME AGAIN"), parse_mode=HTML)
        state.update(flow="live_market", chat_id=chat_id, channel=label)
        return await msg.reply_text(
            note(f"✅ CHANNEL : {html.escape(label)}") + "\n" + MARKET_PROMPT,
            parse_mode=HTML, reply_markup=market_mode_keyboard("lm"))

    if flow in ("future_start", "future_end"):
        try:
            hm = datetime.strptime(text, "%H:%M").strftime("%H:%M")
        except ValueError:
            return await msg.reply_text(
                note("❌ INVALID TIME", "🕒 USE HH:MM (24H)", "✍️ EXAMPLE : <code>13:55</code>"), parse_mode=HTML)
        if flow == "future_start":
            state.update(flow="future_end", future_start=hm)
            return await msg.reply_text(note(f"✅ START TIME : <code>{hm}</code>") + "\n" + FUTURE_END_PROMPT,
                                        parse_mode=HTML)
        state.update(flow="future_market", future_end=hm)
        return await msg.reply_text(
            note(f"✅ START TIME : <code>{state['future_start']}</code>", f"✅ END TIME : <code>{hm}</code>")
            + "\n" + MARKET_PROMPT, parse_mode=HTML, reply_markup=market_mode_keyboard("fm"))

    if flow == "checker":
        mtg, day = state.get("mtg", 0), state.get("day", 0)
        state.clear()
        return await run_checker(update, context, text, mtg, day)

    await msg.reply_text(note("👉 SEND /start TO BEGIN"), parse_mode=HTML)


# ------------------------------------------------------------------ wizard: button steps
async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    if not _allowed(uid):
        return await q.answer("⛔ NOT ALLOWED", show_alert=True)
    state = _state(context, uid)
    data = q.data or ""
    chat_id = q.message.chat.id if q.message else uid

    if data == "join:verify":
        ok, missing, problem = await is_verified(context, uid, force=True)
        if ok:
            await q.answer("✅ VERIFIED")
            state.clear()
            return await q.edit_message_text(welcome_text(q.from_user.first_name), parse_mode=HTML,
                                             reply_markup=start_keyboard(store.is_admin(uid)))
        await q.answer("⚠️ JOIN CHECK FAILED — THE BOT MUST BE AN ADMIN OF THE CHANNELS" if problem else
                       "❌ JOIN " + " & ".join(f"CHANNEL {i}" for i in missing) + " FIRST, THEN TAP VERIFY",
                       show_alert=True)
        try:
            await q.edit_message_text(join_text(missing, problem), parse_mode=HTML, reply_markup=join_keyboard())
        except BadRequest:
            pass  # same text as before
        return

    await q.answer()
    if data not in ("flow:cancel", "session:stop") and not data.startswith("go:") and not await _gate(context, uid, chat_id):
        return

    if data == "flow:cancel":
        state.clear()
        return await q.edit_message_text(note("✖️ CANCELLED", "👉 SEND /start TO BEGIN AGAIN"), parse_mode=HTML)

    if data == "go:menu":
        state.clear()
        return await context.bot.send_message(chat_id, welcome_text(q.from_user.first_name), parse_mode=HTML,
                                              reply_markup=start_keyboard(store.is_admin(uid)))

    if data.startswith("go:"):
        return await _begin(data[3:], context, uid, chat_id)

    if await account.handle_callback(q, context, state, data, uid):
        return

    # SELECT PAIRS: the user ticks his own pairs (live session = lq, future signal = fq)
    if data.startswith(("lq:", "fq:")):
        kind = "live" if data[0] == "l" else "future"
        if state.get("flow") != f"{kind}_pairs":
            return await q.edit_message_text(note("⌛ THIS STEP EXPIRED", f"👉 SEND /{kind} TO START AGAIN"), parse_mode=HTML)
        chosen = state.setdefault("pairs", [])
        arg = data[3:]
        if arg != "done":
            if arg.isdigit() and int(arg) < len(PAIRS):
                pair = PAIRS[int(arg)]
                chosen.remove(pair) if pair in chosen else chosen.append(pair)
                try:
                    await q.edit_message_reply_markup(reply_markup=pairs_keyboard(data[:2], chosen))
                except BadRequest:
                    pass
            return
        if not chosen:
            return await context.bot.send_message(chat_id, note("❌ SELECT AT LEAST ONE PAIR FIRST"), parse_mode=HTML)
        state["pairs"] = chosen = pairs_for_mode("custom", chosen)
        state.update(flow=f"{kind}_mtg", mode="custom")
        done = ([f"✅ CHANNEL : {html.escape(state['channel'])}"] if kind == "live" else
                [f"✅ START TIME : <code>{state['future_start']}</code>", f"✅ END TIME : <code>{state['future_end']}</code>"])
        return await q.edit_message_text(note(*done, _pairs_line(chosen)) + "\n" + MTG_PROMPT, parse_mode=HTML,
                                         reply_markup=mtg_keyboard("lg" if kind == "live" else "fg"))

    if data.startswith("lm:"):
        if state.get("flow") != "live_market":
            return await q.edit_message_text(note("⌛ THIS STEP EXPIRED", "👉 SEND /live TO START AGAIN"), parse_mode=HTML)
        if data[3:] == "custom":
            state.update(flow="live_pairs", pairs=[])
            return await q.edit_message_text(PAIRS_PROMPT, parse_mode=HTML, reply_markup=pairs_keyboard("lq"))
        if data[3:] not in MODE_LABELS:
            return
        state.update(flow="live_mtg", mode=data[3:])
        return await q.edit_message_text(
            note(f"✅ CHANNEL : {html.escape(state['channel'])}", f"✅ MARKET : {MODE_LABELS[state['mode']]}")
            + "\n" + MTG_PROMPT,
            parse_mode=HTML, reply_markup=mtg_keyboard("lg"))

    if data.startswith("lg:"):
        if state.get("flow") != "live_mtg":
            return await q.edit_message_text(note("⌛ THIS STEP EXPIRED", "👉 SEND /live TO START AGAIN"), parse_mode=HTML)
        if data[3:] not in ("0", "1", "2"):
            return
        state.update(flow="live_partial", mtg=int(data[3:]))
        return await q.edit_message_text(
            note(f"✅ CHANNEL : {html.escape(state['channel'])}", f"✅ MARKET : {MODE_LABELS[state['mode']]}",
                 f"✅ MODE : {MTG_LABELS[state['mtg']]}") + "\n" + PARTIAL_PROMPT,
            parse_mode=HTML, reply_markup=partial_keyboard("lp"))

    if data.startswith("lp:"):
        if state.get("flow") != "live_partial" or data[3:] not in ("0", "10", "20", "30", "60"):
            return await q.edit_message_text(note("⌛ THIS STEP EXPIRED", "👉 SEND /live TO START AGAIN"), parse_mode=HTML)
        partial = int(data[3:])
        target, channel, mode, mtg = state["chat_id"], state["channel"], state["mode"], state["mtg"]
        pairs = state.get("pairs") if mode == "custom" else None
        state.clear()
        if store.remaining(uid, "live") == 0:
            await q.edit_message_text(note("⛔ LIVE SESSION NOT STARTED"), parse_mode=HTML)
            return await account.send_limit(context.bot, chat_id, uid, "live")
        for other_uid, s in _sessions(context.application).items():
            if other_uid != uid and s["chat_id"] == target and not s["task"].done():
                return await q.edit_message_text(note("⚠️ A LIVE SESSION IS ALREADY RUNNING IN THAT CHANNEL"),
                                                    parse_mode=HTML)
        stop_session(context.application, uid)
        task = context.application.create_task(live_session_loop(context.application, uid, target, channel, mode, mtg, partial, pairs))
        _sessions(context.application)[uid] = {"task": task, "chat_id": target}
        return await q.edit_message_text(session_started_text(channel, mode, mtg, partial), parse_mode=HTML,
                                         reply_markup=stop_keyboard())

    if data.startswith("fm:"):
        if state.get("flow") != "future_market":
            return await q.edit_message_text(note("⌛ THIS STEP EXPIRED", "👉 SEND /future TO START AGAIN"),
                                             parse_mode=HTML)
        if data[3:] == "custom":
            state.update(flow="future_pairs", pairs=[])
            return await q.edit_message_text(PAIRS_PROMPT, parse_mode=HTML, reply_markup=pairs_keyboard("fq"))
        if data[3:] not in MODE_LABELS:
            return
        state.update(flow="future_mtg", mode=data[3:])
        return await q.edit_message_text(
            note(f"✅ START TIME : <code>{state['future_start']}</code>", f"✅ END TIME : <code>{state['future_end']}</code>",
                 f"✅ MARKET : {MODE_LABELS[state['mode']]}") + "\n" + MTG_PROMPT,
            parse_mode=HTML, reply_markup=mtg_keyboard("fg"))

    if data.startswith("fg:"):
        if state.get("flow") != "future_mtg" or data[3:] not in ("0", "1", "2"):
            return await q.edit_message_text(note("⌛ THIS STEP EXPIRED", "👉 SEND /future TO START AGAIN"),
                                             parse_mode=HTML)
        mtg, mode, start_hm, end_hm = int(data[3:]), state["mode"], state["future_start"], state["future_end"]
        pairs = state.get("pairs") if mode == "custom" else None
        state.clear()
        await q.edit_message_text(
            note(f"🔬 DEEP BACK-TEST STARTED ({settings.future_candle_count} CANDLES PER MARKET)",
                 f"🫯 MODE : {MTG_LABELS[mtg]}",
                 "⏳ PLEASE WAIT — EVERY MARKET IS BEING ANALYSED"), parse_mode=HTML)
        return await generate_future_list(context, chat_id, start_hm, end_hm, mode, mtg, pairs, uid)

    if data.startswith("cg:"):
        if state.get("flow") != "checker_mtg" or data[3:] not in ("0", "1", "2"):
            return await q.edit_message_text(note("⌛ THIS STEP EXPIRED", "👉 SEND /checker TO START AGAIN"),
                                             parse_mode=HTML)
        state.update(flow="checker_day", mtg=int(data[3:]))
        return await q.edit_message_text(note(f"✅ MODE : {MTG_LABELS[state['mtg']]}") + "\n" + CHECKER_DAY_PROMPT,
                                         parse_mode=HTML, reply_markup=day_keyboard("cd"))

    if data.startswith("cd:"):
        if state.get("flow") != "checker_day" or data[3:] not in ("0", "1"):
            return await q.edit_message_text(note("⌛ THIS STEP EXPIRED", "👉 SEND /checker TO START AGAIN"),
                                             parse_mode=HTML)
        state.update(flow="checker", day=int(data[3:]))
        day = now_local().date() - timedelta(days=state["day"])
        return await q.edit_message_text(
            note(f"✅ MODE : {MTG_LABELS[state['mtg']]}",
                 f"✅ DATE : {'YESTERDAY' if state['day'] else 'TODAY'} ({day:%Y-%m-%d})") + "\n" + CHECKER_PROMPT,
            parse_mode=HTML)

    if data == "session:stop":
        stopped = stop_session(context.application, uid)
        return await q.edit_message_text(note("🛑 SESSION STOPPED") if stopped else NO_SESSION, parse_mode=HTML)


# ------------------------------------------------------------------ live session
async def _fetch_all(client, pairs, count):
    sem = asyncio.Semaphore(6)

    async def one(pair):
        async with sem:
            try:
                return pair, await client.candles(pair, count)
            except Exception:
                return pair, None

    return await asyncio.gather(*(one(p) for p in pairs))


def rank_markets(fetched, mtg: int = 0):
    """Pick the strongest PROVEN setup for the chosen MTG mode -> (pair, candles, result) or None.

    Every market's full history is replayed with every strategy (see strategy.py). Only a strategy that
    is firing right now and reached MIN_WINRATE on that market in both halves of its history can win.
    No market with such a setup = no signal this minute.
    """
    best = None
    for pair, candles in fetched:
        if not candles:
            continue
        payout = candles[-1].get("payout")
        if payout is None or payout <= settings.min_payout:
            continue
        res, _ = strategy.best_setup(candles, mtg)
        if not res:
            continue
        score = (res["edge"], res["setup_score"], res["bt_total"], payout)
        if best is None or score > best[0]:
            best = (score, pair, candles, res)
    return best[1:] if best else None


async def load_history(app, client, pairs, progress=None):
    """Deep history (LIVE_CANDLE_COUNT candles) for every market, kept in memory between scans:
    the first call downloads everything, later calls only add the newest candles."""
    cache = app.bot_data.setdefault("deep_history", {})
    sem = asyncio.Semaphore(6)

    async def one(pair):
        async with sem:
            candles = None
            try:
                old = cache.get(pair)
                if old:
                    candles = merge_candles(old, await client.candles(pair, settings.scan_candle_count),
                                            settings.live_candle_count)
                if not candles:
                    candles = await client.candles(pair, settings.live_candle_count,
                                                   timeout=max(30.0, settings.api_timeout))
                cache[pair] = candles
            except Exception as exc:
                log.warning("History failed for %s: %s", pair, exc)
                candles = None  # never trade on stale candles
            if progress:
                progress.step(f"LOADING {display_pair(pair)}")
            return pair, candles

    return await asyncio.gather(*(one(p) for p in pairs))


async def scan_best_pair(app, client, pairs, mtg: int = 0):
    fetched = await load_history(app, client, pairs)
    return await asyncio.to_thread(rank_markets, fetched, mtg)


async def warm_up(app, uid, mode, mtg, pairs=None):
    """Session start: download the deep history once and show what the strategy test found."""
    names = pairs_for_mode(mode, pairs)
    bar = await Progress(app.bot, uid, "MARKET ANALYSIS").start()
    bar.set(0, len(names) * 2)
    try:
        fetched = await load_history(app, app.bot_data["market_client"], names, bar)
        tested = proven = trades = ready = 0
        for pair, candles in fetched:
            bar.step(f"TESTING STRATEGIES ON {display_pair(pair)}")
            if not candles:
                continue
            ev = await asyncio.to_thread(strategy.evaluate, candles, mtg)
            ready += 1
            tested, proven, trades = tested + ev["tested"], proven + ev["proven"], trades + ev["trades"]
    finally:
        await bar.stop()
    await _notify(app.bot, uid, "\n".join([
        "🔬 MARKET ANALYSIS DONE",
        f"📊 MARKETS : {ready}/{len(names)}  •  {settings.live_candle_count} CANDLES EACH",
        f"🧠 STRATEGY TESTS : {tested}  •  PAST TRADES : {trades}",
        f"✅ PASSED {required_rate(mtg) * 100:.0f}%+ ({MTG_LABELS[mtg]}) : {proven}",
        "🎯 A SIGNAL IS SENT ONLY WHEN A PASSED STRATEGY FIRES",
    ]))


async def wait_for_outcome(client, pair, direction, candle_minute):
    """Wait until the candle that opened at `candle_minute` has closed, then settle it.

    Returns (outcome | None, latest_candles). None means no data - nothing is fabricated.
    """
    await _sleep_until(candle_minute + timedelta(minutes=1, seconds=settings.result_delay))
    candles = []
    for attempt in range(10):
        try:
            candles = await client.candles(pair, settings.scan_candle_count)
            candle = find_candle(candles, candle_minute)
            # be sure the candle is final: a newer candle exists, or we already waited a few rounds
            if candle and (has_later_candle(candles, candle_minute) or attempt >= 2):
                return candle_outcome(direction, candle), candles
        except MarketDataError as exc:
            log.warning("Result fetch failed for %s: %s", pair, exc)
        await asyncio.sleep(3)
    try:  # fallback: checker rows (time + colour)
        for row in await client.checker_rows(pair, 30):
            if row.get("time") and minute_floor(row["time"]) == minute_floor(candle_minute):
                colour = row.get("colour", "")
                if colour in ("green", "red"):
                    won = (colour == "green") == (direction == "CALL")
                    return ("WIN" if won else "LOSS"), candles
    except MarketDataError as exc:
        log.warning("Checker fallback failed for %s: %s", pair, exc)
    return None, candles


async def _send_photo(bot, chat_id, path, caption):
    try:
        with open(path, "rb") as photo:
            await bot.send_photo(chat_id=chat_id, photo=photo, caption=caption, parse_mode=HTML)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


async def _notify(bot, uid, text):
    try:
        await bot.send_message(uid, note(text), parse_mode=HTML)
    except TelegramError:
        pass


async def run_cycle(app, uid, chat_id, channel, mode, mtg, results: list | None = None, pairs=None) -> bool:
    """One prediction + its result. Returns False when nothing was sent."""
    bot = app.bot
    client = app.bot_data["market_client"]

    # scan a few seconds early, then send the signal exactly 30s before the entry minute (UTC+6)
    scan_at, send_at, entry = next_signal_times(now_local())
    await _sleep_until(scan_at)
    best = await scan_best_pair(app, client, pairs_for_mode(mode, pairs), mtg)
    if not best:
        return False
    pair, candles, res = best
    entry_hm = entry.strftime("%H:%M")
    stamp = entry.strftime("%Y%m%d%H%M")
    if not claim_event(f"sig:{chat_id}:{stamp}"):
        return False

    path = await asyncio.to_thread(make_prediction_chart, candles, pair, res["direction"], entry_hm)
    if now_local() > send_at + timedelta(seconds=15):
        try:
            os.remove(path)
        except OSError:
            pass
        return False  # too slow: users would not have enough time before the entry
    await _sleep_until(send_at)
    await _send_photo(bot, chat_id, path, format_prediction(channel, pair, mode, res, entry_hm, mtg))

    # MAIN candle, then MTG 1 / MTG 2 candles only after a loss
    outcomes, settled, latest = [], None, candles
    while settled is None:
        outcome, fresh = await wait_for_outcome(client, pair, res["direction"], entry + timedelta(minutes=len(outcomes)))
        latest = fresh or latest
        if outcome is None:
            await _notify(bot, uid, f"⚠️ NO CANDLE DATA FOR {display_pair(pair)} {entry_hm}\n⏭ RESULT SKIPPED")
            return True
        outcomes.append(outcome)
        settled = settle(outcomes, mtg)

    if results is not None:
        results.append({"pair": pair, "time": entry_hm, "direction": res["direction"], "status": settled["status"],
                        "label": settled["label"]})
    if claim_event(f"res:{chat_id}:{stamp}"):
        path = await asyncio.to_thread(make_result_chart, latest, pair, res["direction"], entry,
                                       settled["steps"], settled["label"])
        await _send_photo(bot, chat_id, path, format_result(channel, pair, res["direction"], entry_hm, mtg, settled))
    return True


async def live_session_loop(app, uid, chat_id, channel, mode, mtg, partial=0, pairs=None):
    results: list[dict] = []  # results since the last partial
    period_start = now_local()
    try:
        await app.bot.send_message(chat_id, session_started_text(channel, mode, mtg, partial), parse_mode=HTML)
        try:
            await warm_up(app, uid, mode, mtg, pairs)
        except TelegramError as exc:
            log.warning("Warm-up message failed: %s", exc)
        idle = 0  # minutes in a row without a passing setup
        while True:
            if store.remaining(uid, "live") == 0:  # today's plan limit is used up
                try:
                    await account.send_limit(app.bot, uid, uid, "live")
                except TelegramError:
                    pass
                await _notify(app.bot, uid, "🛑 LIVE SESSION STOPPED")
                break
            try:
                sent = await run_cycle(app, uid, chat_id, channel, mode, mtg, results, pairs)
                if sent:
                    store.add_usage(uid, "live")
                # partial: every result of the finished period together in one message
                if partial and now_local() >= period_start + timedelta(minutes=partial):
                    now = now_local()
                    if results:
                        await app.bot.send_message(
                            chat_id, format_partial(channel, partial, period_start.strftime("%H:%M"),
                                                    now.strftime("%H:%M"), results, mtg), parse_mode=HTML)
                    results.clear()
                    period_start = now
            except (Forbidden, BadRequest) as exc:
                raise exc
            except TelegramError as exc:
                log.warning("Telegram error in live session: %s", exc)
                sent = False
            except Exception:
                log.exception("Live session cycle failed")
                sent = False
            if not sent:
                idle += 1
                if idle % settings.live_idle_notice == 0:
                    await _notify(app.bot, uid, f"⏳ NO {required_rate(mtg) * 100:.0f}%+ SETUP IN THE LAST "
                                                f"{settings.live_idle_notice} MIN\n🔎 STILL SCANNING EVERY MINUTE")
                await _sleep_until(minute_floor(now_local()) + timedelta(minutes=1, seconds=1))
            else:
                idle = 0
    except asyncio.CancelledError:
        raise
    except (Forbidden, BadRequest) as exc:
        await _notify(app.bot, uid, f"🛑 LIVE SESSION STOPPED\n❌ CANNOT POST TO {html.escape(channel)} ({html.escape(str(exc)[:120])})")
    finally:
        session = _sessions(app).get(uid)
        if session and session["task"] is asyncio.current_task():
            _sessions(app).pop(uid, None)


# ------------------------------------------------------------------ future signal generator
async def _fetch_deep(client, pairs, count, progress=None):
    """Big history download for the future back-test: few requests at a time, one retry each."""
    sem = asyncio.Semaphore(4)

    async def one(pair):
        async with sem:
            candles = None
            for attempt in range(2):
                try:
                    candles = await client.candles(pair, count, timeout=max(60.0, settings.api_timeout))
                    break
                except Exception as exc:
                    log.warning("Deep history failed for %s (try %s): %s", pair, attempt + 1, exc)
            if progress:
                progress.step(f"LOADING {display_pair(pair)}")
            return pair, candles

    return dict(await asyncio.gather(*(one(p) for p in pairs)))


def future_window(start_hm: str, end_hm: str, now: datetime):
    """The next start-end window after `now` (the end may be after midnight)."""
    sh, sm = map(int, start_hm.split(":"))
    eh, em = map(int, end_hm.split(":"))
    start = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
    if start <= now:
        start += timedelta(days=1)
    end = start.replace(hour=eh, minute=em)
    if end < start:
        end += timedelta(days=1)
    return start, end


async def generate_future_list(context, chat_id, start_hm, end_hm, mode, mtg=0, pairs=None, uid=None):
    client = context.application.bot_data["market_client"]
    left = store.remaining(uid, "future") if uid is not None else None
    if left == 0:
        return await account.send_limit(context.bot, chat_id, uid, "future")
    limit = settings.future_max_signals if left is None else min(settings.future_max_signals, left)
    start, end = future_window(start_hm, end_hm, now_local())
    names = pairs_for_mode(mode, pairs)
    bar = await Progress(context.bot, chat_id, "MARKET ANALYSIS").start()
    bar.set(0, len(names) * 2)
    try:
        pair_candles = await _fetch_deep(client, names, settings.future_candle_count, bar)
        # heavy maths runs in a worker thread so live sessions keep running meanwhile
        entries, stats = await asyncio.to_thread(
            pick_future_signals, pair_candles, start, end, None, limit, mtg,
            lambda pair: bar.step(f"BACK-TESTING {display_pair(pair)}"))
    finally:
        await bar.stop()
    checked = [f"🔬 MARKETS CHECKED : {stats['markets']}  •  PAYOUT {settings.min_payout:.0f}%+ : {stats['payout_ok']}",
               f"🕯 CANDLES ANALYZED : {stats['candles']}",
               f"🫯 MODE : {MTG_LABELS[mtg]}  •  MIN WIN RATE : {required_rate(mtg) * 100:.0f}%"]
    if not entries:
        return await context.bot.send_message(
            chat_id, note(f"❌ NO TIME SLOT REACHED {required_rate(mtg) * 100:.0f}% FOR {start_hm} - {end_hm}", *checked,
                          "🛡 NOTHING WEAKER IS SENT", "🔁 TRY ANOTHER TIME OR A LONGER TIME RANGE"), parse_mode=HTML)
    if uid is not None:
        store.add_usage(uid, "future", len(entries))
        after = store.remaining(uid, "future")
        if after is not None:
            checked.append(f"🎟 FUTURE SIGNALS LEFT TODAY : {after}")
    if pairs:
        checked.insert(0, _pairs_line(pairs_for_mode(mode, pairs)))
    avg = sum(e[3] for e in entries) * 100 / len(entries)
    rows = [(pair, when.astimezone(settings.tz).strftime("%H:%M"), side) for pair, when, side, _ in entries]
    await context.bot.send_message(
        chat_id, format_future_signals(start.strftime("%Y-%m-%d"), mode, rows,
                                       checked + [f"📈 BACK-TEST WIN RATE : {avg:.0f}%"], mtg), parse_mode=HTML)


# ------------------------------------------------------------------ checker
async def run_checker(update, context, raw_text, mtg: int = 0, day_offset: int = 0):
    """Check a pasted list with the chosen mode and date: NON MTG = entry candle only,
    MTG 1 / MTG 2 = one / two extra candles after a loss. day_offset: 0 = today, 1 = yesterday."""
    uid = update.effective_user.id
    if store.remaining(uid, "checks") == 0:
        return await account.send_limit(context.bot, update.effective_chat.id, uid, "checks")
    signals = parse_signals(raw_text)
    if not signals:
        return await update.message.reply_text(note("❌ NO VALID SIGNALS FOUND"), parse_mode=HTML)
    client = context.application.bot_data["market_client"]
    day = now_local().date() - timedelta(days=day_offset)
    rows_cache = {}

    async def check(signal):
        try:
            if signal["pair"] not in rows_cache:
                rows_cache[signal["pair"]] = await client.checker_rows(signal["pair"], 3000)
            return evaluate_checker_signal(signal, rows_cache[signal["pair"]], mtg=mtg, day=day)
        except Exception:
            return {**signal, "status": "ERROR", "label": "ERROR"}

    results = [await check(s) for s in signals[:60]]
    store.add_usage(uid, "checks")
    label = f"{'YESTERDAY' if day_offset else 'TODAY'} ({day:%Y-%m-%d})"
    for text in checker_messages(results, mtg, label):
        await update.message.reply_text(text, parse_mode=HTML)


def checker_messages(results: list[dict], mtg: int = 0, day_label: str | None = None) -> list[str]:
    """Result lines carry only an emoji: ✅ win, ✅¹ / ✅² win on MTG 1 / MTG 2, ❌ loss, ⏳ pending."""
    wins = sum(r["status"] == "WIN" for r in results)
    mtg_wins = sum(r["status"] == "MTG WIN" for r in results)
    losses = sum(r["status"] == "LOSS" for r in results)
    pending = sum(r["status"] == "PENDING" for r in results)
    lines = []
    for r in results:
        side = "BUY" if r["prediction"] == "CALL" else "SELL"
        lines.append(f"M1 {display_pair(r['pair'])}  {r.get('time') or '--:--'} {side} {result_icon(r['status'], r.get('label'))}")
    done = wins + mtg_wins + losses
    summary = [
        f"📊 TOTAL : {len(results)}",
        f"✅ : {wins}" + (f"   •   ✅¹ ✅² : {mtg_wins}" if mtg else "") + f"   •   ❌ : {losses}" + (f"   •   ⏳ : {pending}" if pending else ""),
        f"🎯 ACCURACY : {round((wins + mtg_wins) * 100 / done)}%" if done else "🎯 ACCURACY : N/A",
    ]
    chunks = [lines[i:i + 40] for i in range(0, len(lines), 40)]  # keeps every message under Telegram's limit
    out = []
    for n, chunk in enumerate(chunks):
        last = n == len(chunks) - 1
        head = ([f"🗓 DATE : {day_label}"] if day_label else []) + [f"🫯 MODE : {MTG_LABELS[mtg]}"] if n == 0 else None
        out.append(card("TRADER SAIF CHECKER", head, chunk, summary if last else None,
                        footer=BRAND_FOOTER if last else None))
    return out
