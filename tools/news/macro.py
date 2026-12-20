"""金利・ドルの変化から金の macro bias を数値化する。
実行: python -m tools.news.macro"""
import json
import sys
from datetime import date, datetime, timedelta, timezone

from . import fred
from .config import load_events_config

BIAS_BULLISH = "bullish"
BIAS_BEARISH = "bearish"
BIAS_NEUTRAL = "neutral"
HISTORY_BUFFER_DAYS = 10  # 基準日が休日でも直前の観測値を拾うための余白


def score_series(obs: list[tuple[date, float]], spec: dict, lookback_days: int) -> dict:
    """lookback_days 前との変化を、金にとっての +1/0/-1 に変換する。"""
    if not obs:
        raise ValueError(f"観測値がない: {spec['id']}")
    last_date, last = obs[-1]
    cutoff = last_date - timedelta(days=lookback_days)
    past = [v for d, v in obs if d <= cutoff]
    if not past:
        raise ValueError(f"{spec['id']}: {lookback_days} 日前の観測値がない")
    ref = past[-1]

    change = (last - ref) / ref * 100 if spec["change_type"] == "pct" else last - ref
    direction = 0 if abs(change) < spec["neutral_below"] else (1 if change > 0 else -1)
    return {
        "series": spec["id"],
        "name": spec["name"],
        "last": last,
        "last_date": last_date.isoformat(),
        "change": round(change, 4),
        "gold_signal": direction * spec["gold_effect"],
        "weight": spec["weight"],
    }


def aggregate(components: list[dict], mcfg: dict) -> dict:
    total_weight = sum(c["weight"] for c in components)
    score = sum(c["gold_signal"] * c["weight"] for c in components) / total_weight
    if score > mcfg["bullish_above"]:
        bias = BIAS_BULLISH
    elif score < mcfg["bearish_below"]:
        bias = BIAS_BEARISH
    else:
        bias = BIAS_NEUTRAL
    return {"macro_bias": bias, "score": round(score, 3), "components": components}


def stale_warnings(components: list[dict], today: date, max_days: int) -> list[str]:
    return [
        f"{c['series']} の最新観測が古い ({c['last_date']})"
        for c in components
        if (today - date.fromisoformat(c["last_date"])).days > max_days
    ]


def compute_macro(cfg: dict, today: date) -> dict:
    """FRED から取得して macro bias を計算する（API キーが必要）。"""
    mcfg = cfg["macro"]
    start = today - timedelta(days=mcfg["lookback_days"] + HISTORY_BUFFER_DAYS)
    components = [
        score_series(fred.series_observations(cfg, spec["id"], start), spec, mcfg["lookback_days"])
        for spec in mcfg["series"]
    ]
    result = aggregate(components, mcfg)
    result["as_of"] = today.isoformat()
    result["warnings"] = stale_warnings(components, today, mcfg["max_staleness_days"])
    return result


def main() -> int:
    result = compute_macro(load_events_config(), datetime.now(timezone.utc).date())
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
