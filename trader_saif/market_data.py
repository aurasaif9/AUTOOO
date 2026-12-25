"""Candle / checker API client and time helpers (all session times are UTC+6)."""
import time
from datetime import datetime, timezone, timedelta
from typing import Any

import httpx

from .config import settings


class MarketDataError(RuntimeError):
    pass


def now_local() -> datetime:
    return datetime.now(settings.tz)


def minute_floor(dt: datetime) -> datetime:
    return dt.replace(second=0, microsecond=0)


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _time(v):
    """Epoch numbers are UTC; naive date strings from the API are UTC+6."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        n = float(v)
        n = n / 1000 if n > 10 ** 12 else n
        try:
            return datetime.fromtimestamp(n, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None
    if isinstance(v, str):
        raw = v.strip()
        if raw.isdigit():
            return _time(int(raw))
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=settings.tz)
        return dt.astimezone(timezone.utc)
    return None


def parse_candles(payload: Any) -> list[dict]:
    if not isinstance(payload, dict) or payload.get("success") is False:
        raise MarketDataError("Candle API returned an unsuccessful response.")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise MarketDataError("Candle API response has no data array.")
    by_time, untimed = {}, []
    for r in rows:
        if not isinstance(r, dict):
            continue
        o, h, l, c = (_float(r.get(k)) for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c):
            continue
        t = _time(r.get("epoch")) or _time(r.get("time"))
        candle = {"time": t, "open": o, "high": max(h, o, c), "low": min(l, o, c), "close": c,
                  "colour": str(r.get("colour", "")).lower(), "payout": _float(r.get("payout"))}
        if t is None:
            untimed.append(candle)
        else:
            by_time[t] = candle
    out = untimed + [by_time[k] for k in sorted(by_time)]
    if not out:
        raise MarketDataError("No valid OHLC candle rows returned.")
    return out


def merge_candles(old: list[dict], fresh: list[dict], keep: int = 3000) -> list[dict] | None:
    """Append the newest candles to a cached history. None = they do not connect (a hole): reload."""
    a = {c["time"]: c for c in old if c.get("time") is not None}
    b = {c["time"]: c for c in fresh if c.get("time") is not None}
    if not a or not b or min(b) > max(a) + timedelta(minutes=1):
        return None
    a.update(b)
    return [a[k] for k in sorted(a)][-keep:]


def find_candle(candles: list[dict], minute: datetime) -> dict | None:
    """Return the candle that OPENED at `minute` (any timezone-aware datetime)."""
    target = minute_floor(minute)
    for c in reversed(candles):
        t = c.get("time")
        if t is not None and minute_floor(t) == target:
            return c
    return None


def has_later_candle(candles: list[dict], minute: datetime) -> bool:
    target = minute_floor(minute)
    return any(c.get("time") is not None and minute_floor(c["time"]) > target for c in candles)


class MarketDataClient:
    def __init__(self):
        self.client = httpx.AsyncClient(timeout=settings.api_timeout,
                                        headers={"User-Agent": "TRADER-SAIF-BOT/2.0"})

    async def close(self):
        await self.client.aclose()

    async def _get(self, url, pair, count, timeout=None):
        params = {"reqid": settings.api_reqid, "pair": pair, "time": "M1",
                  "count": min(3000, max(1, int(count))), "_": int(time.time() * 1000)}
        try:
            r = await self.client.get(url, params=params, timeout=timeout or settings.api_timeout)
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise MarketDataError(f"API request failed: {e}") from e
        if isinstance(data, dict) and data.get("success") is False:
            raise MarketDataError(str(data.get("message", "API success=false")))
        return data

    async def candles(self, pair, count=None, timeout=None):
        payload = await self._get(settings.candle_api_url, pair, count or settings.scan_candle_count, timeout)
        return parse_candles(payload)

    async def checker_rows(self, pair, count=3000):
        payload = await self._get(settings.checker_api_url, pair, count)
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(rows, list):
            raise MarketDataError("Checker API response has no data array.")
        result = []
        for r in rows:
            if isinstance(r, dict):
                result.append({"time": _time(r.get("time")), "payout": _float(r.get("payout")),
                               "colour": str(r.get("colour", "")).lower(), "pair": r.get("pair", pair)})
        return result
