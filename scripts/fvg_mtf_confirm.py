"""Confirmation tests for the FVG 5m + CHoCH 1m edge.

    PYTHONPATH=$PWD python3 scripts/fvg_mtf_confirm.py

* threshold smoothness around ``displacement_atr = 2.0`` (MNQ)
* the same configuration on another instrument (MES, ES)
* a per-year / per-quarter breakdown of the selected configuration

Results go to ``results/fvg_mtf_study/conf_*.json``.
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import fvg_mtf_study as S  # noqa: E402
from backend.backtesting.engine import BacktestEngine, BacktestRequest  # noqa: E402
from backend.execution.config import ExecutionConfig  # noqa: E402

BEST = {"freshness": "fresh", "risk_reward": 2.0, "displacement": "body_atr",
        "displacement_atr": 2.0}

JOBS = [
    {"name": "conf_atr18", "instrument": "MNQ", "params": {**S.BASE, **BEST, "displacement_atr": 1.8}},
    {"name": "conf_atr22", "instrument": "MNQ", "params": {**S.BASE, **BEST, "displacement_atr": 2.2}},
    {"name": "conf_atr25", "instrument": "MNQ", "params": {**S.BASE, **BEST, "displacement_atr": 2.5}},
    {"name": "conf_mes_disp20", "instrument": "MES", "params": {**S.BASE, **BEST}},
    {"name": "conf_mes_base", "instrument": "MES",
     "params": {**S.BASE, "freshness": "fresh", "risk_reward": 2.0}},
    {"name": "conf_es_disp20", "instrument": "ES", "params": {**S.BASE, **BEST}},
]


def run(job: dict) -> dict:
    req = BacktestRequest(
        instrument=job["instrument"], timeframe=S.TIMEFRAME, start=S.START, end=S.END,
        strategy_id="fvg_choch_mtf", strategy_params=job["params"],
        execution=ExecutionConfig(initial_balance=S.INITIAL_BALANCE),
    )
    t0 = time.time()
    res = BacktestEngine(req, collect_visuals=False).run()
    trades = [{
        "entryTime": t["entryTime"], "exitTime": t["exitTime"],
        "direction": t["direction"], "dollars": t["dollars"],
        "grossDollars": t.get("grossDollars", t["dollars"]),
        "commission": t.get("commission", 0.0), "rMultiple": t.get("rMultiple"),
        "durationSeconds": t["durationSeconds"], "session": t.get("session"),
        "exitReason": t.get("exitReason"), "points": t["points"],
    } for t in res.trades]
    out = {
        "name": job["name"], "phase": 7, "group": job["instrument"],
        "instrument": job["instrument"], "params": job["params"],
        "seconds": round(time.time() - t0, 1), "bars": res.bars,
        "all": S.metrics(trades),
        "is": S.metrics([t for t in trades if t["entryTime"] < S.SPLIT]),
        "oos": S.metrics([t for t in trades if t["entryTime"] >= S.SPLIT]),
        "extras": S.extras(trades),
        "trades": trades,
    }
    (S.OUT / f"{job['name']}.json").write_text(json.dumps(out))
    return {"name": job["name"], "trades": out["all"]["trades"], "net": out["all"]["net"],
            "pf": out["all"]["profitFactor"], "oos_net": out["oos"]["net"],
            "seconds": out["seconds"]}


if __name__ == "__main__":
    with ProcessPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(run, j): j for j in JOBS}
        for fut in as_completed(futs):
            try:
                r = fut.result()
                print(f"{r['name']:18s} n={r['trades']:5d} net={r['net']:10.2f} "
                      f"PF={r['pf']} OOS={r['oos_net']:9.2f} ({r['seconds']}s)", flush=True)
            except Exception as exc:
                print(f"[fail] {futs[fut]['name']}: {exc}", flush=True)
