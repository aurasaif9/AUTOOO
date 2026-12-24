"""Parse pasted signal lists and settle them against checker rows (time + colour)."""
import re
from datetime import datetime, timedelta

from .config import settings
from .markets import PAIRS, normalize_pair
from .signals import settle

PAIR_PATTERN = re.compile(
    r"(?<![A-Z0-9])(" + "|".join(map(re.escape, sorted(PAIRS, key=len, reverse=True))) + r")(?![A-Z0-9_])", re.I)
TIME_PATTERN = re.compile(r"(?<!\d)(\d{1,2}:\d{2}(?::\d{2})?)(?:\s*(AM|PM))?(?!\d)", re.I)
DIR_PATTERN = re.compile(r"\b(CALL|PUT|BUY|SELL|UP|DOWN)\b", re.I)


def _clock(match):
    raw, suffix = match.group(1), (match.group(2) or "").upper()
    secs = raw.count(":") == 2
    fmt = ("%I:%M:%S %p" if secs else "%I:%M %p") if suffix else ("%H:%M:%S" if secs else "%H:%M")
    try:
        return datetime.strptime(raw + (" " + suffix if suffix else ""), fmt).time()
    except ValueError:
        return None


def parse_signals(text: str) -> list[dict]:
    """Accepts `12:34 EURUSD CALL`, `M1 USDBDT-OTC  13:55 BUY` and labelled block styles."""
    text = re.sub(r"[-\s]OTC\b", "_otc", text, flags=re.I)
    parsed = []
    empty = lambda: {"pair": None, "time": None, "prediction": None}
    pending = empty()
    for line in text.splitlines() + [""]:
        if not line.strip():
            pending = empty()
            continue
        pairs = [normalize_pair(m.group(1)) for m in PAIR_PATTERN.finditer(line)]
        times = [t for t in (_clock(m) for m in TIME_PATTERN.finditer(line)) if t]
        dirs = ["CALL" if m.group(1).upper() in ("CALL", "BUY", "UP") else "PUT" for m in DIR_PATTERN.finditer(line)]
        if pairs and dirs:
            tm = times[0].strftime("%H:%M") if times else None
            parsed.append({"pair": pairs[0], "prediction": dirs[0], "time": tm})
            pending = empty()
            continue
        if pairs:
            pending["pair"] = pairs[0]
        if times:
            pending["time"] = times[0].strftime("%H:%M")
        if dirs:
            pending["prediction"] = dirs[0]
        if pending["pair"] and pending["prediction"]:
            parsed.append(pending)
            pending = empty()
    seen, unique = set(), []
    for item in parsed:
        key = (item["pair"], item["time"], item["prediction"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def evaluate_checker_signal(signal: dict, rows: list[dict], now: datetime | None = None, mtg: int = 0,
                            day=None) -> dict:
    """Settle one signal with the chosen mode. Never guesses: a missing row is PENDING / NO DATA.

    NON MTG -> only the entry candle. MTG 1 -> entry candle, then the next one after a loss.
    MTG 2 -> up to two extra candles. Result keys: status (WIN / MTG WIN / LOSS / PENDING / NO DATA)
    and label (WIN / MTG 1 WIN / MTG 2 WIN / LOSS ...).
    `day` (a date, UTC+6): the date the list belongs to. Without it the nearest matching time is used.
    """
    def out(status, label=None):
        return {**signal, "status": status, "label": label or status}

    if not signal.get("time"):
        return out("NO DATA")
    tz = settings.tz
    now = now or datetime.now(tz)
    try:
        clock = datetime.strptime(signal["time"], "%H:%M").time()
    except (ValueError, TypeError):
        return out("NO DATA")
    target = datetime.combine(day or now.date(), clock, tzinfo=tz)
    if day is not None:
        pass  # TODAY / YESTERDAY chosen by the user: that exact date is checked
    elif target - now > timedelta(hours=12):
        target -= timedelta(days=1)
    elif now - target > timedelta(hours=12):
        target += timedelta(days=1)
    by_minute = {}
    for r in rows:
        if r.get("time"):
            by_minute.setdefault(r["time"].astimezone(tz).replace(second=0, microsecond=0), r)
    outcomes = []
    for step in range(max(0, min(2, int(mtg or 0))) + 1):
        minute = target + timedelta(minutes=step)
        row = by_minute.get(minute)
        if row is None or now < minute + timedelta(minutes=1):
            return out("PENDING" if now < minute + timedelta(minutes=2) else "NO DATA")
        colour = row.get("colour", "")
        if colour in ("green", "bullish", "up"):
            actual = "CALL"
        elif colour in ("red", "bearish", "down"):
            actual = "PUT"
        elif colour in ("doji", "gray", "grey", "neutral"):
            actual = None  # a doji is a loss for both sides
        else:
            return out("NO DATA")
        outcomes.append("WIN" if actual == signal["prediction"] else "LOSS")
        settled = settle(outcomes, mtg)
        if settled:
            return out(settled["status"], settled["label"])
    return out("NO DATA")
