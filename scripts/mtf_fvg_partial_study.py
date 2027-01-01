"""mtf_fvg_partial_study — the 12 exit configurations + revalidation runs.

    PYTHONPATH=$PWD python3 scripts/mtf_fvg_partial_study.py

Baseline entry rules (unchanged): deepest M5 FVG, M1 FVG limit at 50%,
opposite-FVG invalidation, max 3 trades/day, existing FVG reuse, 2 contracts.
Only the exit management changes from one configuration to the next.
"""
from __future__ import annotations

import csv
import json
import math
import statistics as _st
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.backtesting.engine import BacktestEngine, BacktestRequest  # noqa: E402
from backend.execution.config import ExecutionConfig  # noqa: E402

NY = ZoneInfo("America/New_York")
OUT = ROOT / "results" / "mtf_fvg_partial_study"
OUT.mkdir(parents=True, exist_ok=True)
START, END, SPLIT = 1695182400, 1789704000, 1751256000
INITIAL = 10_000.0

BASE = {"fvg_mode": "deepest", "entry_method": "fvg_limit", "invalidation": "opposite",
        "limit_level": "mid", "swing_length": 3, "sl_buffer_ticks": 0,
        "trade_start": "09:30", "trade_end": "16:00", "limit_expiry_bars": 60}

# name -> (final TP in R, partial (r, fraction) or None, break even in R or None)
CONFIGS = {
    "A_tp1R":      (1.0, None, None),
    "B_tp1.5R":    (1.5, None, None),
    "C_tp2R":      (2.0, None, None),
    "D_be1R_tp2R": (2.0, None, 1.0),
    "E_tp1_2R":    (2.0, (1.0, 0.5), None),
    "F_tp1_be_2R": (2.0, (1.0, 0.5), 1.0),
    "G_tp05_be_2R": (2.0, (0.5, 0.5), 0.5),
    "H_tp1_be_3R": (3.0, (1.0, 0.5), 1.0),
    "I_tp1_be_5R": (5.0, (1.0, 0.5), 1.0),
    "J_tp15_be_3R": (3.0, (1.5, 0.5), 1.5),
    "K_tp1_3R":    (3.0, (1.0, 0.5), None),
    "L_tp1_5R":    (5.0, (1.0, 0.5), None),
}


def _day(ts: int) -> str:
    return datetime.fromtimestamp(ts, NY).strftime("%Y-%m-%d")


def stats(trades: list[dict]) -> dict:
    n = len(trades)
    if not n:
        return {"trades": 0}
    dollars = [t["dollars"] for t in trades]
    wins = [d for d in dollars if d > 0]
    losses = [-d for d in dollars if d <= 0]
    net = sum(dollars)
    gp, gl = sum(wins), sum(losses)
    eq = peak = INITIAL
    dd = 0.0
    for d in dollars:
        eq += d
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    rs = [t.get("rMultiple") or 0.0 for t in trades]
    mu = _st.fmean(dollars)
    sd = _st.stdev(dollars) if n > 1 else 0.0
    days = defaultdict(float)
    for t in trades:
        days[_day(t["exitTime"])] += t["dollars"]
    rets = [v / INITIAL for v in days.values()]
    sharpe = None
    if len(rets) >= 20:
        m, s = _st.fmean(rets), _st.pstdev(rets)
        sharpe = m / s * math.sqrt(252) if s else None
    streak = best = 0
    for d in dollars:
        streak = streak + 1 if d <= 0 else 0
        best = max(best, streak)
    partials = sum(1 for t in trades if any(e["reason"].startswith("partial")
                                            for e in (t.get("exits") or [])))
    exits = sum(len(t.get("exits") or []) for t in trades)
    tp2 = sum(1 for t in trades if (t.get("exits") or [{}])[-1]["reason"] == "take_profit")
    sl_full = sum(1 for t in trades if (t.get("exits") or [{}])[-1]["reason"] == "stop_loss"
                  and not any(e["reason"].startswith("partial") for e in (t.get("exits") or [])))
    be_after = sum(1 for t in trades if t.get("breakEvenTime")
                   and (t.get("exits") or [{}])[-1]["reason"] == "stop_loss")
    sl_after_partial = sum(1 for t in trades if (t.get("exits") or [{}])[-1]["reason"] == "stop_loss"
                           and any(e["reason"].startswith("partial") for e in (t.get("exits") or []))
                           and not t.get("breakEvenTime"))
    return {
        "trades": n, "entries": n, "exits": exits, "partials": partials,
        "tp1Rate": round(partials / n, 4), "tp2Rate": round(tp2 / n, 4),
        "fullSlRate": round(sl_full / n, 4), "beAfterTp1Rate": round(be_after / n, 4),
        "slAfterTp1Rate": round(sl_after_partial / n, 4),
        "winRate": round(len(wins) / n, 4), "gross": round(sum(t.get("grossDollars", 0) for t in trades), 2),
        "net": round(net, 2), "profitFactor": round(gp / gl, 4) if gl else None,
        "maxDD": round(dd, 2), "avgR": round(_st.fmean(rs), 4),
        "tStat": round(mu / (sd / math.sqrt(n)), 2) if sd else 0.0,
        "sharpe": round(sharpe, 3) if sharpe is not None else None,
        "recovery": round(net / dd, 3) if dd else None,
        "maxConsecLosses": best,
        "commission": round(sum(t.get("commission", 0.0) for t in trades), 2),
    }


