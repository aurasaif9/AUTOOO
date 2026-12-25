"""Analysis, MTG settlement logic and all message formats."""
import html
import re
import unicodedata
from datetime import timedelta

from .config import settings
from .markets import display_pair

MTG_LABELS = {0: "NON MTG", 1: "MTG 1", 2: "MTG 2"}
STEP_NAMES = ("MAIN", "MTG 1", "MTG 2")
MODE_LABELS = {"otc": "OTC MARKET", "real": "REAL MARKET", "mixed": "OTC/REAL MARKET",
               "custom": "SELECTED PAIRS"}
LINE = "━━━━━━━━━━━━━━━━━━"

# ---------- Bold serif font ----------
_PLAIN = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
_BOLD = ("".join(chr(0x1D400 + i) for i in range(26)) + "".join(chr(0x1D41A + i) for i in range(26))
         + "".join(chr(0x1D7CE + i) for i in range(10)))
_BOLD_TABLE = str.maketrans(_PLAIN, _BOLD)


def bold_serif(text: str) -> str:
    """ASCII letters/digits -> Mathematical Bold Serif (𝐓𝐑𝐀𝐃𝐄𝐑 𝐒𝐀𝐈𝐅)."""
    return str(text).translate(_BOLD_TABLE)


# ---------- Message styling: everything bold, body inside block quotes ----------
def title(text: str, left: str = "👑", right: str = "💎") -> str:
    return f"{left} <b>{bold_serif(text)}</b> {right}"


def quote(*lines: str) -> str:
    """Bold block quote. Lines must already be HTML-safe (may contain <code>)."""
    return "<blockquote><b>" + "\n".join(lines) + "</b></blockquote>"


def card(heading: str, *blocks, footer: str | None = None, left: str = "👑", right: str = "💎") -> str:
    """Heading + one block quote per block (a block is a line or a list of lines) + optional footer."""
    parts = [title(heading, left, right)]
    parts += [quote(*([b] if isinstance(b, str) else b)) for b in blocks if b]
    if footer:
        parts.append(f"⚡️ <b>{bold_serif(footer)}</b> ⚡️")
    return "\n".join(parts)


def note(*lines: str) -> str:
    """Small one-block message (errors, prompts, confirmations)."""
    return quote(*lines)


def normalize_channel(text: str):
    """Turn user input (also bold-serif styled, links, IDs) into a chat target, or None."""
    raw = unicodedata.normalize("NFKC", text or "").strip()
    raw = re.sub(r"^(https?://)?(t\.me|telegram\.me)/", "", raw, flags=re.I).strip().strip("/")
    if re.fullmatch(r"-?\d{5,}", raw):
        return int(raw)
    raw = raw.lstrip("@")
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", raw):
        return "@" + raw
    return None


# ---------- Analysis ----------
def _ema(values, period):
    alpha = 2 / (period + 1)
    value = values[0]
    for x in values[1:]:
        value = alpha * x + (1 - alpha) * value
    return value


def _rsi(closes, period: int = 14) -> float:
    seg = closes[-(period + 1):]
    gain = sum(max(y - x, 0) for x, y in zip(seg, seg[1:]))
    loss = sum(max(x - y, 0) for x, y in zip(seg, seg[1:]))
    return 50.0 if gain + loss == 0 else 100 * gain / (gain + loss)


