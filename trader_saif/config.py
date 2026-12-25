"""Runtime settings, read once from the environment / .env file."""
import os
from dataclasses import dataclass, field
from datetime import timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

_ROOT = Path(__file__).resolve().parent.parent


def _channels(raw: str) -> tuple:
    """`@name`, `name` or `https://t.me/name`, comma separated -> ('@name', ...)."""
    out = []
    for part in raw.replace(";", ",").split(","):
        name = part.strip()
        for prefix in ("https://t.me/", "http://t.me/", "t.me/"):
            if name.lower().startswith(prefix):
                name = name[len(prefix):]
        name = name.strip().strip("/").lstrip("@")
        if name:
            out.append("@" + name)
    return tuple(out)


def _ids(raw: str) -> frozenset:
    out = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.add(int(part))
    return frozenset(out)


@dataclass(frozen=True)
class Settings:
    token: str = os.getenv("BOT_TOKEN", "").strip()
    admin_ids: frozenset = field(default_factory=lambda: _ids(os.getenv("ADMIN_IDS", "")))
    candle_api_url: str = os.getenv("CANDLE_API_URL", "https://api.versionxtopup.shop/candel.php")
    checker_api_url: str = os.getenv("CHECKER_API_URL", "https://api.versionxtopup.shop/checker.php")
    api_reqid: str = os.getenv("API_REQID", "588228")
    api_timeout: float = float(os.getenv("API_TIMEOUT", "15"))
    timeframe: str = "M1"
    scan_candle_count: int = int(os.getenv("SCAN_CANDLE_COUNT", "150"))
    min_confidence: int = int(os.getenv("MIN_CONFIDENCE", "55"))
    min_payout: float = float(os.getenv("MIN_PAYOUT", "80"))
    utc_offset_hours: float = float(os.getenv("UTC_OFFSET_HOURS", "6"))
    # second of the minute at which the signal is SENT (30 = 30s before the entry minute)
    scan_second: int = min(50, max(0, int(os.getenv("SCAN_SECOND", "30"))))
    # seconds needed before SCAN_SECOND to scan the markets and draw the chart
    scan_prep: int = min(25, max(3, int(os.getenv("SCAN_PREP_SECONDS", "12"))))
    result_delay: float = float(os.getenv("RESULT_DELAY_SECONDS", "4"))
    future_gap_minutes: int = max(1, int(os.getenv("FUTURE_GAP_MINUTES", "3")))
    # Future Signal deep back-test: candles per market, minimum win rate (%) and samples a time slot needs
    future_candle_count: int = min(3000, max(600, int(os.getenv("FUTURE_CANDLE_COUNT", "3000"))))
    future_min_winrate: float = float(os.getenv("FUTURE_MIN_WINRATE", "62"))
    future_min_samples: int = max(10, int(os.getenv("FUTURE_MIN_SAMPLES", "30")))
    future_max_signals: int = max(1, int(os.getenv("FUTURE_MAX_SIGNALS", "20")))
    future_min_zscore: float = float(os.getenv("FUTURE_MIN_ZSCORE", "2.0"))
    # Future Signal: when no time slot passes the strict back-test, send the strongest slots that exist
    # (marked as such) instead of nothing. They still need FALLBACK_MIN_WINRATE (NON MTG, 50 = a coin flip).
    best_available: bool = os.getenv("BEST_AVAILABLE", "1").strip().lower() not in ("0", "false", "no", "off")
    fallback_min_winrate: float = min(99.0, max(40.0, float(os.getenv("FALLBACK_MIN_WINRATE", "50"))))
    # Live Session: candles used for the walk-forward back-test that ranks the markets (MTG aware)
    live_backtest_candles: int = max(20, int(os.getenv("LIVE_BACKTEST_CANDLES", "80")))
    # minutes without any passing setup after which the user is told the bot is still scanning
    live_idle_notice: int = max(1, int(os.getenv("LIVE_IDLE_NOTICE_MINUTES", "15")))
    # Channels a user must join before the menu opens (the bot must be an ADMIN of each one)
    required_channels: tuple = field(default_factory=lambda: _channels(
        os.getenv("REQUIRED_CHANNELS", "@Extreme_mod,@TRADING_BY_SAIF")))
    # seconds a successful join check is remembered before the bot checks again
    verify_ttl: int = max(0, int(os.getenv("VERIFY_TTL_SECONDS", "600")))
    db_path: str = os.getenv("TS_DB_PATH", str(_ROOT / "results.db"))
    # Support username shown in the welcome message and on the SUPPORT menu button
    support: str = os.getenv("SUPPORT_USERNAME", "@TRADER_SAIF").strip()

    @property
    def support_url(self) -> str | None:
        name = self.support
        if name.lower().startswith(("http://", "https://")):
            return name
        if name.startswith("@") and len(name) > 1:
            return "https://t.me/" + name[1:]
        return None

    @property
    def tz(self) -> timezone:
        return timezone(timedelta(hours=self.utc_offset_hours), name="UTC+6")


settings = Settings()
