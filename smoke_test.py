"""Offline smoke test: imports every module and checks the core rules. No token / network needed."""
import os
import tempfile
from datetime import datetime, timedelta, timezone

_tmp = tempfile.mkdtemp(prefix="saif_smoke_")
os.environ["TS_DB_PATH"] = os.path.join(_tmp, "smoke.db")

import bot  # noqa: F401,E402
from trader_saif import store  # noqa: E402
from trader_saif import app, chart, checker, config, handlers, history, keyboards, market_data, markets, signals  # noqa: E402

# --- markets
assert len(markets.PAIRS) == len(set(markets.PAIRS))
assert len(markets.REAL_PAIRS) == 13 and len(markets.OTC_PAIRS) == 16
assert markets.normalize_pair("AUDCAD") == "AUDCAD" and markets.normalize_pair("AUDCAD_otc") is None
assert markets.normalize_pair("usdbdt-otc") == "USDBDT_otc"
assert markets.pairs_for_mode("otc") == list(markets.OTC_PAIRS)
assert markets.pairs_for_mode("real") == list(markets.REAL_PAIRS)
assert len(markets.pairs_for_mode("mixed")) == 29

# --- candles (API style: newest first, naive time strings are UTC+6)
tz = config.settings.tz
start = datetime(2026, 12, 21, 21, 0, tzinfo=tz)
rows, price = [], 1.0
for i in range(60):
    close = price + (0.001 if i % 3 else -0.0007)
    t = start + timedelta(minutes=i)
    rows.append({"time": t.strftime("%Y-%m-%d %H:%M:%S"), "epoch": int(t.timestamp()), "open": price,
                 "high": max(price, close) + 0.0002, "low": min(price, close) - 0.0002, "close": close,
                 "colour": "green" if close > price else "red", "payout": 90})
    price = close
candles = market_data.parse_candles({"success": True, "data": rows[::-1]})
assert len(candles) == 60 and candles[0]["time"] < candles[-1]["time"]
assert market_data.find_candle(candles, start + timedelta(minutes=5))["open"] == rows[5]["open"]
assert market_data.find_candle(candles, start + timedelta(minutes=99)) is None
assert market_data.has_later_candle(candles, start + timedelta(minutes=58))
assert not market_data.has_later_candle(candles, start + timedelta(minutes=59))
assert market_data.parse_candles({"success": True, "data": [{"time": "2026-12-21 21:55:00", "open": 1, "high": 1,
       "low": 1, "close": 1}]})[0]["time"] == datetime(2026, 12, 21, 15, 55, tzinfo=timezone.utc)

# --- result / MTG rules
up, down, doji = {"open": 1, "close": 2}, {"open": 2, "close": 1}, {"open": 1, "close": 1}
assert signals.candle_outcome("CALL", up) == "WIN" and signals.candle_outcome("CALL", down) == "LOSS"
assert signals.candle_outcome("PUT", down) == "WIN" and signals.candle_outcome("PUT", up) == "LOSS"
assert signals.candle_outcome("CALL", doji) == "LOSS" and signals.candle_outcome("PUT", doji) == "LOSS"
W, L = "WIN", "LOSS"
# Non MTG: settled by the main candle only
assert signals.settle([W], 0)["status"] == "WIN"
assert signals.settle([L], 0)["status"] == "LOSS" and len(signals.settle([L], 0)["steps"]) == 1
# MTG 1: one recovery candle
assert signals.settle([W], 1)["status"] == "WIN"
assert signals.settle([L], 1) is None
assert signals.settle([L, W], 1) == {"status": "MTG WIN", "label": "MTG 1 WIN", "steps": [("MAIN", L), ("MTG 1", W)]}
assert signals.settle([L, L], 1)["status"] == "LOSS"
# MTG 2: two recovery candles
assert signals.settle([L], 2) is None and signals.settle([L, L], 2) is None
assert signals.settle([L, W], 2)["label"] == "MTG 1 WIN"
assert signals.settle([L, L, W], 2)["label"] == "MTG 2 WIN" and signals.settle([L, L, W], 2)["status"] == "MTG WIN"
assert signals.settle([L, L, L], 2)["status"] == "LOSS" and len(signals.settle([L, L, L], 2)["steps"]) == 3

