"""mtf_fvg_multi_trade — 12 configurations + the mtf_fvg_structure baseline.

    PYTHONPATH=$PWD python3 scripts/mtf_fvg_multi_trade_study.py

6 daily caps (1, 2, 3, 5, 10, unlimited) x 2 FVG reuse policies + the untouched
baseline of the previous study.  MNQ 1m, 2023-09-20 → 2026-09-18, 2 contracts,
TP1 50% at 1R + break even, TP2 at 2R.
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
OUT = ROOT / "results" / "mtf_fvg_multi_trade"
OUT.mkdir(parents=True, exist_ok=True)
START, END, SPLIT = 1695182400, 1789704000, 1751256000
INITIAL = 10_000.0
BASE = {"fvg_mode": "deepest", "entry_method": "fvg_limit", "invalidation": "opposite",
        "limit_level": "mid", "swing_length": 3, "sl_buffer_ticks": 0,
        "trade_start": "09:30", "trade_end": "16:00", "tp2_r": 2.0}


def _day(ts: int) -> str:
    return datetime.fromtimestamp(ts, NY).strftime("%Y-%m-%d")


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
    days = defaultdict(list)
    for t in trades:
        days[_day(t["entryTime"])].append(t["dollars"])
    day_pnl = [sum(v) for v in days.values()]
    mu = _st.fmean(dollars)
    sd = _st.stdev(dollars) if n > 1 else 0.0
    tstat = mu / (sd / math.sqrt(n)) if sd else 0.0
    daily_rets = [v / INITIAL for v in day_pnl]
    sharpe = None
    if len(daily_rets) >= 20:
        m = _st.fmean(daily_rets)
        s = _st.pstdev(daily_rets)
        sharpe = m / s * math.sqrt(252) if s else None
    streak = best = 0
    for d in dollars:
        streak = streak + 1 if d <= 0 else 0
        best = max(best, streak)
    rs = [t.get("rMultiple") or 0.0 for t in trades]
    return {
        "trades": n,
        "perDay": round(n / len(days), 2),
        "maxPerDay": max(len(v) for v in days.values()),
        "activeDays": len(days),
        "winRate": round(len(wins) / n, 4),
        "net": round(net, 2),
        "grossProfit": round(gp, 2),
        "grossLoss": round(gl, 2),
        "profitFactor": round(gp / gl, 4) if gl else None,
        "maxDD": round(dd, 2),
        "maxDailyLoss": round(min(day_pnl), 2),
        "maxDailyProfit": round(max(day_pnl), 2),
        "expectancyR": round(sum(rs) / n, 4),
        "sharpe": round(sharpe, 3) if sharpe is not None else None,
        "recovery": round(net / dd, 3) if dd else None,
        "maxConsecLosses": best,
        "tStat": round(tstat, 2),
    }


def bucket_hour(ts: int) -> str:
    m = datetime.fromtimestamp(ts, NY).hour * 60 + datetime.fromtimestamp(ts, NY).minute
    edges = [(570, 600, "09:30-10:00"), (600, 630, "10:00-10:30"), (630, 660, "10:30-11:00"),
             (660, 690, "11:00-11:30"), (690, 720, "11:30-12:00"), (720, 780, "12:00-13:00"),
             (780, 840, "13:00-14:00"), (840, 900, "14:00-15:00"), (900, 960, "15:00-16:00")]
    for a, b, label in edges:
        if a <= m < b:
            return label
    return "hors plage"


def breakdown(trades: list[dict]) -> dict:
    by_number: dict[str, list] = defaultdict(list)
    by_prev: dict[str, list] = defaultdict(list)
    by_hour: dict[str, list] = defaultdict(list)
    by_reuse: dict[str, list] = defaultdict(list)
    by_year: dict[str, list] = defaultdict(list)
    by_month: dict[str, float] = defaultdict(float)
    days = defaultdict(list)
    for t in trades:
        days[_day(t["entryTime"])].append(t)
    for day, seq in days.items():
        seq.sort(key=lambda x: x["entryTime"])
        for i, t in enumerate(seq, start=1):
            key = str(i) if i <= 5 else "6+"
            by_number[key].append(t)
    for t in trades:
        meta = t.get("meta") or {}
        by_prev[str(meta.get("prevOutcome", "none"))].append(t)
        by_hour[bucket_hour(t["entryTime"])].append(t)
        by_reuse["new" if meta.get("fvgReusePolicy") == "new" else "existing"].append(t)
        by_year[datetime.fromtimestamp(t["exitTime"], NY).strftime("%Y")].append(t["dollars"])
        by_month[datetime.fromtimestamp(t["exitTime"], NY).strftime("%Y-%m")] += t["dollars"]
    def summ(groups: dict) -> dict:
        out = {}
        for k, v in groups.items():
            ds = [x["dollars"] for x in v]
            wins = [d for d in ds if d > 0]
            losses = [-d for d in ds if d <= 0]
            out[k] = {"trades": len(v), "net": round(sum(ds), 2),
                      "winRate": round(len(wins) / len(v), 4) if v else 0,
                      "profitFactor": round(sum(wins) / sum(losses), 3) if losses and sum(losses) else None,
                      "expectancyR": round(_st.fmean([x.get("rMultiple") or 0 for x in v]), 3)}
        return out
    return {
        "byNumber": summ(by_number), "byPrevOutcome": summ(by_prev),
        "byHour": summ(by_hour), "byReuse": summ(by_reuse),
        "byYear": {k: round(sum(v), 2) for k, v in sorted(by_year.items())},
        "byMonth": {k: round(v, 2) for k, v in sorted(by_month.items())},
    }


def run(job: dict) -> dict:
    name, params, strategy = job["name"], job["params"], job["strategy"]
    req = BacktestRequest(
        instrument="MNQ", timeframe="1m", start=START, end=END, strategy_id=strategy,
        strategy_params=params,
        execution=ExecutionConfig(initial_balance=INITIAL, partial_targets=[(1.0, 0.5)],
                                  breakeven_at_r=1.0),
    )
    t0 = time.time()
    res = BacktestEngine(req, collect_visuals=False).run()
    trades = [{
        "entryTime": t["entryTime"], "exitTime": t["exitTime"], "direction": t["direction"],
        "dollars": t["dollars"], "grossDollars": t.get("grossDollars", t["dollars"]),
        "rMultiple": t.get("rMultiple"), "durationSeconds": t["durationSeconds"],
        "exitReason": t.get("exitReason"), "exitDetail": t.get("exitDetail"),
        "meta": t.get("meta", {}),
    } for t in res.trades]
    out = {
        "name": name, "strategy": strategy, "params": params,
        "seconds": round(time.time() - t0, 1), "bars": res.bars,
        "all": metrics(trades),
        "is": metrics([t for t in trades if t["entryTime"] < SPLIT]),
        "oos": metrics([t for t in trades if t["entryTime"] >= SPLIT]),
        "breakdown": breakdown(trades),
        "trades": trades,
    }
    (OUT / f"{name}.json").write_text(json.dumps(out))
    a, o = out["all"], out["oos"]
    return {"name": name, "n": a["trades"], "net": a["net"], "pf": a["profitFactor"],
            "dd": a["maxDD"], "oos": o.get("net", 0), "t": a["tStat"], "secs": out["seconds"]}


def jobs() -> list[dict]:
    out = [{"name": "baseline_structure", "strategy": "mtf_fvg_structure", "params": dict(BASE)}]
    for cap in (1, 2, 3, 5, 10, 0):
        for reuse in ("new", "existing"):
            label = "unlimited" if cap == 0 else str(cap)
            out.append({
                "name": f"cap{label}__{reuse}", "strategy": "mtf_fvg_multi_trade",
                "params": {**BASE, "max_trades_per_day": cap, "fvg_reuse": reuse},
            })
    return out


def main() -> None:
    js = jobs()
    print(f"{len(js)} configurations", flush=True)
    with ProcessPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(run, j): j for j in js}
        for fut in as_completed(futs):
            try:
                r = fut.result()
                print(f"{r['name']:24s} n={r['n']:5d} net={r['net']:10.2f} "
                      f"PF={str(r['pf']):>6s} DD={r['dd']:9.2f} OOS={r['oos']:10.2f} "
                      f"t={r['t']:5.2f} ({r['secs']}s)", flush=True)
            except Exception as exc:
                print(f"[fail] {futs[fut]['name']}: {exc}", flush=True)
    rows = []
    for f in sorted(OUT.glob("*.json")):
        d = json.loads(f.read_text())
        rows.append({"name": d["name"], **{f"all_{k}": v for k, v in d["all"].items()},
                     **{f"is_{k}": d["is"].get(k) for k in ("trades", "net", "profitFactor", "maxDD", "tStat")},
                     **{f"oos_{k}": d["oos"].get(k) for k in ("trades", "net", "profitFactor", "maxDD", "tStat")}})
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
