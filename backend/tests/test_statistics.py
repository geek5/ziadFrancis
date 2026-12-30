"""Results manager: statistics, drawdown, filters and exports."""
from __future__ import annotations

import pytest

from backend.results.statistics import compute_statistics, downsample, filter_trades

INITIAL = 10_000.0


def trade(entry_time: int, dollars: float, direction: str = "long",
          r: float = 1.0, session: str = "pre_market",
          exit_reason: str = "take_profit") -> dict:
    return {
        "id": 1, "instrument": "MNQ", "direction": direction, "qty": 1.0,
        "entryTime": entry_time, "entryPrice": 100.0, "stopLoss": 99.0,
        "takeProfit": 101.0, "exitTime": entry_time + 60, "exitPrice": 101.0,
        "exitReason": exit_reason, "points": dollars / 2,
        "dollars": dollars, "grossDollars": dollars + 1.2, "rMultiple": r,
        "commission": 1.2, "maePoints": -1.0, "mfePoints": 2.0,
        "durationSeconds": 60, "session": session, "liquidityLevels": [],
        "sweepTime": None, "chochTime": None, "entryReason": "", "exitDetail": "",
        "meta": {},
    }


def equity(points: list[tuple[int, float]]) -> list[dict]:
    return [{"time": t, "equity": e, "balance": e, "position": 0.0} for t, e in points]


def test_win_rate_profit_factor_and_expectancy():
    trades = [trade(1_750_000_000, 100), trade(1_750_001_000, -50),
              trade(1_750_002_000, 200), trade(1_750_003_000, -50)]
    stats = compute_statistics(trades, equity([(1_750_000_000, INITIAL)]), INITIAL)
    assert stats["trades"] == 4
    assert stats["wins"] == 2 and stats["losses"] == 2
    assert stats["winRate"] == pytest.approx(0.5)
    # gross profit/loss use grossDollars (before commissions)
    assert stats["grossProfit"] == pytest.approx(302.4)   # 101.2 + 201.2
    assert stats["grossLoss"] == pytest.approx(97.6)      # 48.8 + 48.8
    assert stats["netProfit"] == pytest.approx(200.0)
    assert stats["profitFactor"] == pytest.approx(302.4 / 97.6, rel=1e-3)  # rounded to 4 dp
    assert stats["expectancy"] == pytest.approx(50.0)
    assert stats["totalCommission"] == pytest.approx(4 * 1.2)


def test_max_drawdown_uses_the_equity_peak():
    curve = equity([(1, 10_000), (2, 11_000), (3, 9_500), (4, 10_200), (5, 9_000)])
    stats = compute_statistics([], curve, INITIAL)
    assert stats["maxDrawdown"] == pytest.approx(2000.0)   # 11 000 -> 9 000
    assert stats["maxDrawdownPct"] == pytest.approx(2000 / 11000, rel=1e-3)
    assert stats["maxDrawdown"] > 0
    worst = max(stats["drawdownCurve"], key=lambda d: d["drawdown"])
    assert worst["drawdown"] == pytest.approx(2000.0)


def test_positive_and_negative_days():
    day = 86400
    trades = [trade(1_750_000_000, 100), trade(1_750_000_100, -20),
              trade(1_750_000_000 + day, -50), trade(1_750_000_000 + 2 * day, 30)]
    stats = compute_statistics(trades, equity([(1_750_000_000, INITIAL)]), INITIAL)
    assert stats["tradingDays"] == 3
    assert stats["daysPositive"] == 2   # day 1 = +80, day 3 = +30
    assert stats["daysNegative"] == 1


def test_r_distribution_and_monthly_buckets():
    trades = [trade(1_750_000_000, 10, r=1.0), trade(1_750_000_100, -10, r=-1.0),
              trade(1_750_000_200, 5, r=0.5)]
    stats = compute_statistics(trades, equity([(1_750_000_000, INITIAL)]), INITIAL)
    assert stats["avgR"] == pytest.approx(0.1667, abs=1e-3)
    assert sum(stats["rDistribution"].values()) == 3
    assert len(stats["monthly"]) == 1


def test_filter_trades_by_direction_outcome_and_session():
    trades = [trade(1_750_000_000, 100, "long", session="pre_market"),
              trade(1_750_000_500, -50, "short", session="or_15"),
              trade(1_750_001_000, 20, "long", session="or_15")]
    assert len(filter_trades(trades, direction="long")) == 2
    assert len(filter_trades(trades, outcome="win")) == 2
    assert len(filter_trades(trades, outcome="loss")) == 1
    assert len(filter_trades(trades, session="or_15")) == 2
    assert len(filter_trades(trades, session="or_15", outcome="win")) == 1


def test_downsample_keeps_the_ends_and_the_worst_drawdown():
    rows = [{"time": i, "drawdown": float(50 - abs(i - 50))} for i in range(100)]
    out = downsample(rows, limit=20)
    assert out[0]["time"] == 0
    assert out[-1]["time"] == 99
    assert max(r["drawdown"] for r in out) == 50.0
    assert len(out) <= 21


def test_empty_results_do_not_crash():
    stats = compute_statistics([], [], INITIAL)
    assert stats["trades"] == 0
    assert stats["netProfit"] == 0.0
    assert stats["profitFactor"] in (0.0, None)
    assert stats["maxDrawdown"] == 0.0
    assert stats["sharpe"] is None


def test_trade_uid_is_unique_across_backtests():
    """Trade ids restart at 1 in every run: the uid must not."""
    from ..results.manager import stamp_trades

    a = stamp_trades([{"id": 1}, {"id": 2}], "aaaaaaaaaaaa")
    b = stamp_trades([{"id": 1}, {"id": 2}], "bbbbbbbbbbbb")
    uids = [t["uid"] for t in a + b]
    assert len(set(uids)) == 4
    assert a[0]["uid"] == "aaaaaaaaaaaa-0001"
    assert a[0]["backtestId"] == "aaaaaaaaaaaa"
    assert b[0]["uid"] == "bbbbbbbbbbbb-0001"