def run(job: dict) -> dict:
    partial = job["partial"]
    exec_cfg = ExecutionConfig(
        initial_balance=INITIAL,
        partial_targets=[partial] if partial else [],
        breakeven_at_r=job["breakeven"],
    )
    req = BacktestRequest(instrument="MNQ", timeframe="1m", start=START, end=END,
                          strategy_id=job["strategy"],
                          strategy_params=job["params"], execution=exec_cfg)
    t0 = time.time()
    res = BacktestEngine(req, collect_visuals=False).run()
    trades = []
    for t in res.trades:
        trades.append({
            "entryTime": t["entryTime"], "exitTime": t["exitTime"], "direction": t["direction"],
            "dollars": t["dollars"], "grossDollars": t.get("grossDollars", t["dollars"]),
            "commission": t.get("commission", 0.0), "rMultiple": t.get("rMultiple"),
            "exitReason": t.get("exitReason"), "exits": t.get("exits", []),
            "breakEvenTime": t.get("breakEvenTime"), "qty": t.get("initialQty", t["qty"]),
            "durationSeconds": t["durationSeconds"],
        })
    monthly = defaultdict(float)
    yearly = defaultdict(float)
    for t in trades:
        d = datetime.fromtimestamp(t["exitTime"], NY)
        monthly[d.strftime("%Y-%m")] += t["dollars"]
        yearly[d.strftime("%Y")] += t["dollars"]
    out = {
        "name": job["name"], "strategy": job["strategy"], "params": job["params"],
        "tp_final_r": job["tp_final"], "partial": partial, "breakeven": job["breakeven"],
        "seconds": round(time.time() - t0, 1), "bars": res.bars,
        "all": stats(trades),
        "is": stats([t for t in trades if t["entryTime"] < SPLIT]),
        "oos": stats([t for t in trades if t["entryTime"] >= SPLIT]),
        "yearly": {k: round(v, 2) for k, v in sorted(yearly.items())},
        "monthly": {k: round(v, 2) for k, v in sorted(monthly.items())},
        "trades": trades,
    }
    (OUT / f"{job['name']}.json").write_text(json.dumps(out))
    a = out["all"]
    return {"name": job["name"], "n": a["trades"], "net": a["net"],
            "pf": a["profitFactor"], "dd": a["maxDD"], "r": a["avgR"],
            "oos": out["oos"].get("net", 0), "secs": out["seconds"]}


def build_jobs() -> list[dict]:
    jobs = []
    base_params = {**BASE, "max_trades_per_day": 3, "fvg_reuse": "existing"}
    for name, (tp, partial, be) in CONFIGS.items():
        jobs.append({"name": name, "strategy": "mtf_fvg_multi_trade",
                     "params": {**base_params, "tp2_r": tp},
                     "tp_final": tp, "partial": partial, "breakeven": be})
    # revalidation of the two previously reported backtests
    jobs.append({"name": "revalid_structure_baseline", "strategy": "mtf_fvg_structure",
                 "params": {**BASE, "tp2_r": 2.0}, "tp_final": 2.0,
                 "partial": (1.0, 0.5), "breakeven": 1.0})
    jobs.append({"name": "revalid_multitrade_cap3", "strategy": "mtf_fvg_multi_trade",
                 "params": {**base_params, "tp2_r": 2.0}, "tp_final": 2.0,
                 "partial": (1.0, 0.5), "breakeven": 1.0})
    return jobs


def main() -> None:
    jobs = build_jobs()
    print(f"{len(jobs)} configurations", flush=True)
    with ProcessPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(run, j): j for j in jobs}
        for fut in as_completed(futs):
            try:
                r = fut.result()
                print(f"{r['name']:26s} n={r['n']:5d} net={r['net']:9.2f} "
                      f"PF={r['pf']} DD={r['dd']:8.2f} R={r['r']:6.3f} "
                      f"OOS={r['oos']:9.2f} ({r['secs']}s)", flush=True)
            except Exception as exc:
                print(f"[fail] {futs[fut]['name']}: {exc}", flush=True)
    rows = []
    for f in sorted(OUT.glob("*.json")):
        d = json.loads(f.read_text())
        rows.append({"name": d["name"], "tp": d["tp_final_r"], "partial": d["partial"],
                     "be": d["breakeven"], **{f"all_{k}": v for k, v in d["all"].items()},
                     **{f"oos_{k}": d["oos"].get(k) for k in ("trades", "net", "profitFactor", "avgR")}})
    if rows:
        keys = []
        for r in rows:
            for k in r:
                if k not in keys:
                    keys.append(k)
        with (OUT / "summary.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)
        print("summary.csv written", flush=True)


if __name__ == "__main__":
    main()
