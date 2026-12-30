"""Integration tests on the real MNQ 15s dataset and the REST API."""
from __future__ import annotations

import math

import pytest

from backend.backtesting.engine import BacktestEngine, BacktestRequest
from backend.data.loaders.loader import load_series
from backend.core.config import PARQUET_DIR

pytestmark = pytest.mark.integration

MNQ_DIR = PARQUET_DIR / "MNQ" / "15s"
HAVE_DATA = MNQ_DIR.exists() and any(MNQ_DIR.glob("*.parquet"))

requires_data = pytest.mark.skipif(not HAVE_DATA, reason="MNQ parquet data not ingested")


@requires_data
def test_real_mnq_backtest_respects_the_strategy_contract():
    from datetime import datetime, timezone

    start = int(datetime(2025, 7, 1, tzinfo=timezone.utc).timestamp())
    end = start + 7 * 86400
    req = BacktestRequest(instrument="MNQ", timeframe="15s", start=start, end=end,
                          strategy_id="session_liquidity", strategy_params={})
    res = BacktestEngine(req, collect_visuals=False).run()

    assert res.bars > 1000
    assert res.trades, "the reference strategy must trade on real data"
    for t in res.trades:
        assert t["liquidityLevels"], "every trade records the liquidity it took"
        assert t["sweepTime"] <= t["chochTime"] <= t["entryTime"]
        # risk/reward 1:1 by default
        risk = abs(t["entryPrice"] - t["stopLoss"])
        reward = abs(t["takeProfit"] - t["entryPrice"])
        assert reward == pytest.approx(risk, rel=0.02)
        if t["direction"] == "long":
            assert t["stopLoss"] < t["entryPrice"] < t["takeProfit"]
        else:
            assert t["takeProfit"] < t["entryPrice"] < t["stopLoss"]
        assert t["exitTime"] >= t["entryTime"]
        assert math.isfinite(t["dollars"])


@requires_data
def test_no_trade_outside_the_entry_window():
    from datetime import datetime, timezone
    from backend.core.tz import NY

    start = int(datetime(2025, 7, 1, tzinfo=timezone.utc).timestamp())
    req = BacktestRequest(instrument="MNQ", timeframe="15s", start=start, end=start + 3 * 86400,
                          strategy_id="session_liquidity", strategy_params={})
    res = BacktestEngine(req, collect_visuals=False).run()
    for t in res.trades:
        minutes = NY.minutes(t["entryTime"])
        assert minutes >= 9 * 60 + 30, "no entry before the NY session opens"
        assert minutes <= 12 * 60, "no entry after the force-close hour"


@requires_data
def test_candles_endpoint_and_indicator_endpoint():
    from fastapi.testclient import TestClient
    from backend.api.main import app

    client = TestClient(app)
    r = client.get("/api/candles", params={"instrument": "MNQ", "timeframe": "5m", "limit": 10})
    assert r.status_code == 200
    payload = r.json()
    assert payload["timeframe"] == "5m"
    assert len(payload["candles"]) == 10
    times = [c["time"] for c in payload["candles"]]
    assert times == sorted(times) and len(set(times)) == 10

    r = client.post("/api/indicators/calculate", json={
        "instrument": "MNQ", "timeframe": "15s",
        "start": int(payload["candles"][0]["time"]) - 3600,
        "end": int(payload["candles"][-1]["time"]) + 60,
        "indicators": [{"id": "sessions", "params": {}}, {"id": "fvg", "params": {}}],
    })
    assert r.status_code == 200
    body = r.json()
    assert body["errors"] == []
    assert body["visuals"]
    for v in body["visuals"]:
        assert {"id", "indicatorId", "type", "timeframe", "instrument"} <= set(v)


@requires_data
def test_event_and_candle_consistency_between_viewer_and_engine(monkeypatch):
    """The Viewer computes indicators through the same registry as the engine."""
    from datetime import datetime, timezone

    start = int(datetime(2025, 7, 1, tzinfo=timezone.utc).timestamp())
    end = start + 86400
    series = load_series("MNQ", "15s", start, end)

    from backend.indicators import registry
    direct = registry.create("sessions")
    direct.run(series)

    from backend.indicators import service
    payload = service.compute_many([{"id": "sessions", "params": {}}],
                                   "MNQ", "15s", start, end)
    direct_events = [e.to_dict() for e in direct.get_events()]
    assert len(payload["events"]) == len(direct_events)
    assert {v["id"] for v in payload["visuals"]} == {v["id"] for v in direct.get_visuals()}
