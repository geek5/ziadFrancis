"""Phase 8 — every new FVG filter tested alone on top of the best configuration.

Reference: ``freshness=fresh``, ``risk_reward=2.0``, ``displacement=body_atr``,
``displacement_atr=2.0``, ``swing_length=2`` (MNQ 1m, 3 years).

    PYTHONPATH=$PWD python3 scripts/fvg_mtf_filters.py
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
        "displacement_atr": 2.0, "swing_length": 2}

VARIANTS: dict[str, dict] = {
    "f_min_fvg_atr": {"min_fvg_atr": 0.3},
    "f_max_mitigation": {"max_mitigation": 0.5},
    "f_age_min15": {"min_fvg_age_minutes": 15},
    "f_age_max240": {"max_fvg_age_minutes": 240},
    "f_formation_body": {"min_formation_body_atr": 0.5},
    "f_vol_ratio": {"vol_ratio_min": 0.8, "vol_ratio_max": 2.0},
    "f_htf_bos2": {"min_htf_bos": 2},
    "f_day_open": {"day_open_filter": True},
    "f_choch_clear": {"choch_clear_atr": 0.25},
    "f_entry_offset": {"entry_offset_atr": 0.25},
    "f_tp_range": {"tp_mode": "range"},
    "f_max_day2": {"max_trades_per_day": 2},
    "f_cooldown60": {"cooldown_minutes": 60},
    "f_avoid_open30": {"avoid_open_minutes": 30},
    "f_avoid_close30": {"avoid_close_minutes": 30},
}


def run(job: dict) -> dict:
    req = BacktestRequest(
        instrument=S.INSTRUMENT, timeframe=S.TIMEFRAME, start=S.START, end=S.END,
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
        "name": job["name"], "phase": 8, "group": "filter",
        "params": job["params"], "seconds": round(time.time() - t0, 1), "bars": res.bars,
        "all": S.metrics(trades),
        "is": S.metrics([t for t in trades if t["entryTime"] < S.SPLIT]),
        "oos": S.metrics([t for t in trades if t["entryTime"] >= S.SPLIT]),
        "extras": S.extras(trades), "trades": trades,
    }
    (S.OUT / f"{job['name']}.json").write_text(json.dumps(out))
    return {"name": job["name"], "trades": out["all"]["trades"], "net": out["all"]["net"],
            "pf": out["all"]["profitFactor"], "mdd": out["all"]["maxDD"],
            "oos_net": out["oos"]["net"], "seconds": out["seconds"]}


if __name__ == "__main__":
    jobs = [{"name": n, "params": {**S.BASE, **BEST, **v}} for n, v in VARIANTS.items()]
    print(f"{len(jobs)} filter variants", flush=True)
    with ProcessPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(run, j): j for j in jobs}
        for fut in as_completed(futs):
            try:
                r = fut.result()
                print(f"{r['name']:22s} n={r['trades']:5d} net={r['net']:10.2f} "
                      f"PF={r['pf']} DD={r['mdd']:9.2f} OOS={r['oos_net']:9.2f} "
                      f"({r['seconds']}s)", flush=True)
            except Exception as exc:
                print(f"[fail] {futs[fut]['name']}: {exc}", flush=True)