# --- formats
assert signals.bold_serif("TRADER_SAIF 1") == "𝐓𝐑𝐀𝐃𝐄𝐑_𝐒𝐀𝐈𝐅 𝟏"
assert signals.normalize_channel("𝐓𝐑𝐀𝐃𝐄𝐑_𝐒𝐀𝐈𝐅") == "@TRADER_SAIF"
assert signals.normalize_channel("@channel") == "@channel"
assert signals.normalize_channel("https://t.me/My_Channel") == "@My_Channel"
assert signals.normalize_channel("-1001234567890") == -1001234567890
assert signals.normalize_channel("bad name!") is None
future = signals.format_future_signals("2026-12-21", "mixed", [("USDBDT_otc", "13:55", "BUY"), ("EURUSD", "13:58", "SELL")])
import re  # noqa: E402
plain = lambda t: re.sub(r"<[^>]+>", "", t)  # what a user sees / copies in Telegram
assert "M1 USDBDT-OTC  13:55 BUY\nM1 EURUSD  13:58 SELL" in plain(future)
assert "CHANNEL" not in future and "OTC/REAL MARKET" in future and "TOTAL SIGNALS : 2" in future
res = {"direction": "CALL", "confidence": 84, "payout": 90}
pred = signals.format_prediction("@channel", "EURUSD", "real", res, "21:57", 2)
settled = signals.settle([L, W], 2)
result = signals.format_result("@channel", "EURUSD", "CALL", "21:57", 2, settled)
assert "21:57" in pred and "MTG 2" in pred and "FUTURE SIGNAL BOT" not in pred
assert "MTG 1 WIN" in result and "MAIN : LOSS" in result and len(result) < 1024 and len(pred) < 1024
# every message: all text bold and inside block quotes
for text in (future, pred, result, handlers.welcome_text("Saif"), handlers.CHANNEL_PROMPT, handlers.CHECKER_PROMPT,
             handlers.FUTURE_START_PROMPT, handlers.session_started_text("@channel", "otc", 1, 30)):
    assert "<blockquote><b>" in text and text.count("<blockquote>") == text.count("</blockquote>")
    assert text.count("<b>") == text.count("</b>")
    assert not re.sub(r"<blockquote>.*?</blockquote>|<b>.*?</b>", "", text, flags=re.S).strip(" \n👑💎⚡️📡🔮🔍🚀👇")
welcome = handlers.welcome_text("Saif")
assert "SUPPORT : @TRADER_SAIF" in welcome and "CHANNEL :" not in welcome and "𝐒𝐀𝐈𝐅" in welcome and len(welcome) < 4096

# --- duplicate guard
assert history.claim_event("sig:-100:202612212157") is True
assert history.claim_event("sig:-100:202612212157") is False
assert history.claim_event("res:-100:202612212157") is True
assert history.claim_event("res:-100:202612212157") is False

# --- checker parsing + settlement
parsed = checker.parse_signals(plain(future) + "\n\n23:50 GBPUSD CALL")
assert [(p["pair"], p["time"], p["prediction"]) for p in parsed] == [
    ("USDBDT_otc", "13:55", "CALL"), ("EURUSD", "13:58", "PUT"), ("GBPUSD", "23:50", "CALL")]
now = datetime(2026, 12, 21, 22, 30, tzinfo=tz)
row = [{"time": datetime(2026, 12, 21, 22, 0, tzinfo=tz), "colour": "green"}]
assert checker.evaluate_checker_signal({"pair": "EURUSD", "time": "22:00", "prediction": "CALL"}, row, now)["status"] == "WIN"
assert checker.evaluate_checker_signal({"pair": "EURUSD", "time": "22:00", "prediction": "PUT"}, row, now)["status"] == "LOSS"
assert checker.evaluate_checker_signal({"pair": "EURUSD", "time": "22:05", "prediction": "PUT"}, row, now)["status"] == "NO DATA"

# --- charts (prediction + result screenshots)
entry = start + timedelta(minutes=57)
out_dir = os.environ.get("SMOKE_KEEP_DIR")
for path, name in (
    (chart.make_prediction_chart(candles[:57], "USDBDT_otc", "CALL", "21:57"), "prediction.png"),
    (chart.make_result_chart(candles, "USDBDT_otc", "CALL", entry, settled["steps"], settled["label"]), "result.png"),
):
    assert os.path.getsize(path) > 5000
    if out_dir:
        os.replace(path, os.path.join(out_dir, name))
    else:
        os.remove(path)

# --- telegram wiring (no network)
application = app.build_application("123456:TEST-TOKEN-FOR-SMOKE-TEST")
assert len(application.handlers[0]) == 10
for kb in (keyboards.start_keyboard(), keyboards.market_mode_keyboard("lm"), keyboards.mtg_keyboard("lg"), keyboards.partial_keyboard("lp"), keyboards.stop_keyboard()):
    assert all(len(b.callback_data.encode()) <= 64 for row in kb.inline_keyboard for b in row if b.callback_data)
    # coloured inline buttons (Bot API "style")
    assert all(b.to_dict().get("style") in ("primary", "success", "danger") for row in kb.inline_keyboard for b in row)