def analyze(candles: list[dict]) -> dict:
    """Rule-based analysis of the newest candles.

    Votes: EMA 8/21 cross, 5-candle momentum, candle majority, support / resistance position,
    RSI 14 extremes and a rejection wick on the last candle. Markets that are asleep
    (many doji / flat candles - a doji is always a loss) are marked not eligible.
    """
    if len(candles) < 12:
        raise ValueError("At least 12 candles are required to calculate a signal.")
    closes = [x["close"] for x in candles]
    last = candles[-1]
    recent = candles[-6:]
    bullish = sum(1 for c in recent if c["close"] > c["open"])
    bearish = sum(1 for c in recent if c["close"] < c["open"])
    recent_high = max(x["high"] for x in candles[-20:])
    recent_low = min(x["low"] for x in candles[-20:])
    pos = (closes[-1] - recent_low) / max(recent_high - recent_low, 1e-9)
    rsi = _rsi(closes)
    body = abs(last["close"] - last["open"])
    upper = last["high"] - max(last["close"], last["open"])
    lower = min(last["close"], last["open"]) - last["low"]

    score = 1.0 if _ema(closes[-30:], 8) > _ema(closes[-50:], 21) else -1.0
    momentum = closes[-1] - closes[-5]
    score += 1 if momentum > 0 else -1 if momentum < 0 else 0
    score += 1 if bullish > bearish else -1 if bearish > bullish else 0
    score += 1 if pos <= 0.2 else -1 if pos >= 0.8 else 0
    score += 1 if rsi < 30 else -1 if rsi > 70 else 0
    if lower > 2 * body and lower > 1.5 * upper:
        score += 0.5  # buyers rejected the low
    elif upper > 2 * body and upper > 1.5 * lower:
        score -= 0.5  # sellers rejected the high

    window = candles[-20:]
    sleepy = sum(1 for c in window if c["close"] == c["open"] or c["high"] <= c["low"])
    quiet = sleepy >= 4  # 20%+ doji / flat candles: no real movement to trade
    confidence = int(min(92, max(50, 50 + abs(score) * 7 + abs(bullish - bearish) * 1.5)))
    direction = "CALL" if score > 0 else "PUT" if score < 0 else ("CALL" if momentum >= 0 else "PUT")
    return {
        "direction": direction,
        "confidence": confidence,
        "payout": last.get("payout"),
        "setup_score": abs(score),
        "rsi": round(rsi),
        "quiet": quiet,
        "eligible": confidence >= settings.min_confidence and abs(score) >= 1 and not quiet,
    }


def chance_rate(mtg_mode: int = 0) -> float:
    """Win rate of a coin flip in this mode: 50% / 75% / 87.5%."""
    return 1 - 0.5 ** (max(0, min(2, int(mtg_mode or 0))) + 1)


def backtest(candles: list[dict], lookback: int = 60, mtg_mode: int = 0) -> tuple[int, int]:
    """Walk-forward test: predict candle i from candles[:i], then settle it like the chosen mode
    (MAIN candle, then MTG 1 / MTG 2 candles after a loss). Returns (wins, trades)."""
    steps = max(0, min(2, int(mtg_mode or 0))) + 1
    wins = total = 0
    for i in range(max(30, len(candles) - lookback - steps + 1), len(candles) - steps + 1):
        try:
            direction = analyze(candles[:i])["direction"]
        except ValueError:
            continue
        total += 1
        wins += any(candle_outcome(direction, candles[i + k]) == "WIN" for k in range(steps))
    return wins, total


# ---------- Live signal timing ----------
def next_signal_times(now, send_second: int | None = None, prep: int | None = None):
    """When to scan, when to send and which minute the signal is for.

    The signal is sent at second `send_second` of the minute BEFORE the entry minute,
    so with 30 the user always gets it exactly 30 seconds before the entry candle opens.
    Scanning starts `prep` seconds earlier so the message is ready on time.
    Returns (scan_at, send_at, entry).
    """
    send_second = settings.scan_second if send_second is None else send_second
    prep = settings.scan_prep if prep is None else prep
    send_at = now.replace(second=0, microsecond=0) + timedelta(seconds=send_second)
    if now > send_at - timedelta(seconds=5):  # too late to prepare for this minute
        send_at += timedelta(minutes=1)
    entry = send_at.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return send_at - timedelta(seconds=prep), send_at, entry


def lead_seconds() -> int:
    return 60 - settings.scan_second


