"""Exact supported market symbols. REAL symbols have no suffix, OTC symbols keep `_otc`."""
REAL_PAIRS = (
    "EURJPY", "EURGBP", "EURUSD", "GBPJPY", "GBPUSD", "USDJPY", "USDCHF",
    "AUDCAD", "AUDJPY", "AUDUSD", "CADJPY", "CHFJPY", "EURCAD",
)
OTC_PAIRS = (
    "USDCOP_otc", "USDDZD_otc", "USDEGP_otc", "USDIDR_otc", "USDINR_otc",
    "USDMXN_otc", "USDNGN_otc", "USDPHP_otc", "USDPKR_otc", "NZDCAD_otc",
    "NZDCHF_otc", "NZDJPY_otc", "NZDUSD_otc", "USDARS_otc", "USDBDT_otc",
    "BRLUSD_otc",
)
PAIRS = REAL_PAIRS + OTC_PAIRS
_PAIR_LOOKUP = {p.upper(): p for p in PAIRS}


def normalize_pair(value: str) -> str | None:
    candidate = value.strip().upper().replace("/", "").replace(" ", "").replace("-OTC", "_OTC")
    return _PAIR_LOOKUP.get(candidate)


def display_pair(pair: str) -> str:
    return pair[:-4] + "-OTC" if pair.endswith("_otc") else pair


def pairs_for_mode(mode: str, pairs=None) -> list[str]:
    """`pairs`: the user's own selection (SELECT PAIRS option); it wins over the mode."""
    if pairs:
        return [p for p in PAIRS if p in set(pairs)]
    mode = (mode or "mixed").lower()
    if mode == "otc":
        return list(OTC_PAIRS)
    if mode == "real":
        return list(REAL_PAIRS)
    return list(REAL_PAIRS) + list(OTC_PAIRS)