start_kb = keyboards.start_keyboard().inline_keyboard
assert start_kb[0][0].to_dict()["style"] == "success" and start_kb[-1][0].url == "https://t.me/TRADER_SAIF"
_norm = lambda t: __import__("unicodedata").normalize("NFKC", t)
assert "SUPPORT" in _norm(start_kb[-1][0].text) and "JOIN" not in _norm(" ".join(b.text for r in start_kb for b in r))
assert [b.callback_data for b in start_kb[2]] == ["go:plans", "go:me"]
assert keyboards.start_keyboard(True).inline_keyboard[-1][0].callback_data == "go:admin"
assert keyboards.market_mode_keyboard("fm").inline_keyboard[3][0].callback_data == "fm:custom"
_pk = keyboards.pairs_keyboard("lq", ["EURUSD"]).inline_keyboard
assert sum(len(r) for r in _pk[:-2]) == 29 and _pk[-2][0].callback_data == "lq:done"
assert sum(b.text.startswith("✅ ") for r in _pk[:-2] for b in r) == 1
assert keyboards.stop_keyboard().inline_keyboard[0][0].to_dict()["style"] == "danger"
labels = " ".join(b.text for kb in (keyboards.start_keyboard(),) for row in kb.inline_keyboard for b in row).upper()
assert "MAIN MENU" not in labels and "HISTORY" not in labels and "CHANNEL SETUP" not in labels

print("Smoke tests passed.")

# --- live signal timing: always sent 30s before the entry minute
_d = datetime(2026, 12, 21, 22, 30, tzinfo=timezone(timedelta(hours=6)))
for _sec, _send, _entry in ((0, (30, 30), (22, 31)), (20, (30, 30), (22, 31)), (26, (31, 30), (22, 32)), (45, (31, 30), (22, 32))):
    _scan, _s, _e = signals.next_signal_times(_d.replace(second=_sec), 30, 12)
    assert (_s.minute, _s.second) == _send and (_e.hour, _e.minute) == _entry, (_sec, _s, _e)
    assert (_e - _s).total_seconds() == 30 and (_s - _scan).total_seconds() == 12
assert "CHANNEL" not in pred and "PROVIDED BY TRADER SAIF BOT" in pred and "CHANNEL" not in result
print("Timing tests passed.")

# --- live partial: all results of the period in one message, MTG WIN counts as a win
_rows = [{"pair": "EURUSD", "time": "21:57", "direction": "CALL", "status": "WIN", "label": "WIN"},
         {"pair": "USDBDT_otc", "time": "22:01", "direction": "PUT", "status": "MTG WIN", "label": "MTG 1 WIN"},
         {"pair": "GBPUSD", "time": "22:06", "direction": "PUT", "status": "LOSS", "label": "LOSS"},
         {"pair": "EURJPY", "time": "22:09", "direction": "CALL", "status": "WIN", "label": "WIN"}]
assert signals.partial_counts(_rows) == {"total": 4, "win": 2, "mtg_win": 1, "loss": 1, "accuracy": 75}
_partial = signals.format_partial("@channel", 30, "21:50", "22:20", _rows, 2)
assert "EVERY 30 MIN" in _partial and "USDBDT-OTC  22:01 SELL ✅¹" in plain(_partial) and "EURUSD  21:57 BUY ✅\n" in plain(_partial) and "ACCURACY : 75%" in _partial
assert "CHANNEL" not in _partial and "PARTIAL : EVERY 1 HOUR" in handlers.session_started_text("@c", "otc", 1, 60)
assert len(signals.format_partial("@channel", 60, "21:00", "22:00", _rows * 15, 2)) < 4096

# --- future engine: strict back-test, payout >= 80, only inside the given time, never every minute
from trader_saif import future  # noqa: E402
import random  # noqa: E402
random.seed(7)
_tz = timezone(timedelta(hours=6))
_t0 = datetime(2026, 12, 19, 0, 0, tzinfo=_tz)


def _market(payout, biased=True):
    out, price = [], 100.0
    for i in range(3000):
        t = _t0 + timedelta(minutes=i)
        up = random.random() < 0.5
        if biased and t.minute == 7:
            up = True  # minute :07 always closes green
        o = price
        c = o + (0.02 if up else -0.02)
        out.append({"time": t, "open": o, "close": c, "high": max(o, c) + 0.01, "low": min(o, c) - 0.01, "payout": payout})
        price = c
    return out


_good = _market(85)
assert future.strong_slots(_good).get(7, {}).get("direction") == "CALL"
_ws, _we = handlers.future_window("10:00", "12:30", _t0 + timedelta(minutes=3000))
assert _ws.strftime("%d %H:%M") == "21 10:00" and _we.strftime("%d %H:%M") == "21 12:30"
_entries, _stats = future.pick_future_signals({"EURUSD": _good, "GBPUSD": _market(79), "EURJPY": None}, _ws, _we)
assert _stats["markets"] == 2 and _stats["payout_ok"] == 1 and _stats["candles"] == 3000
assert all(p == "EURUSD" and _ws <= w <= _we for p, w, _, _ in _entries)  # payout 79 market is never used
assert {(w.strftime("%H:%M"), s) for _, w, s, _ in _entries} >= {("10:07", "BUY"), ("11:07", "BUY"), ("12:07", "BUY")}
assert len(_entries) <= 12  # 151 minutes in the window, only the slots that passed
_times = sorted(w for _, w, _, _ in _entries)
assert all((b - a).total_seconds() >= 180 for a, b in zip(_times, _times[1:]))
assert future.pick_future_signals({"EURUSD": _market(85, biased=False)[:500]}, _ws, _we)[0] == []  # too little history
print("Partial + future tests passed.")

