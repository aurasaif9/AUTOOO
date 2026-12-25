"""Live strategy engine: every indicator / candle-pattern strategy is proven on the market's own history.

For one market (up to 3000 M1 candles) each strategy below is replayed over the whole history and every
past trade is settled exactly like the chosen mode (NON MTG / MTG 1 / MTG 2). A strategy may give a live
signal only when
  * it is firing on the newest closed candle,
  * it has enough past trades on THIS market,
  * its win rate is at least MIN_WINRATE (80%) in the OLDER part AND in the NEWER part of the history,
  * no other proven strategy says the opposite direction right now.
Nothing can remove losses: a back-test describes the past, not the next candle. When no strategy passes,
no signal is sent.
"""
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .config import settings
from .future import chance_rate, required_rate

MIN_HISTORY = 600

LABELS = {
    "streak3": "3-CANDLE REVERSAL", "streak4": "4-CANDLE REVERSAL", "streak5": "5-CANDLE REVERSAL",
    "momentum": "MOMENTUM", "momentum2": "DOUBLE MOMENTUM", "soldiers": "THREE SOLDIERS / CROWS",
    "rsi7": "RSI 7 REVERSAL", "rsi14": "RSI 14 REVERSAL", "rsi_extreme": "RSI EXTREME",
    "bb_close": "BOLLINGER REVERSAL", "bb_touch": "BOLLINGER TOUCH", "bb_rsi": "BOLLINGER + RSI",
    "stoch": "STOCHASTIC REVERSAL", "stoch_cross": "STOCHASTIC CROSS", "cci": "CCI REVERSAL",
    "ema_pullback": "EMA TREND PULLBACK", "ema_trend": "EMA TREND FOLLOW", "ema_cross": "EMA 9/21 CROSS",
    "macd": "MACD FLIP", "engulfing": "ENGULFING", "pin_bar": "PIN BAR", "inside_break": "INSIDE BAR BREAK",
    "big_reverse": "BIG CANDLE REVERSAL", "big_follow": "BIG CANDLE FOLLOW",
    "sr_bounce": "SUPPORT / RESISTANCE", "sr_pin": "S/R REJECTION", "trend_rsi": "TREND + RSI DIP",
}


def _ema(x, period):
    alpha = 2 / (period + 1)
    out = np.empty_like(x)
    value = out[0] = x[0]
    for i in range(1, len(x)):
        value = alpha * x[i] + (1 - alpha) * value
        out[i] = value
    return out


def _roll(x, period, func):
    out = np.full(len(x), np.nan)
    if len(x) >= period:
        out[period - 1:] = func(sliding_window_view(x, period), axis=1)
    return out


def _rsi(c, period):
    d = np.diff(c, prepend=c[0])
    gain, loss = _roll(np.where(d > 0, d, 0.0), period, np.sum), _roll(np.where(d < 0, -d, 0.0), period, np.sum)
    total = gain + loss
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(total > 0, 100 * gain / np.where(total > 0, total, 1), 50.0)


