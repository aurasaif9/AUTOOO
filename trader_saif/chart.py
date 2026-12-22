"""Black terminal-style candlestick PNG charts (zones, trend lines, MA) for signals and results."""
from datetime import timedelta
from tempfile import NamedTemporaryFile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker  # noqa: F401
from matplotlib.patches import Rectangle

from .config import settings
from .market_data import minute_floor
from .markets import display_pair

MONO, SANS = "DejaVu Sans Mono", "DejaVu Sans"
UP, DOWN, BG = "#26e88f", "#7d0000", "#000000"
ZONE_RED, ZONE_GREEN = "#7a0000", "#045a00"
MA_GREEN, YELLOW, TEXT = "#22e04a", "#ffe600", "#e6e6e6"
WIN_GREEN, LOSS_RED = "#22e52a", "#ff2b2b"
VISIBLE = 48
WATERMARK = "TRADER SAIF"


def _trend(ax, points, n):
    """Thin white line through two swing points, extended to the right edge."""
    (x1, y1), (x2, y2) = points
    if x2 - x1 < 4:
        return
    slope = (y2 - y1) / (x2 - x1)
    xe = n + 3
    ax.plot([x1, xe], [y1, y1 + slope * (xe - x1)], color="#d0d0d0", linewidth=.7, zorder=2)


def _base(candles: list[dict], pair: str):
    data = candles[-VISIBLE:]
    n = len(data)
    fig = plt.figure(figsize=(16, 8), dpi=100)
    fig.patch.set_facecolor(BG)
    ax = fig.add_axes([0.005, 0.0, 0.93, 1.0])
    ax.set_facecolor(BG)

    low = min(c["low"] for c in data)
    high = max(c["high"] for c in data)
    rng = max(high - low, abs(high) * 0.00005, 1e-8)
    ax.set_ylim(low - rng * 0.16, high + rng * 0.14)
    ax.set_xlim(-0.6, n + 2.6)

    # resistance / support zones from the recent highs and lows
    highs = sorted(c["high"] for c in data)
    lows = sorted(c["low"] for c in data)
    band = rng * 0.075
    res_mid = highs[int(len(highs) * 0.82)]
    sup_mid = lows[int(len(lows) * 0.18)]
    if res_mid - sup_mid < band * 2.2:  # keep the two zones apart on a flat market
        res_mid, sup_mid = high - band * .8, low + band * .8
    ax.add_patch(Rectangle((-0.4, res_mid - band / 2), n + 0.3, band, facecolor=ZONE_RED, edgecolor="none", zorder=1))
    ax.add_patch(Rectangle((-0.4, sup_mid - band / 2), n + 0.3, band, facecolor=ZONE_GREEN, edgecolor="none", zorder=1))

    # trend lines: rising/falling support from two swing lows, resistance from two swing highs
    half = n // 2
    if half >= 4:
        lo1 = min(range(half), key=lambda i: data[i]["low"])
        lo2 = min(range(half, n), key=lambda i: data[i]["low"])
        _trend(ax, [(lo1, data[lo1]["low"]), (lo2, data[lo2]["low"])], n)
        hi1 = max(range(half), key=lambda i: data[i]["high"])
        hi2 = max(range(half, n), key=lambda i: data[i]["high"])
        _trend(ax, [(hi1, data[hi1]["high"]), (hi2, data[hi2]["high"])], n)

    # moving average (calculated on the full history so it is smooth from the first visible candle)
    closes = [c["close"] for c in candles]
    period = min(30, max(3, len(closes) // 3))
    ma = [sum(closes[max(0, i - period + 1): i + 1]) / len(closes[max(0, i - period + 1): i + 1])
          for i in range(len(closes))][-n:]
    ax.plot(range(n), ma, color=MA_GREEN, linewidth=1.6, zorder=3)

    for i, c in enumerate(data):
        color = UP if c["close"] >= c["open"] else DOWN
        ax.vlines(i, c["low"], c["high"], color=color, linewidth=1.5, zorder=4)
        bottom = min(c["open"], c["close"])
        height = max(abs(c["close"] - c["open"]), rng * 0.006)
        ax.add_patch(Rectangle((i - .31, bottom), .62, height, facecolor=color, edgecolor=color, zorder=5))

    # last price tag
    last = data[-1]["close"]
    ax.text(n - 0.2, last, f"{last:.5f}", color=MA_GREEN, fontsize=9.5, family=MONO, weight="bold", va="center",
            ha="left", zorder=9, bbox={"boxstyle": "square,pad=0.35", "facecolor": "#062b06", "edgecolor": MA_GREEN,
                                       "linewidth": .9})

    # axes: prices on the right behind a thin separator, times along the bottom
    ax.yaxis.tick_right()
    ax.tick_params(axis="y", colors=TEXT, labelsize=9.5, length=0, pad=6)
    ax.tick_params(axis="x", colors=TEXT, labelsize=9.5, length=0, pad=-22)
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(15))
    ax.yaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter("%.5f"))
    ticks = list(range(0, n, 4))
    ax.set_xticks(ticks)
    ax.set_xticklabels([data[i]["time"].astimezone(settings.tz).strftime("%H:%M") if data[i].get("time") else ""
                        for i in ticks])
    for label in ax.get_xticklabels() + ax.get_yticklabels():
        label.set_family(MONO)
        label.set_weight("bold")
    for name, spine in ax.spines.items():
        spine.set_visible(name == "right")
        spine.set_color("#5a5a5a")
        spine.set_linewidth(.8)

    ax.text(.006, .988, f"{display_pair(pair)},M1", transform=ax.transAxes, color="#ffffff", fontsize=10.5,
            family=MONO, weight="bold", va="top", zorder=9)
    ax.text(.5, .075, WATERMARK, transform=ax.transAxes, color="#4a4a4a", fontsize=15, family=SANS, weight="bold",
            ha="center", va="bottom", zorder=2)
    return fig, ax, data, rng