# --- join gate: JOIN CHANNEL 1 + JOIN CHANNEL 2 + VERIFY, nobody gets in without joining both
import asyncio  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from telegram.error import TelegramError  # noqa: E402

assert config.settings.required_channels == ("@Extreme_mod", "@TRADING_BY_SAIF")
assert config._channels("https://t.me/Extreme_mod , t.me/TRADING_BY_SAIF/") == ("@Extreme_mod", "@TRADING_BY_SAIF")
_jk = keyboards.join_keyboard().inline_keyboard
assert [r[0].url for r in _jk[:2]] == ["https://t.me/Extreme_mod", "https://t.me/TRADING_BY_SAIF"]
assert _jk[2][0].callback_data == "join:verify" and len(_jk) == 3
_jt = handlers.join_text([2])
assert "JOIN CHANNEL 1 : @Extreme_mod" in _jt and "JOIN CHANNEL 2 : @TRADING_BY_SAIF" in _jt
assert "NOT JOINED YET : CHANNEL 2" in _jt and "CHANNEL 1\n" not in _jt.split("NOT JOINED YET")[1]
assert _jt.count("<blockquote>") == _jt.count("</blockquote>") and _jt.count("<b>") == _jt.count("</b>")


class _Bot:
    """Fake Telegram: `members` = channel -> status, a missing channel raises (bot is not an admin)."""
    def __init__(self, members):
        self.members, self.calls, self.sent = members, 0, []

    async def get_chat_member(self, chat, uid):
        self.calls += 1
        if chat not in self.members:
            raise TelegramError("Member list is inaccessible")
        return SimpleNamespace(status=self.members[chat], is_member=False)

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text, kw))


def _ctx(bot):
    return SimpleNamespace(bot=bot, application=SimpleNamespace(bot_data={}))


async def _gate_tests():
    both = _Bot({"@Extreme_mod": "member", "@TRADING_BY_SAIF": "administrator"})
    assert await handlers.check_membership(both, 1) == ([], False)
    assert await handlers.check_membership(_Bot({"@Extreme_mod": "member", "@TRADING_BY_SAIF": "left"}), 1) == ([2], False)
    assert await handlers.check_membership(_Bot({"@Extreme_mod": "kicked", "@TRADING_BY_SAIF": "left"}), 1) == ([1, 2], False)
    # the bot cannot check a channel -> the user is NOT let in
    assert await handlers.check_membership(_Bot({"@Extreme_mod": "member"}), 1) == ([2], True)
    # a passed check is remembered, a forced check asks Telegram again
    ctx = _ctx(both)
    both.calls = 0
    assert (await handlers.is_verified(ctx, 1))[0] and both.calls == 2
    assert (await handlers.is_verified(ctx, 1))[0] and both.calls == 2
    both.members["@Extreme_mod"] = "left"
    assert await handlers.is_verified(ctx, 1, force=True) == (False, [1], False)
    assert (await handlers.is_verified(ctx, 1))[0] is False  # leaving a channel also clears the memory
    # the gate sends the join message with both join buttons and blocks the feature
    ctx = _ctx(_Bot({"@Extreme_mod": "left", "@TRADING_BY_SAIF": "left"}))
    await handlers._begin("future", ctx, 5, 5)
    assert len(ctx.bot.sent) == 1 and "JOIN REQUIRED" in plain(ctx.bot.sent[0][1]).translate(str.maketrans(signals._BOLD, signals._PLAIN))
    assert ctx.bot.sent[0][2]["reply_markup"].inline_keyboard[2][0].callback_data == "join:verify"
    assert handlers._state(ctx, 5) == {}
    # joined both -> the feature opens
    ctx = _ctx(_Bot({"@Extreme_mod": "member", "@TRADING_BY_SAIF": "member"}))
    await handlers._begin("future", ctx, 5, 5)
    assert handlers._state(ctx, 5)["flow"] == "future_start"
    await handlers._begin("checker", ctx, 5, 5)  # the checker asks the MTG mode first
    assert handlers._state(ctx, 5)["flow"] == "checker_mtg"
    assert ctx.bot.sent[-1][2]["reply_markup"].inline_keyboard[1][0].callback_data == "cg:1"

asyncio.run(_gate_tests())
print("Join gate tests passed.")

# --- MTG back-test rules (Future Signal)
assert future.chance_rate(0) == 0.5 and future.chance_rate(1) == 0.75 and future.chance_rate(2) == 0.875
assert round(future.required_rate(0, 0.62), 3) == 0.62 and round(future.required_rate(1, 0.62), 4) == 0.8125
assert round(future.required_rate(2, 0.62), 4) == 0.9062