def build(o, h, l, c) -> dict:
    """name -> array: +1 = CALL the NEXT candle, -1 = PUT the next candle, 0 = no setup."""
    col = np.sign(c - o)
    body, rng = np.abs(c - o), h - l
    up, lo = h - np.maximum(o, c), np.minimum(o, c) - l
    p1, p2, p3, p4 = (np.roll(col, k) for k in (1, 2, 3, 4))
    po, pc, ph, pl, pbody = np.roll(o, 1), np.roll(c, 1), np.roll(h, 1), np.roll(l, 1), np.roll(body, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        atr = _roll(rng, 14, np.mean)
        e9, e21, e50 = _ema(c, 9), _ema(c, 21), _ema(c, 50)
        r7, r14 = _rsi(c, 7), _rsi(c, 14)
        ma, sd = _roll(c, 20, np.mean), _roll(c, 20, np.std)
        ub, lb = ma + 2 * sd, ma - 2 * sd
        hh, ll = _roll(h, 14, np.max), _roll(l, 14, np.min)
        k = 100 * (c - ll) / np.where(hh > ll, hh - ll, 1)
        d = _roll(k, 3, np.mean)
        tp = (h + l + c) / 3
        tp_ma = _roll(tp, 20, np.mean)
        dev = _roll(np.abs(tp - tp_ma), 20, np.mean)
        cci = (tp - tp_ma) / np.where(dev > 0, 0.015 * dev, 1)
        h20, l20 = _roll(h, 20, np.max), _roll(l, 20, np.min)
        macd = _ema(c, 12) - _ema(c, 26)
        hist = macd - _ema(macd, 9)
        phist, pk, pd = np.roll(hist, 1), np.roll(k, 1), np.roll(d, 1)
        up_trend, down_trend = (e9 > e21) & (e21 > e50), (e9 < e21) & (e21 < e50)
        inside = (ph <= np.roll(h, 2)) & (pl >= np.roll(l, 2))
        rules = {
            "streak3": ((col < 0) & (p1 < 0) & (p2 < 0), (col > 0) & (p1 > 0) & (p2 > 0)),
            "streak4": ((col < 0) & (p1 < 0) & (p2 < 0) & (p3 < 0), (col > 0) & (p1 > 0) & (p2 > 0) & (p3 > 0)),
            "streak5": ((col < 0) & (p1 < 0) & (p2 < 0) & (p3 < 0) & (p4 < 0),
                        (col > 0) & (p1 > 0) & (p2 > 0) & (p3 > 0) & (p4 > 0)),
            "momentum": (col > 0, col < 0),
            "momentum2": ((col > 0) & (p1 > 0), (col < 0) & (p1 < 0)),
            "soldiers": ((col > 0) & (p1 > 0) & (p2 > 0) & (body > pbody), (col < 0) & (p1 < 0) & (p2 < 0) & (body > pbody)),
            "rsi7": (r7 < 20, r7 > 80),
            "rsi14": (r14 < 30, r14 > 70),
            "rsi_extreme": (r7 < 10, r7 > 90),
            "bb_close": (c < lb, c > ub),
            "bb_touch": ((l < lb) & (c > lb), (h > ub) & (c < ub)),
            "bb_rsi": ((c < lb) & (r7 < 25), (c > ub) & (r7 > 75)),
            "stoch": (k < 10, k > 90),
            "stoch_cross": ((k > d) & (pk <= pd) & (k < 25), (k < d) & (pk >= pd) & (k > 75)),
            "cci": (cci < -150, cci > 150),
            "ema_pullback": (up_trend & (col < 0) & (l <= e9), down_trend & (col > 0) & (h >= e9)),
            "ema_trend": (up_trend & (col > 0), down_trend & (col < 0)),
            "ema_cross": ((e9 > e21) & (np.roll(e9, 1) <= np.roll(e21, 1)), (e9 < e21) & (np.roll(e9, 1) >= np.roll(e21, 1))),
            "macd": ((hist > 0) & (phist <= 0), (hist < 0) & (phist >= 0)),
            "engulfing": ((col > 0) & (p1 < 0) & (c > po) & (o <= pc), (col < 0) & (p1 > 0) & (c < po) & (o >= pc)),
            "pin_bar": ((lo > 2 * body) & (lo > 2 * up) & (rng > 0.8 * atr), (up > 2 * body) & (up > 2 * lo) & (rng > 0.8 * atr)),
            "inside_break": (inside & (c > ph), inside & (c < pl)),
            "big_reverse": ((body > 2 * atr) & (col < 0), (body > 2 * atr) & (col > 0)),
            "big_follow": ((body > 2 * atr) & (col > 0), (body > 2 * atr) & (col < 0)),
            "sr_bounce": (l <= l20, h >= h20),
            "sr_pin": ((l <= l20) & (lo > body), (h >= h20) & (up > body)),
            "trend_rsi": (up_trend & (r7 < 30), down_trend & (r7 > 70)),
        }
    out = {}
    for name, (call, put) in rules.items():
        sig = np.where(call, 1, np.where(put, -1, 0)).astype(np.int8)
        sig[:60] = 0  # indicators are still warming up
        out[name] = sig
    return out


def is_quiet(candles: list[dict]) -> bool:
    """20%+ doji / flat candles in the last 20: the market is asleep and a doji is always a loss."""
    window = candles[-20:]
    return sum(1 for x in window if x["close"] == x["open"] or x["high"] <= x["low"]) >= 4


def evaluate(candles: list[dict], mtg: int = 0, min_rate: float | None = None, min_samples: int | None = None) -> dict:
    """-> {"setups": proven strategies firing on the newest candle (best first), "tested": strategies replayed,
           "proven": strategies that passed on this market at all, "trades": back-test trades settled}."""
    mtg = max(0, min(2, int(mtg or 0)))
    out = {"setups": [], "tested": 0, "proven": 0, "trades": 0}
    candles = [x for x in candles if x.get("time") is not None]
    n = len(candles)
    if n < MIN_HISTORY:
        return out
    need = required_rate(mtg, min_rate)
    min_samples = settings.live_min_samples if min_samples is None else min_samples
    o, h, l, c = (np.array([x[key] for x in candles], dtype=float) for key in ("open", "high", "low", "close"))
    col = np.sign(c - o)
    call_win, put_win = np.zeros(n, bool), np.zeros(n, bool)
    for step in range(1, mtg + 2):  # the entry candle, then the MTG candles
        call_win[:n - step] |= col[step:] > 0
        put_win[:n - step] |= col[step:] < 0
    last_ok = n - mtg - 1  # signals from here on have no finished result yet
    cut = int(last_ok * 0.6)
    for name, sig in build(o, h, l, c).items():
        out["tested"] += 1
        fired = sig[:last_ok] != 0
        won = np.where(sig[:last_ok] > 0, call_win[:last_ok], put_win[:last_ok]) & fired
        n_old, n_new = int(fired[:cut].sum()), int(fired[cut:].sum())
        total = n_old + n_new
        out["trades"] += total
        if total < min_samples or n_old < min_samples * 0.4 or n_new < min_samples * 0.25:
            continue
        r_old, r_new = won[:cut].sum() / n_old, won[cut:].sum() / n_new
        if r_old < need or r_new < need:
            continue
        out["proven"] += 1
        if sig[-1]:
            out["setups"].append({"name": name, "label": LABELS.get(name, name.upper()),
                                  "direction": "CALL" if sig[-1] > 0 else "PUT",
                                  "rate": float(min(r_old, r_new)), "overall": float(won.sum() / total), "samples": total})
    out["setups"].sort(key=lambda s: (s["rate"], s["samples"]), reverse=True)
    return out


def best_setup(candles: list[dict], mtg: int = 0) -> tuple:
    """-> (signal dict or None, evaluation). The signal needs every proven strategy that fires to agree."""
    ev = evaluate(candles, mtg)
    setups = ev["setups"]
    if not setups or is_quiet(candles) or len({s["direction"] for s in setups}) > 1:
        return None, ev
    top = setups[0]
    return {
        "direction": top["direction"],
        "confidence": int(min(97, round(top["rate"] * 100))),
        "payout": candles[-1].get("payout"),
        "setup_score": len(setups),
        "bt_rate": top["overall"],
        "bt_total": top["samples"],
        "strategy": " + ".join(s["label"] for s in setups[:3]),
        "edge": top["rate"] - chance_rate(mtg),
    }, ev
