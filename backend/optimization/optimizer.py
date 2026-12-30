"""Strategy optimizer: grid search, in-sample / out-of-sample, walk-forward,
Monte Carlo and cost sensitivity.

The purpose is explicitly *not* to pick the best historical result: every run
carries its out-of-sample metrics and an overfitting warning when the in-sample
performance does not survive out-of-sample.
"""
from __future__ import annotations

import itertools
import random
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from ..backtesting.engine import BacktestEngine, BacktestRequest
from ..execution.config import ExecutionConfig

METRICS = {
    "netProfit": lambda s: s.get("netProfit", 0.0),
    "profitFactor": lambda s: s.get("profitFactor") or 0.0,
    "winRate": lambda s: s.get("winRate", 0.0),
    "expectancy": lambda s: s.get("expectancy", 0.0),
    "sharpe": lambda s: s.get("sharpe") or 0.0,
    "avgR": lambda s: s.get("avgR") or 0.0,
    "maxDrawdown": lambda s: -s.get("maxDrawdown", 0.0),
    "trades": lambda s: s.get("trades", 0),
}


@dataclass
class OptimizationRequest:
    instrument: str = "MNQ"
    timeframe: str = "15s"
    start: int | None = None
    end: int | None = None
    strategy_id: str = "session_liquidity"
    base_params: dict[str, Any] = field(default_factory=dict)
    grid: dict[str, list[Any]] = field(default_factory=dict)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    metric: str = "netProfit"
    in_sample_split: float | None = None
    walk_forward: dict[str, Any] | None = None
    monte_carlo_runs: int | None = None
    cost_sensitivity: bool = False
    max_workers: int = 4


def expand_grid(grid: dict[str, list[Any]]) -> list[dict[str, Any]]:
    keys = [k for k, v in grid.items() if v]
    if not keys:
        return [{}]
    combos = list(itertools.product(*[grid[k] for k in keys]))
    return [dict(zip(keys, combo)) for combo in combos]


def _run(params: dict[str, Any], req: OptimizationRequest, start: int | None,
         end: int | None, execution: ExecutionConfig | None = None) -> dict:
    full = {**req.base_params, **params}
    request = BacktestRequest(
        instrument=req.instrument, timeframe=req.timeframe, start=start, end=end,
        strategy_id=req.strategy_id, strategy_params=full,
        execution=execution or req.execution,
    )
    result = BacktestEngine(request, collect_visuals=False).run()
    return {"params": params, "statistics": result.statistics,
            "trades": len(result.trades), "bars": result.bars}


def optimize(req: OptimizationRequest,
             progress=lambda pct: None,
             cancel=lambda: False) -> dict:
    combos = expand_grid(req.grid)
    metric_fn = METRICS.get(req.metric, METRICS["netProfit"])
    started = time.time()
    runs: list[dict] = []

    # ── in-sample / out-of-sample split ──────────────────────────────────
    is_end = oos_start = None
    if req.in_sample_split and req.start and req.end:
        is_end = int(req.start + (req.end - req.start) * req.in_sample_split)
        oos_start = is_end

    def work(idx_combo):
        idx, combo = idx_combo
        out = {"params": combo, "index": idx}
        try:
            ins = _run(combo, req, req.start, is_end or req.end)
            out["inSample"] = ins["statistics"]
            out["metric"] = metric_fn(ins["statistics"])
            if oos_start:
                oos = _run(combo, req, oos_start, req.end)
                out["outOfSample"] = oos["statistics"]
                out["oosMetric"] = metric_fn(oos["statistics"])
        except Exception as exc:  # noqa: BLE001
            out["error"] = f"{type(exc).__name__}: {exc}"
        return out

    total = len(combos)
    with ThreadPoolExecutor(max_workers=req.max_workers) as pool:
        for i, res in enumerate(pool.map(work, list(enumerate(combos)))):
            if cancel():
                break
            runs.append(res)
            progress((i + 1) / total * 100.0)

    ranked = sorted([r for r in runs if "error" not in r],
                    key=lambda r: r.get("metric", 0), reverse=True)

    payload: dict[str, Any] = {
        "metric": req.metric,
        "combinations": total,
        "completed": len(runs),
        "runs": ranked,
        "errors": [r for r in runs if "error" in r][:20],
        "durationSeconds": round(time.time() - started, 2),
        "baseParams": req.base_params,
        "grid": req.grid,
    }
    payload["heatmap"] = _heatmap(ranked, req.metric)

    if req.in_sample_split and oos_start:
        payload["inSampleVsOutOfSample"] = _is_oos_report(ranked)

    if req.walk_forward:
        payload["walkForward"] = walk_forward(req, progress=lambda p: None)

    if req.monte_carlo_runs:
        payload["monteCarlo"] = monte_carlo(req, req.monte_carlo_runs)

    if req.cost_sensitivity:
        payload["costSensitivity"] = cost_sensitivity(req)

    payload["warnings"] = _warnings(ranked)
    return payload