def _mtg_market(win_at):
    """Random market where minute :20 is red but the candle `win_at` minutes later is always green."""
    out, price = [], 100.0
    for i in range(3000):
        t = _t0 + timedelta(minutes=i)
        up = random.random() < 0.5
        if t.minute == 20:
            up = False
        if t.minute in range(21, 20 + win_at):
            up = False
        if t.minute == 20 + win_at:
            up = True
        o = price
        c = o + (0.02 if up else -0.02)
        out.append({"time": t, "open": o, "close": c, "high": max(o, c) + 0.01, "low": min(o, c) - 0.01, "payout": 90})
        price = c
    return out


_real_trend, future._trend = future._trend, lambda c: 0  # the trend filter is tested above; here: MTG only
_m1 = _mtg_market(1)  # :20 red, :21 green -> a BUY at :20 only wins with MTG 1
assert future.strong_slots(_m1, mtg=0).get(20, {}).get("direction") != "CALL"
assert future.strong_slots(_m1, mtg=1).get(20, {}).get("direction") == "CALL"
_m2 = _mtg_market(2)  # :20 red, :21 red, :22 green -> a BUY at :20 only wins with MTG 2
assert future.strong_slots(_m2, mtg=1).get(20, {}).get("direction") != "CALL"
assert future.strong_slots(_m2, mtg=2).get(20, {}).get("direction") == "CALL"
# a random market: a higher MTG mode must not hand out signals for free
_rnd = _market(90, biased=False)
assert all(len(future.strong_slots(_rnd, mtg=m)) <= 2 for m in (0, 1, 2))
_e1, _ = future.pick_future_signals({"EURUSD": _m1}, _ws, _we, mtg=1)
# :19 SELL, :20 BUY and :21 BUY all win every time with MTG 1; only one of them fits inside the gap
assert {(w.strftime("%H:%M"), s) for _, w, s, _ in _e1} & {("10:19", "SELL"), ("10:20", "BUY"), ("10:21", "BUY")}
_t1 = sorted(w for _, w, _, _ in _e1)
assert all((b - a).total_seconds() >= 180 for a, b in zip(_t1, _t1[1:]))
future._trend = _real_trend
_fm = signals.format_future_signals("2026-12-21", "otc", [("USDBDT_otc", "13:55", "BUY")], mtg_mode=2)
assert "MTG : MTG 2" in _fm and checker.parse_signals(plain(_fm)) == [{"pair": "USDBDT_otc", "prediction": "CALL", "time": "13:55"}]

# --- live analysis: MTG aware walk-forward back-test and market ranking
assert signals.chance_rate(0) == 0.5 and signals.chance_rate(2) == 0.875
# the 80% rule (user's rule): NON MTG needs 80%, MTG modes never less than that
assert future.required_rate(0) == 0.80 and future.required_rate(1) == 0.8125 and round(future.required_rate(2), 4) == 0.9062
from trader_saif import strategy  # noqa: E402


def _pattern_market(obey=1.0, n=3000, seed=11, payout=90):
    """Random candles, but after 3 reds the next is green and after 3 greens the next is red (`obey` share)."""
    rnd, out, price, cols = random.Random(seed), [], 100.0, []
    for i in range(n):
        up = rnd.random() < 0.5
        if len(cols) >= 3 and cols[-1] == cols[-2] == cols[-3] and rnd.random() < obey:
            up = not cols[-1]
        if i >= n - 3:
            up = False  # ends with 3 reds -> the reversal setup is firing right now
        o = price
        c = o + (0.02 if up else -0.02)
        out.append({"time": _t0 + timedelta(minutes=i), "open": o, "close": c, "high": max(o, c) + 0.01,
                    "low": min(o, c) - 0.01, "payout": payout})
        price, cols = c, cols + [up]
    return out


_pm = _pattern_market()
_sig, _ev = strategy.best_setup(_pm, 0)
assert _sig and _sig["direction"] == "CALL" and _sig["confidence"] >= 80 and "3-CANDLE REVERSAL" in _sig["strategy"]
assert _ev["tested"] >= 25 and _sig["bt_total"] >= 30
# a strategy that wins only 70% of the time is NOT sent (below the 80% bar), a coin-flip market never
assert strategy.best_setup(_pattern_market(0.4), 0)[0] is None
assert all(strategy.best_setup(_pattern_market(0.0, seed=s), 0)[0] is None for s in range(5))
assert strategy.best_setup(_pm[-500:], 0)[0] is None  # too little history to prove anything
_asleep = _pm[:-10] + [dict(c, close=c["open"]) for c in _pm[-10:]]
assert strategy.best_setup(_asleep, 0)[0] is None  # a sleeping market (doji candles) is never traded
assert handlers.rank_markets([("EURUSD", _pattern_market(payout=70)), ("GBPUSD", None)], 0) is None  # payout too low / no data
_pick = handlers.rank_markets([("EURUSD", _pattern_market(0.0)), ("USDBDT_otc", _pm)], 0)
assert _pick and _pick[0] == "USDBDT_otc" and _pick[2]["direction"] == "CALL"
_pt = signals.format_prediction("@c", _pick[0], "otc", _pick[2], "21:57", 0)
assert "BACK-TEST :" in _pt and "STRATEGY : 3-CANDLE REVERSAL" in _pt
_old, _fresh = _pm[:2990], _pm[2985:]
assert market_data.merge_candles(_old, _fresh) == _pm and market_data.merge_candles(_pm[:2000], _pm[2500:]) is None
_bar = handlers.Progress(None, 1, "MARKET ANALYSIS")
_bar.set(3, 12, "LOADING EURUSD")
assert "███▒▒▒▒▒▒▒▒▒" in _bar.text() and "25%" in _bar.text() and "LOADING EURUSD" in _bar.text()