# ---------- Result / MTG logic ----------
def candle_outcome(direction: str, candle: dict) -> str:
    """WIN only if the candle closed in the predicted direction. A doji is not a win."""
    if direction == "CALL":
        return "WIN" if candle["close"] > candle["open"] else "LOSS"
    return "WIN" if candle["close"] < candle["open"] else "LOSS"


def settle(outcomes: list[str], mtg_mode: int) -> dict | None:
    """Decide the final result from per-candle outcomes (MAIN, MTG 1, MTG 2).

    Returns None while another candle still has to be checked.
    NON MTG -> 1 candle, MTG 1 -> up to 2 candles, MTG 2 -> up to 3 candles.
    """
    max_steps = max(0, min(2, int(mtg_mode))) + 1
    used = []
    for i, outcome in enumerate(outcomes[:max_steps]):
        used.append((STEP_NAMES[i], outcome))
        if outcome == "WIN":
            if i == 0:
                return {"status": "WIN", "label": "WIN", "steps": used}
            return {"status": "MTG WIN", "label": f"MTG {i} WIN", "steps": used}
    if len(used) >= max_steps:
        return {"status": "LOSS", "label": "LOSS", "steps": used}
    return None


_SUPER = {"1": "¹", "2": "²"}


def result_icon(status: str, label: str | None = None) -> str:
    """Emoji only: ✅ win, ✅¹ / ✅² win on MTG 1 / MTG 2, ❌ loss, ⏳ pending, ⚠️ no data."""
    if status == "WIN":
        return "✅"
    if status == "MTG WIN":
        step = next((ch for ch in (label or "") if ch in _SUPER), "1")
        return "✅" + _SUPER[step]
    if status == "LOSS":
        return "❌"
    return "⏳" if status == "PENDING" else "⚠️"


# ---------- Live Session formats (HTML, bold + block quotes) ----------
BRAND_FOOTER = "POWERED BY TRADER SAIF"


def _dir_line(direction: str) -> str:
    return "🟢 DIRECTION : CALL (BUY) ⬆️" if direction == "CALL" else "🔴 DIRECTION : PUT (SELL) ⬇️"


def _payout(value) -> str:
    return f"{float(value):.0f}%" if value is not None else "N/A"


def format_prediction(channel: str, pair: str, mode: str, result: dict, entry_hm: str, mtg_mode: int) -> str:
    return card(
        "TRADER SAIF LIVE SIGNAL",
        [
            f"📊 MARKET : <code>{display_pair(pair)}</code>",
            "⌛️ TIMEFRAME : M1",
            f"🎯 ENTRY TIME : <code>{entry_hm}</code> (UTC+6)",
        ],
        [
            _dir_line(result["direction"]),
            f"📈 CONFIDENCE : {result['confidence']}%",
            f"💰 PAYOUT : {_payout(result.get('payout'))}",
            f"🫯 MODE : {MTG_LABELS.get(int(mtg_mode), 'NON MTG')}",
        ]
          + ([f"🧪 BACK-TEST : {result['bt_rate'] * 100:.0f}% ({result['bt_total']} TRADES)"]
             if result.get("bt_total") else []),
    ) + "\n⚡️ <b>THIS SIGNAL PROVIDED BY TRADER SAIF BOT</b> ⚡️"


def format_result(channel: str, pair: str, direction: str, entry_hm: str, mtg_mode: int, settled: dict) -> str:
    status = settled["status"]
    head = {"WIN": "✅ WIN ✅", "MTG WIN": f"✅ {settled['label']} ✅", "LOSS": "❌ LOSS ❌"}[status]
    steps = [f"{'✅' if o == 'WIN' else '❌'} {name} : {o}" for name, o in settled["steps"]]
    return card(
        "TRADER SAIF LIVE RESULT",
        [
            f"📊 MARKET : <code>{display_pair(pair)}</code>",
            f"🎯 ENTRY TIME : <code>{entry_hm}</code> (UTC+6)",
            _dir_line(direction),
            f"🫯 MODE : {MTG_LABELS.get(int(mtg_mode), 'NON MTG')}",
        ],
        ["🪜 STEPS :"] + steps,
        f"🏁 RESULT : {head}",
    ) + "\n⚡️ <b>THIS RESULT PROVIDED BY TRADER SAIF BOT</b> ⚡️"