def _heatmap(ranked: list[dict], metric: str) -> dict:
    """Two-dimensional heatmap data for the first two grid parameters."""
    if not ranked:
        return {}
    keys = list(ranked[0]["params"].keys())
    if len(keys) < 2:
        return {"xLabel": keys[0] if keys else None, "yLabel": None,
                "cells": [{"x": r["params"].get(keys[0]), "y": None,
                           "value": r.get("metric")} for r in ranked]} if keys else {}
    kx, ky = keys[0], keys[1]
    cells = [{"x": r["params"].get(kx), "y": r["params"].get(ky), "value": r.get("metric")}
             for r in ranked]
    return {"xLabel": kx, "yLabel": ky, "cells": cells}


def _is_oos_report(ranked: list[dict]) -> dict:
    degraded = 0
    rows = []
    for r in ranked:
        ins = r.get("metric", 0.0)
        oos = r.get("oosMetric")
        ratio = (oos / ins) if ins and oos is not None else None
        shows_overfit = None if ratio is None else ratio < 0.5
        if shows_overfit:
            degraded += 1
        rows.append({"params": r["params"], "inSample": ins, "outOfSample": oos,
                     "retentionRatio": round(ratio, 3) if ratio is not None else None,
                     "possibleOverfitting": shows_overfit})
    return {"rows": rows, "degradedCount": degraded,
            "note": "A parameter set whose out-of-sample metric collapses "
                    "compared with in-sample is likely overfitted."}


def walk_forward(req: OptimizationRequest, progress=lambda pct: None) -> dict:
    """Rolling optimisation: optimise on a window, test on the next one."""
    cfg = req.walk_forward or {}
    windows = int(cfg.get("windows", 4))
    train_ratio = float(cfg.get("trainRatio", 0.7))
    if not req.start or not req.end:
        return {"error": "walk-forward needs start and end"}
    span = req.end - req.start
    step = span // windows
    folds = []
    for i in range(windows):
        w_start = req.start + i * step
        w_end = w_start + step
        train_end = int(w_start + (w_end - w_start) * train_ratio)
        best = None
        for combo in expand_grid(req.grid):
            res = _run(combo, req, w_start, train_end)
            value = METRICS.get(req.metric, METRICS["netProfit"])(res["statistics"])
            if best is None or value > best[0]:
                best = (value, combo)
        if best is None:
            continue
        test = _run(best[1], req, train_end, w_end)
        folds.append({
            "fold": i, "trainStart": w_start, "trainEnd": train_end,
            "testStart": train_end, "testEnd": w_end,
            "bestParams": best[1], "trainMetric": round(best[0], 2),
            "testMetric": round(METRICS.get(req.metric, METRICS["netProfit"])(test["statistics"]), 2),
            "testStatistics": test["statistics"],
        })
    return {"folds": folds,
            "note": "Each fold optimises on the train window and reports the "
                    "performance of the *same* parameters on the unseen test window."}