# --- checker with NON MTG / MTG 1 / MTG 2
_now = datetime(2026, 12, 21, 22, 30, tzinfo=tz)
_rows = [{"time": datetime(2026, 12, 21, 22, m, tzinfo=tz), "colour": c}
         for m, c in ((0, "red"), (1, "red"), (2, "green"), (3, "doji"), (4, "green"))]
_sig = {"pair": "EURUSD", "time": "22:00", "prediction": "CALL"}
_chk = lambda sig, mtg: checker.evaluate_checker_signal(sig, _rows, _now, mtg)
assert _chk(_sig, 0)["label"] == "LOSS"
assert _chk(_sig, 1)["label"] == "LOSS"            # 22:00 red, 22:01 red
assert _chk(_sig, 2)["label"] == "MTG 2 WIN" and _chk(_sig, 2)["status"] == "MTG WIN"
assert _chk(dict(_sig, time="22:01"), 1)["label"] == "MTG 1 WIN"
assert _chk(dict(_sig, time="22:02"), 2)["label"] == "WIN"
assert _chk(dict(_sig, time="22:03"), 0)["label"] == "LOSS"       # doji = loss
assert _chk(dict(_sig, time="22:03"), 1)["label"] == "MTG 1 WIN"  # doji, then green
assert _chk(dict(_sig, time="22:04", prediction="PUT"), 1)["status"] == "NO DATA"  # MTG candle 22:05 missing
assert checker.evaluate_checker_signal(dict(_sig, time="22:04", prediction="PUT"), _rows,
                                       datetime(2026, 12, 21, 22, 5, 30, tzinfo=tz), 1)["status"] == "PENDING"
_msgs = handlers.checker_messages([_chk(_sig, 2), _chk(dict(_sig, time="22:02"), 2), _chk(dict(_sig, prediction="PUT", time="22:02"), 0)], 2)
_txt = plain(_msgs[0])
# result lines: emoji only (✅ win, ✅¹ / ✅² MTG win, ❌ loss, ⏳ pending) - no WIN / LOSS words, no channel line
assert "22:00 BUY ✅²\n" in _txt and "22:02 BUY ✅\n" in _txt and "22:02 SELL ❌\n" in _txt
assert "MODE : MTG 2" in _txt and "ACCURACY : 67%" in _txt and "CHANNEL" not in _txt
assert " WIN" not in _txt and "LOSS" not in _txt
assert "22:01 BUY ✅¹" in plain(handlers.checker_messages([_chk(dict(_sig, time="22:01"), 1)], 1, "TODAY (2026-12-21)")[0])
_pend = checker.evaluate_checker_signal(dict(_sig, time="22:04", prediction="PUT"), _rows,
                                        datetime(2026, 12, 21, 22, 5, 30, tzinfo=tz), 1)
assert "22:04 SELL ⏳" in plain(handlers.checker_messages([_pend], 1)[0])
# TODAY / YESTERDAY: the chosen date is the one that is checked
_two = [{"time": datetime(2026, 12, 20, 22, 0, tzinfo=tz), "colour": "green"},
        {"time": datetime(2026, 12, 21, 22, 0, tzinfo=tz), "colour": "red"}]
_day = lambda d: checker.evaluate_checker_signal(_sig, _two, _now, 0, day=d)["status"]
assert _day(_now.date()) == "LOSS" and _day(_now.date() - timedelta(days=1)) == "WIN"
print("MTG future + live + checker tests passed.")

# --- full button flow with a fake Telegram: verify -> menu, future (time -> market -> MTG), checker (MTG -> list)
class _Query:
    def __init__(self, data, uid=9):
        self.data, self.from_user = data, SimpleNamespace(id=uid, first_name="Saif")
        self.message = SimpleNamespace(chat=SimpleNamespace(id=uid))
        self.answers, self.edits = [], []

    async def answer(self, text=None, **kw):
        self.answers.append(text)

    async def edit_message_text(self, text, **kw):
        self.edits.append((text, kw.get("reply_markup")))

    async def edit_message_reply_markup(self, reply_markup=None, **kw):
        self.markups = getattr(self, "markups", []) + [reply_markup]


class _Msg:
    def __init__(self, text, uid=9):
        self.text, self.chat, self.replies = text, SimpleNamespace(id=uid), []

    async def reply_text(self, text, **kw):
        self.replies.append((text, kw.get("reply_markup")))