# ---------- Live Session partial (all results of a period in one message) ----------
PARTIAL_LABELS = {0: "OFF", 10: "EVERY 10 MIN", 20: "EVERY 20 MIN", 30: "EVERY 30 MIN", 60: "EVERY 1 HOUR"}


def partial_counts(rows: list[dict]) -> dict:
    """rows: {"status": "WIN" | "MTG WIN" | "LOSS", ...}. A MTG WIN counts as a win in the accuracy."""
    total = len(rows)
    win = sum(r["status"] == "WIN" for r in rows)
    mtg = sum(r["status"] == "MTG WIN" for r in rows)
    loss = sum(r["status"] == "LOSS" for r in rows)
    return {"total": total, "win": win, "mtg_win": mtg, "loss": loss,
            "accuracy": round((win + mtg) * 100 / total) if total else 0}


def format_partial(channel: str, minutes: int, from_hm: str, to_hm: str, rows: list[dict], mtg_mode: int) -> str:
    """rows: {"pair", "time" (HH:MM), "direction", "status", "label"} in the order they were traded."""
    c = partial_counts(rows)
    lines = []
    for r in rows[-45:]:  # keep the message inside Telegram's size limit
        side = "BUY" if r["direction"] == "CALL" else "SELL"
        lines.append(f"{display_pair(r['pair'])}  {r['time']} {side} {result_icon(r['status'], r.get('label'))}")
    return card(
        "TRADER SAIF PARTIAL RESULT",
        [
            f"⏱ PARTIAL : {PARTIAL_LABELS.get(minutes, f'EVERY {minutes} MIN')}",
            f"🕒 TIME : <code>{from_hm}</code> - <code>{to_hm}</code> (UTC+6)",
            f"🫯 MODE : {MTG_LABELS.get(int(mtg_mode), 'NON MTG')}",
        ],
        lines,
        [
            f"📊 TOTAL SIGNALS : {c['total']}",
            f"✅ WIN : {c['win']}",
            f"♻️ MTG WIN : {c['mtg_win']}",
            f"❌ LOSS : {c['loss']}",
            f"🎯 ACCURACY : {c['accuracy']}%",
        ],
        left="📋", right="📋",
    ) + "\n⚡️ <b>THIS RESULT PROVIDED BY TRADER SAIF BOT</b> ⚡️"


# ---------- Future Signal Generator format (HTML, bold + block quotes) ----------
def format_future_signals(date_str: str, mode: str, entries: list[tuple[str, str, str]],
                          extra: list[str] | None = None, mtg_mode: int = 0) -> str:
    """entries: (pair, 'HH:MM', 'BUY'|'SELL'). date_str: YYYY-MM-DD.

    Signal lines stay plain `M1 PAIR  HH:MM SIDE`, so a copied list can be pasted into the Checker.
    """
    return card(
        "TRADER SAIF FUTURE SIGNAL",
        [
            f"🗓️ DATE : {date_str} (UTC+6)",
            f"🫯 MODE : {MODE_LABELS.get((mode or 'mixed').lower(), 'OTC/REAL MARKET')}",
            "⌛️ TIMEFRAME : M1",
            f"♻️ MTG : {MTG_LABELS.get(int(mtg_mode), 'NON MTG')}",
            "✅ BACK-TESTED ✔",
        ],
        [f"M1 {display_pair(pair)}  {hm} {side}" for pair, hm, side in entries],
        [f"📊 TOTAL SIGNALS : {len(entries)}"] + list(extra or []),
        footer=BRAND_FOOTER, left="⚡️", right="⚡️",
    )
