"""mtf_fvg_structure — the 16 configurations of the protocol.

    PYTHONPATH=$PWD python3 scripts/mtf_fvg_structure_study.py

4 FVG selections x 2 entry methods x 2 invalidation modes, same data, same
execution rules (2 contracts, TP1 50% at 1R + break even, TP2 at 2R).
Results: ``results/mtf_fvg_structure/<name>.json`` + summary CSV.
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
OUT = ROOT / "results" / "mtf_fvg_structure"
OUT.mkdir(parents=True, exist_ok=True)

START, END = 1695182400, 1789704000            # 2023-09-20 → 2026-09-18
SPLIT = 1751256000                             # 2025-06-30
INITIAL = 10_000.0

MODES = ["first", "deepest", "independent", "merged"]
ENTRIES = ["direct", "fvg_limit"]
INVALIDATIONS = ["opposite", "opposite_c3"]


def metrics(trades: list[dict]) -> dict:
    n = len(trades)
    if not n:
        return {"trades": 0}
    dollars = [t["dollars"] for t in trades]
    wins = [d for d in dollars if d > 0]
    losses = [-d for d in dollars if d <= 0]
    net = sum(dollars)
    gp, gl = sum(wins), sum(losses)
    eq = INITIAL
    peak = INITIAL
    dd = 0.0
    for d in dollars:
        eq += d
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    rs = [t.get("rMultiple") or 0.0 for t in trades]
    per_day = defaultdict(float)
    for t in trades:
        per_day[datetime.fromtimestamp(t["exitTime"], NY).strftime("%Y-%m-%d")] += t["dollars"]
    rets = [v / INITIAL for v in per_day.values()]
    sharpe = None
    if len(rets) >= 20:
        mu = _st.fmean(rets)
        sd = _st.pstdev(rets)
        if sd > 0:
            sharpe = mu / sd * math.sqrt(252)
    cur = best = 0
    for d in dollars:
        cur = cur + 1 if d <= 0 else 0
        best = max(best, cur)
    days = len({datetime.fromtimestamp(t["entryTime"], NY).date() for t in trades})
    return {
        "trades": n,
        "long": sum(1 for t in trades if t["direction"] == "long"),
        "short": sum(1 for t in trades if t["direction"] == "short"),
        "perDay": round(n / max(1, days), 2),
        "winRate": round(len(wins) / n, 4),
        "net": round(net, 2),
        "grossProfit": round(gp, 2),
        "grossLoss": round(gl, 2),
        "profitFactor": round(gp / gl, 4) if gl else None,
        "maxDD": round(dd, 2),
        "expectancyR": round(sum(rs) / n, 4),
        "sharpe": round(sharpe, 3) if sharpe is not None else None,
        "avgRiskPoints": round(_st.fmean([abs(t["entryPrice"] - t["stopLoss"]) for t in trades]), 2),
        "tp1Rate": round(sum(1 for t in trades if (t.get("meta") or {}).get("partial_1.0")) / n, 4),
        "tp2Rate": round(sum(1 for t in trades if "take_profit" in (t.get("exitDetail") or "")) / n, 4),
        "beRate": round(sum(1 for t in trades if (t.get("meta") or {}).get("break_even_done")) / n, 4),
        "slRate": round(sum(1 for t in trades if t["exitReason"] == "stop_loss"
                             and not (t.get("meta") or {}).get("partial_1.0")) / n, 4),
        "maxConsecLosses": best,
        "avgDurationMin": round(_st.fmean([t["durationSeconds"] for t in trades]) / 60, 1),
    }


def run(job: dict) -> dict:
    name, params = job["name"], job["params"]
    req = BacktestRequest(
        instrument="MNQ", timeframe="1m", start=START, end=END,
        strategy_id="mtf_fvg_structure", strategy_params=params,
        execution=ExecutionConfig(initial_balance=INITIAL,
                                  partial_targets=[(1.0, 0.5)], breakeven_at_r=1.0),
    )
    t0 = time.time()
    res = BacktestEngine(req, collect_visuals=False).run()
    trades = [{
        "entryTime": t["entryTime"], "exitTime": t["exitTime"],
        "direction": t["direction"], "dollars": t["dollars"],
        "grossDollars": t.get("grossDollars", t["dollars"]),
        "rMultiple": t.get("rMultiple"), "durationSeconds": t["durationSeconds"],
        "exitReason": t.get("exitReason"), "exitDetail": t.get("exitDetail"),
        "entryPrice": t["entryPrice"], "stopLoss": t["stopLoss"],
        "takeProfit": t["takeProfit"], "meta": t.get("meta", {}),
    } for t in res.trades]
    monthly = defaultdict(float)
    for t in trades:
        monthly[datetime.fromtimestamp(t["exitTime"], NY).strftime("%Y-%m")] += t["dollars"]
    ignored = defaultdict(int)
    for ig in res.ignored:
        ignored[ig.get("reason", "?")] += 1
    out = {
        "name": name, "params": params, "seconds": round(time.time() - t0, 1),
        "bars": res.bars,
        "all": metrics(trades),
        "is": metrics([t for t in trades if t["entryTime"] < SPLIT]),
        "oos": metrics([t for t in trades if t["entryTime"] >= SPLIT]),
        "monthly": {k: round(v, 2) for k, v in sorted(monthly.items())},
        "ignored": dict(sorted(ignored.items(), key=lambda kv: -kv[1])[:12]),
        "trades": trades,
    }
    (OUT / f"{name}.json").write_text(json.dumps(out))
    return {"name": name, "trades": out["all"]["trades"], "net": out["all"]["net"],
            "pf": out["all"]["profitFactor"], "dd": out["all"]["maxDD"],
            "oos": out["oos"]["net"], "secs": out["seconds"]}


def build_jobs() -> list[dict]:
    jobs = []
    for mode in MODES:
        for entry in ENTRIES:
            for inv in INVALIDATIONS:
                jobs.append({
                    "name": f"{mode}__{entry}__{inv}",
                    "params": {"fvg_mode": mode, "entry_method": entry, "invalidation": inv,
                               "swing_length": 3, "sl_buffer_ticks": 0,
                               "trade_start": "09:30", "trade_end": "16:00",
                               "limit_level": "mid", "tp2_r": 2.0},
                })
    return jobs


def main() -> None:
    jobs = build_jobs()
    print(f"{len(jobs)} configurations", flush=True)
    with ProcessPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(run, j): j for j in jobs}
        for fut in as_completed(futs):
            try:
                r = fut.result()
                print(f"{r['name']:40s} n={r['trades']:4d} net={r['net']:9.2f} "
                      f"PF={r['pf']} DD={r['dd']:8.2f} OOS={r['oos']:9.2f} ({r['secs']}s)",
                      flush=True)
            except Exception as exc:
                print(f"[fail] {futs[fut]['name']}: {exc}", flush=True)
    # summary CSV
    rows = []
    for f in sorted(OUT.glob("*.json")):
        d = json.loads(f.read_text())
        rows.append({"name": d["name"], **{f"all_{k}": v for k, v in d["all"].items()},
                     **{f"oos_{k}": v for k, v in d["oos"].items() if k in ("trades", "net", "profitFactor", "maxDD", "expectancyR")}})
    if rows:
        keys = list(rows[0].keys())
        for r in rows[1:]:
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
