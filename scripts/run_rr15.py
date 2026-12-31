"""Run the default MNQ session_liquidity backtest at RR 1.5 on 15s / 30s / 1m.

Chiffres réels uniquement : rien n'est simulé, tout passe par le moteur.
Résultats enregistrés dans results/ (platform.sqlite + un dossier par run).
"""
from __future__ import annotations

import json
import sys

from backend.backtesting.engine import BacktestEngine, BacktestRequest
from backend.execution.config import ExecutionConfig
from backend.results.manager import ResultsManager

START = 1751241600   # 2025-06-30 00:00 UTC
END = 1759190400     # 2025-09-30 00:00 UTC
TIMEFRAMES = ["15s", "30s", "1m"]

out = []
for tf in TIMEFRAMES:
    req = BacktestRequest(
        instrument="MNQ", timeframe=tf, start=START, end=END,
        strategy_id="session_liquidity",
        strategy_params={"risk_reward": 1.5},
        indicator_params={},
        execution=ExecutionConfig(),
    )
    res = BacktestEngine(req).run()
    bid = ResultsManager().save_backtest(res)
    s = res.statistics
    out.append({
        "id": bid, "timeframe": tf, "bars": res.bars,
        "trades": s.get("trades"), "netProfit": s.get("netProfit"),
        "profitFactor": s.get("profitFactor"), "winRate": s.get("winRate"),
        "wins": s.get("wins"), "losses": s.get("losses"),
        "payoffRatio": s.get("payoffRatio"), "expectancy": s.get("expectancy"),
        "avgR": s.get("avgR"), "maxDrawdown": s.get("maxDrawdown"),
        "maxDrawdownPct": s.get("maxDrawdownPct"),
        "avgWin": s.get("avgWin"), "avgLoss": s.get("avgLoss"),
        "totalCommission": s.get("totalCommission"),
        "durationSeconds": round(res.duration_seconds, 2),
    })
    print(json.dumps(out[-1]), flush=True)

print(json.dumps(out, indent=2))
sys.stdout.flush()