def _arrow(ax, x, candle, direction, rng):
    """Yellow entry arrow: above the candle pointing down for PUT, below pointing up for CALL."""
    if direction == "CALL":
        tip = candle["low"] - rng * .012
        tail = tip - rng * .05
    else:
        tip = candle["high"] + rng * .012
        tail = tip + rng * .05
    ax.annotate("", xy=(x, tip), xytext=(x, tail), zorder=10,
                arrowprops={"arrowstyle": "simple,head_width=1.3,head_length=0.9,tail_width=0.5", "color": YELLOW})


def _save(fig) -> str:
    tmp = NamedTemporaryFile(prefix="saif_", suffix=".png", delete=False)
    tmp.close()
    fig.savefig(tmp.name, facecolor=fig.get_facecolor())
    plt.close(fig)
    return tmp.name


def make_prediction_chart(candles: list[dict], pair: str, direction: str, entry_hm: str) -> str:
    """Signal layout: zones, trend lines, MA and a yellow arrow on the signal candle."""
    fig, ax, data, rng = _base(candles, pair)
    _arrow(ax, len(data) - 1, data[-1], direction, rng)
    return _save(fig)


def make_result_chart(candles: list[dict], pair: str, direction: str, entry_dt, steps: list[tuple[str, str]],
                      label: str) -> str:
    """Result layout: arrow on the entry candle, tick / cross on the deciding candle, result in the corner."""
    fig, ax, data, rng = _base(candles, pair)
    win = "WIN" in label.upper()
    index = {minute_floor(c["time"]): i for i, c in enumerate(data) if c.get("time")}
    start = minute_floor(entry_dt)
    first = index.get(start)
    if first is not None:
        _arrow(ax, first, data[first], direction, rng)
    last = index.get(start + timedelta(minutes=len(steps) - 1)) if steps else None
    if last is not None:
        c = data[last]
        # mark goes on the side the price moved to, away from the entry arrow when both sit on one candle
        below = direction != "CALL" or last != first
        y = c["low"] - rng * .045 if below else c["high"] + rng * .045
        ax.scatter([last], [y], s=330, color="#16a34a" if win else "#c81e1e", edgecolors="#ffffff", linewidths=1.6,
                   zorder=11)
        ax.text(last, y, "✓" if win else "✕", color="#ffffff", fontsize=13, family=SANS, weight="bold",
                ha="center", va="center", zorder=12)
    ax.text(.982, .985, label.upper(), transform=ax.transAxes, color=WIN_GREEN if win else LOSS_RED, fontsize=17,
            family=SANS, weight="bold", ha="right", va="top", zorder=12)
    return _save(fig)