def monte_carlo(req: OptimizationRequest, runs: int = 200) -> dict:
    """Resample the trade order to estimate the distribution of outcomes."""
    best = _run(req.base_params, req, req.start, req.end)
    trades = best.get("trades", 0)
    if trades == 0:
        return {"runs": 0, "note": "no trades to resample"}
    # re-run once to get the trade list (cheap for a single configuration)
    request = BacktestRequest(instrument=req.instrument, timeframe=req.timeframe,
                              start=req.start, end=req.end, strategy_id=req.strategy_id,
                              strategy_params=req.base_params, execution=req.execution)
    result = BacktestEngine(request, collect_visuals=False).run()
    pnls = [t["dollars"] for t in result.trades]
    finals: list[float] = []
    dd_list: list[float] = []
    rng = random.Random(1234)
    for _ in range(max(1, runs)):
        sample = pnls[:]
        rng.shuffle(sample)
        equity = req.execution.initial_balance
        peak = equity
        max_dd = 0.0
        for p in sample:
            equity += p
            peak = max(peak, equity)
            max_dd = max(max_dd, peak - equity)
        finals.append(equity)
        dd_list.append(max_dd)
    finals.sort()
    dd_list.sort()

    def pct(values: list[float], q: float) -> float:
        if not values:
            return 0.0
        idx = min(len(values) - 1, int(q * (len(values) - 1)))
        return round(values[idx], 2)

    return {
        "runs": runs,
        "medianFinalEquity": pct(finals, 0.5),
        "p05FinalEquity": pct(finals, 0.05),
        "p95FinalEquity": pct(finals, 0.95),
        "medianMaxDrawdown": pct(dd_list, 0.5),
        "worstMaxDrawdown": pct(dd_list, 0.99),
        "probabilityOfLoss": round(sum(1 for f in finals if f < req.execution.initial_balance) / len(finals), 3),
    }


def cost_sensitivity(req: OptimizationRequest) -> list[dict]:
    """Re-run the same configuration with degraded costs."""
    scenarios = [
        ("base", 1.0, 1.0),
        ("double_commission", 2.0, 1.0),
        ("double_slippage", 1.0, 2.0),
        ("double_both", 2.0, 2.0),
        ("triple_both", 3.0, 3.0),
    ]
    out = []
    for name, commission_mult, slippage_mult in scenarios:
        cfg = ExecutionConfig(**{**req.execution.__dict__})
        from ..core.config import get_spec
        spec = get_spec(req.instrument)
        base_comm = cfg.commission_per_contract if cfg.commission_per_contract is not None else spec.fee_per_contract
        base_slip = cfg.slippage_ticks if cfg.slippage_ticks is not None else spec.slippage_ticks
        cfg.commission_per_contract = base_comm * commission_mult
        cfg.slippage_ticks = base_slip * slippage_mult
        res = _run(req.base_params, req, req.start, req.end, execution=cfg)
        out.append({"scenario": name, "commission": cfg.commission_per_contract,
                    "slippageTicks": cfg.slippage_ticks,
                    "netProfit": res["statistics"].get("netProfit"),
                    "trades": res["statistics"].get("trades"),
                    "profitFactor": res["statistics"].get("profitFactor")})
    return out


def _warnings(ranked: list[dict]) -> list[str]:
    warns: list[str] = []
    if len(ranked) < 10:
        warns.append("Small parameter grid: the result is descriptive, not significant.")
    if ranked:
        top = ranked[0]
        stats = top.get("inSample") or top.get("statistics") or {}
        if stats.get("trades", 0) < 30:
            warns.append("Fewer than 30 trades: statistics are fragile.")
        if stats.get("profitFactor") and stats["profitFactor"] > 3:
            warns.append("Very high profit factor: check for overfitting or a look-ahead bias.")
    return warns
