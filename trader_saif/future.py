"""Strict Future Signal engine: deep back-test of every market, only the few time slots that pass survive.

A future candle cannot be analysed with live indicators (it does not exist yet), so the only thing that
can be tested honestly is whether a market has a repeating bias at a given minute of the hour.
For every market (payout >= MIN_PAYOUT) up to 3000 candles are split into an OLDER part (training)
and a NEWER part (validation). A minute-of-hour slot becomes a signal only when
  * it has enough history,
  * it won often enough in BOTH parts (so it is not a one-off),
  * it beats pure chance by a clear statistical margin (z-score),
  * its candles are real candles (not flat / market closed),
  * it does not trade against the current EMA 50 / EMA 200 trend,
  * its newest 20% of candles still win at least as often as pure chance (the bias has not faded).

MTG aware: the back-test settles every past trade exactly like the chosen mode does.
  NON MTG -> the entry candle must win.
  MTG 1   -> the entry candle or the next candle must win.
  MTG 2   -> the entry candle or one of the next two candles must win.
Because an MTG trade wins far more often by pure chance (75% / 87.5%), the bar it has to clear rises
with it. Everything else is thrown away, so a time window may contain only a few signals - or none.
"""
from datetime import timedelta

from .config import settings


def _ema(values, period):
    alpha = 2 / (period + 1)
    value = values[0]
    for x in values[1:]:
        value = alpha * x + (1 - alpha) * value
    return value


def _mtg(mtg) -> int:
    return max(0, min(2, int(mtg or 0)))


def chance_rate(mtg: int = 0) -> float:
    """Win rate of a coin flip in this mode: 50% / 75% / 87.5%."""
    return 1 - 0.5 ** (_mtg(mtg) + 1)


def required_rate(mtg: int = 0, min_rate: float | None = None) -> float:
    """MIN_WINRATE (80%) is the bar. An MTG trade already wins 75% / 87.5% by pure chance, so there the
    bar is never lower than a quarter of the way from chance to 100% (81.25% / 90.6%)."""
    base = settings.min_winrate / 100 if min_rate is None else min_rate
    chance = chance_rate(mtg)
    return base if not _mtg(mtg) else max(base, chance + (1 - chance) * 0.25)


def active_candles(candles: list[dict]) -> list[dict]:
    """Drop flat candles (market closed / no ticks) and candles without a time."""
    return [c for c in candles if c.get("time") is not None and c["high"] > c["low"]]


def _trend(candles: list[dict]) -> int:
    closes = [c["close"] for c in candles[-400:]]
    if len(closes) < 200:
        return 0
    fast, slow = _ema(closes, 50), _ema(closes, 200)
    return 1 if fast > slow else -1 if fast < slow else 0


def _minute(dt):
    return dt.replace(second=0, microsecond=0)


def slot_stats(candles: list[dict], mtg: int = 0, lookup: dict | None = None) -> dict:
    """minute-of-hour -> [call_wins, put_wins, samples], settled with the MTG mode.

    A doji is a loss for both sides. A sample whose MTG candles are missing is skipped.
    """
    steps = _mtg(mtg) + 1
    if lookup is None:
        lookup = {_minute(c["time"]): c for c in candles}
    out = {}
    for c in candles:
        base = _minute(c["time"])
        chain = [lookup.get(base + timedelta(minutes=i)) for i in range(steps)]
        if any(x is None for x in chain):
            continue
        cell = out.setdefault(base.astimezone(settings.tz).minute, [0, 0, 0])
        cell[2] += 1
        cell[0] += any(x["close"] > x["open"] for x in chain)
        cell[1] += any(x["close"] < x["open"] for x in chain)
    return out


def strong_slots(candles: list[dict], min_rate: float | None = None, min_samples: int | None = None,
                 mtg: int = 0) -> dict:
    """slot -> {"direction", "rate", "samples"} for the slots that pass the strict two-part back-test."""
    need = required_rate(mtg, min_rate)
    chance = chance_rate(mtg)
    min_samples = settings.future_min_samples if min_samples is None else min_samples
    data = active_candles(candles)
    if len(data) < 600:
        return {}
    lookup = {_minute(c["time"]): c for c in data}
    cut = int(len(data) * 0.6)
    train, valid = slot_stats(data[:cut], mtg, lookup), slot_stats(data[cut:], mtg, lookup)
    trend = _trend(data)
    recent = slot_stats(data[int(len(data) * 0.8):], mtg, lookup)  # newest 20%
    picked = {}
    for slot in range(60):
        tc, tp, n_train = train.get(slot, (0, 0, 0))
        vc, vp, n_valid = valid.get(slot, (0, 0, 0))
        total = n_train + n_valid
        if total < min_samples or n_train < min_samples * 0.4 or n_valid < min_samples * 0.25:
            continue
        for direction, wt, wv in (("CALL", tc, vc), ("PUT", tp, vp)):
            r_train, r_valid = wt / n_train, wv / n_valid
            r_all = (wt + wv) / total
            if r_train < need or r_valid < need or r_all < need:
                continue
            # must beat a coin flip by a clear margin, not by luck of a small sample
            z = (r_all - chance) / (chance * (1 - chance) / total) ** 0.5
            if z < settings.future_min_zscore:
                continue
            if trend and (trend > 0) != (direction == "CALL"):
                continue  # never against the trend
            # the newest candles must still agree: a bias that has already faded is dropped
            rc, rp, n_recent = recent.get(slot, (0, 0, 0))
            if n_recent >= 5 and (rc if direction == "CALL" else rp) / n_recent < chance:
                continue
            best = picked.get(slot)
            hit = {"direction": direction, "rate": min(r_train, r_valid, r_all), "samples": total, "z": z}
            if best is None or hit["z"] > best["z"]:
                picked[slot] = hit
    return picked


def pick_future_signals(pair_candles: dict, start, end, gap_minutes: int | None = None, limit: int = 20,
                        mtg: int = 0, on_pair=None):
    """pair_candles: pair -> candles (oldest first). start / end: aware datetimes (inclusive window).

    Returns (entries, stats). entries: (pair, datetime, "BUY" | "SELL", rate) sorted by time,
    at most one signal per minute and at least `gap_minutes` apart (never closer than the MTG steps
    need), strongest back-test first.
    """
    mtg = _mtg(mtg)
    gap = max(settings.future_gap_minutes if gap_minutes is None else gap_minutes, mtg + 1)
    stats = {"markets": 0, "payout_ok": 0, "candles": 0, "passed": 0}
    candidates = []
    for pair, candles in pair_candles.items():
        if on_pair:
            on_pair(pair)  # progress bar
        if not candles:
            continue
        stats["markets"] += 1
        payout = candles[-1].get("payout")
        if payout is None or payout < settings.min_payout:
            continue
        stats["payout_ok"] += 1
        stats["candles"] += len(candles)
        slots = strong_slots(candles, mtg=mtg)
        stats["passed"] += len(slots)
        cur = start
        while cur <= end:
            hit = slots.get(cur.astimezone(settings.tz).minute)
            if hit:
                candidates.append((hit["z"], hit["rate"], pair, cur, hit["direction"]))
            cur += timedelta(minutes=1)
    candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
    chosen = []
    for _, rate, pair, when, direction in candidates:
        if len(chosen) >= limit:
            break
        if any(abs((when - other[1]).total_seconds()) < gap * 60 for other in chosen):
            continue
        chosen.append((pair, when, "BUY" if direction == "CALL" else "SELL", rate))
    chosen.sort(key=lambda x: x[1])
    return chosen, stats