async def _flow_tests():
    _ascii = lambda t: plain(t).translate(str.maketrans(signals._BOLD, signals._PLAIN))
    bot = _Bot({"@Extreme_mod": "member", "@TRADING_BY_SAIF": "left"})
    ctx = _ctx(bot)
    press = lambda data: SimpleNamespace(callback_query=_Query(data))
    say = lambda text: SimpleNamespace(message=_Msg(text), effective_user=SimpleNamespace(id=9, first_name="Saif"),
                                       effective_chat=SimpleNamespace(id=9))
    # /start before joining -> join message only, no menu
    u = say("/start")
    await handlers.start(u, ctx)
    assert not u.message.replies and "JOIN REQUIRED" in _ascii(bot.sent[-1][1])
    # VERIFY while channel 2 is not joined -> alert, still the join buttons
    u = press("join:verify")
    await handlers.callback_router(u, ctx)
    assert "CHANNEL 2" in u.callback_query.answers[0] and "CHANNEL 1" not in u.callback_query.answers[0]
    assert u.callback_query.edits[-1][1].inline_keyboard[-1][0].callback_data == "join:verify"
    # a menu button pressed without joining is blocked too
    u = press("fm:otc")
    await handlers.callback_router(u, ctx)
    assert not u.callback_query.edits and "JOIN REQUIRED" in _ascii(bot.sent[-1][1])
    # joins channel 2 -> VERIFY opens the main menu
    bot.members["@TRADING_BY_SAIF"] = "member"
    u = press("join:verify")
    await handlers.callback_router(u, ctx)
    text, markup = u.callback_query.edits[-1]
    assert "WELCOME" in _ascii(text) and markup.inline_keyboard[0][0].callback_data == "go:live"
    # future: start time -> end time -> market -> MTG -> list
    await handlers.callback_router(press("go:future"), ctx)
    await handlers.text_router(say("10:00"), ctx)
    u = say("12:30")
    await handlers.text_router(u, ctx)
    assert u.message.replies[-1][1].inline_keyboard[0][0].callback_data == "fm:otc"
    u = press("fm:otc")
    await handlers.callback_router(u, ctx)
    assert [r[0].callback_data for r in u.callback_query.edits[-1][1].inline_keyboard[:3]] == ["fg:0", "fg:1", "fg:2"]
    seen = []

    async def fake_generate(context, chat_id, start_hm, end_hm, mode, mtg=0, pairs=None, uid=None):
        seen.append((start_hm, end_hm, mode, mtg) + ((tuple(pairs),) if pairs else ()))

    real_generate, handlers.generate_future_list = handlers.generate_future_list, fake_generate
    await handlers.callback_router(press("fg:2"), ctx)
    handlers.generate_future_list = real_generate
    assert seen == [("10:00", "12:30", "otc", 2)] and handlers._state(ctx, 9) == {}
    # future with SELECT PAIRS: tick two pairs, untick one, DONE -> MTG -> only that pair is used
    await handlers.callback_router(press("go:future"), ctx)
    await handlers.text_router(say("10:00"), ctx)
    await handlers.text_router(say("12:30"), ctx)
    u = press("fm:custom")
    await handlers.callback_router(u, ctx)
    assert u.callback_query.edits[-1][1].inline_keyboard[-2][0].callback_data == "fq:done"
    _i = markets.PAIRS.index("EURUSD"), markets.PAIRS.index("USDBDT_otc")
    for d in (f"fq:{_i[0]}", f"fq:{_i[1]}", f"fq:{_i[0]}"):
        await handlers.callback_router(press(d), ctx)
    u = press("fq:done")
    await handlers.callback_router(u, ctx)
    assert "USDBDT-OTC" in u.callback_query.edits[-1][0] and "EURUSD" not in u.callback_query.edits[-1][0]
    handlers.generate_future_list = fake_generate
    await handlers.callback_router(press("fg:1"), ctx)
    handlers.generate_future_list = real_generate
    assert seen[-1] == ("10:00", "12:30", "custom", 1, ("USDBDT_otc",))
    # checker: MTG mode first, then the list is settled with that mode
    await handlers.callback_router(press("go:checker"), ctx)
    await handlers.callback_router(press("cg:1"), ctx)
    assert handlers._state(ctx, 9) == {"flow": "checker_day", "mtg": 1}
    u = press("cd:0")
    await handlers.callback_router(u, ctx)
    assert handlers._state(ctx, 9) == {"flow": "checker", "mtg": 1, "day": 0} and "DATE : TODAY" in u.callback_query.edits[-1][0]
    _n = datetime.now(tz).replace(second=0, microsecond=0)

    class _Client:
        async def checker_rows(self, pair, count=3000):
            return [{"time": _n - timedelta(minutes=10), "colour": "red"}, {"time": _n - timedelta(minutes=9), "colour": "green"}]

    ctx.application.bot_data["market_client"] = _Client()
    u = say(f"M1 EURUSD  {(_n - timedelta(minutes=10)).strftime('%H:%M')} BUY")
    await handlers.text_router(u, ctx)
    out = plain(u.message.replies[-1][0])
    assert "BUY ✅¹\n" in out and "MODE : MTG 1" in out and "ACCURACY : 100%" in out and "DATE : TODAY" in out
    assert store.used(9, "checks") == 1

    # --- plans: free 10 live / 7 future, Starter 15$, Plus 30$, Infinity 60$
    plans = {p["key"]: p for p in store.list_plans()}
    assert (plans["free"]["live"], plans["free"]["future"]) == (10, 7)
    assert [plans[k]["price"] for k in ("starter", "plus", "infinity")] == [15, 30, 60]
    assert store.remaining(9, "future") == 7 and store.remaining(9, "live") == 10
    store.add_usage(9, "future", 7)
    assert store.remaining(9, "future") == 0
    n_sent = len(bot.sent)
    await handlers.callback_router(press("go:future"), ctx)          # limit used up -> blocked, plans offered
    assert "DAILY LIMIT REACHED" in bot.sent[-1][1] and len(bot.sent) == n_sent + 1 and handlers._state(ctx, 9) == {}
    # buy: no gateway yet -> told to contact support
    u = press("pl:buy:plus")
    await handlers.callback_router(u, ctx)
    assert "NO PAYMENT METHOD" in u.callback_query.edits[-1][0]
    # admin (uid 77) adds a gateway and changes the free plan
    object.__setattr__(config.settings, "admin_ids", frozenset({77}))
    apress = lambda data: SimpleNamespace(callback_query=_Query(data, 77))
    asay = lambda text: SimpleNamespace(message=_Msg(text, 77), effective_user=SimpleNamespace(id=77, first_name="Admin"),
                                        effective_chat=SimpleNamespace(id=77))
    u = press("ad:plans")                                              # a normal user cannot open admin screens
    await handlers.callback_router(u, ctx)
    assert not u.callback_query.edits
    await handlers.callback_router(apress("ad:gwadd"), ctx)
    await handlers.text_router(asay("bKash | 01700000000 | Send Money"), ctx)
    gw = store.list_gateways()[0]
    assert (gw["name"], gw["number"], gw["info"]) == ("bKash", "01700000000", "Send Money")
    await handlers.callback_router(apress("ad:set:free:checks"), ctx)
    await handlers.text_router(asay("3"), ctx)
    assert store.get_plan("free")["checks"] == 3 and store.remaining(9, "checks") == 2
    assert store.remaining(77, "live") is None                         # admins have no limit
    # user buys PLUS: gateway -> number shown -> TRX ID -> order goes to the admin
    u = press("pl:buy:plus")
    await handlers.callback_router(u, ctx)
    assert u.callback_query.edits[-1][1].inline_keyboard[0][0].callback_data == f"pl:gw:plus:{gw['id']}"
    u = press(f"pl:gw:plus:{gw['id']}")
    await handlers.callback_router(u, ctx)
    assert "01700000000" in u.callback_query.edits[-1][0] and "30$" in u.callback_query.edits[-1][0]
    u = say("TRX123ABC")
    await handlers.text_router(u, ctx)
    order = store.pending_orders()[0]
    assert order["trx"] == "TRX123ABC" and order["plan"] == "plus" and order["amount"] == 30
    assert bot.sent[-1][0] == 77 and "TRX123ABC" in bot.sent[-1][1]
    assert store.user_plan(9)[0]["key"] == "free"                      # not active before approval
    u = press(f"od:ok:{order['id']}")                                  # a normal user cannot approve
    await handlers.callback_router(u, ctx)
    assert store.user_plan(9)[0]["key"] == "free"
    await handlers.callback_router(apress(f"od:ok:{order['id']}"), ctx)
    plan, until = store.user_plan(9)
    assert plan["key"] == "plus" and until > datetime.now(tz) + timedelta(days=29)
    assert bot.sent[-1][0] == 9 and "PLAN ACTIVATED" in _ascii(bot.sent[-1][1])
    assert store.decide_order(order["id"], True) is None               # an order is decided only once
    assert store.remaining(9, "future") == plans["plus"]["future"] - 7
    assert store.create_order(9, "starter", gw, "trx123abc") is None   # the same TRX ID cannot be reused

asyncio.run(_flow_tests())
print("Button flow tests passed.")


# --- health page for hosts that need an open port (Render Web Service)
import urllib.request
from trader_saif import app as _app
os.environ.pop("PORT", None)
assert _app.start_health_server() is None
_srv = _app.start_health_server(0)
_resp = urllib.request.urlopen(f"http://127.0.0.1:{_srv.server_address[1]}/", timeout=5)
assert _resp.status == 200 and b"running" in _resp.read()
_head = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{_srv.server_address[1]}/", method="HEAD"), timeout=5)
assert _head.status == 200
_srv.shutdown()
print("Health page tests passed.")
