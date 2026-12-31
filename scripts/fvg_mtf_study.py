"""FVG 5m + CHoCH 1m study — runs every configuration of the protocol.

    PYTHONPATH=$PWD python3 scripts/fvg_mtf_study.py 1 2 3

Phases
------
1  baselines (fresh / touched × RR 1:1 / 1:2)
2  one filter at a time against each baseline
3  combinations of the filters that paid off in phase 2
4  out-of-sample validation: derived from the same runs, trades split by date
   (never a separate optimisation on OOS data)
5  parameter sensitivity (swing length, waiting time)

Results are stored in ``results/fvg_mtf_study/<name>.json``.  All the runs use
the same historical data (MNQ 1m, 2023-09-20 → 2026-09-18), the same execution
rules (commission and slippage from the instrument spec) and 1 contract.
"""
from __future__ import annotations

import json
import math
import statistics as _st
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.backtesting.engine import BacktestEngine, BacktestRequest  # noqa: E402
from backend.execution.config import ExecutionConfig  # noqa: E402

NY = ZoneInfo("America/New_York")
OUT = ROOT / "results" / "fvg_mtf_study"
OUT.mkdir(parents=True, exist_ok=True)

INSTRUMENT = "MNQ"
TIMEFRAME = "1m"
START = 1695182400          # 2023-09-20 00:00 NY
END = 1789704000            # 2026-09-18
SPLIT = 1751256000          # 2025-06-30 00:00 NY  (IS avant, OOS après)
INITIAL_BALANCE = 10_000.0

BASE = {
    "swing_length": 2, "min_fvg_points": 0.0, "sl_buffer_ticks": 0,
    "require_sweep": False, "displacement": "none", "displacement_atr": 1.0,
    "max_wait_minutes": 0, "use_htf_bias": False, "session": "all",
    "risk_per_trade": 0.0, "max_trades_per_fvg": 1, "max_positions": 1,
    "fvg_timeframe": "5m", "choch_timeframe": "1m", "htf_timeframe": "15m",
}


# ── metrics ───────────────────────────────────────────────────────────────
def _day(ts: int) -> str:
    return datetime.fromtimestamp(ts, NY).strftime("%Y-%m-%d")


def metrics(trades: list[dict], initial: float = INITIAL_BALANCE) -> dict:
    n = len(trades)
    if n == 0:
        return {"trades": 0, "net": 0.0, "winRate": 0.0, "profitFactor": None,
                "maxDD": 0.0, "expectancyR": 0.0, "avgTrade": 0.0, "sharpe": None,
                "sortino": None, "recovery": None, "maxConsecLosses": 0,
                "maxConsecWins": 0, "avgDurationMin": 0.0, "grossProfit": 0.0,
                "grossLoss": 0.0, "wins": 0, "losses": 0}
    wins = [t for t in trades if t["dollars"] > 0]
    losses = [t for t in trades if t["dollars"] <= 0]
    gp = sum(t["grossDollars"] for t in wins)
    gl = -sum(t["grossDollars"] for t in losses)
    net = sum(t["dollars"] for t in trades)

    eq = initial
    peak = initial
    mdd = 0.0
    for t in trades:
        eq += t["dollars"]
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)

    per_day: dict[str, float] = {}
    for t in trades:
        k = _day(t["exitTime"])
        per_day[k] = per_day.get(k, 0.0) + t["dollars"]
    rets = [v / initial for v in per_day.values()]
    sharpe = sortino = None
    if len(rets) >= 20:
        mu = _st.fmean(rets)
        sd = _st.pstdev(rets)
        if sd > 0:
            sharpe = mu / sd * math.sqrt(252)
        neg = [r for r in rets if r < 0]
        if neg:
            dsd = math.sqrt(sum(r * r for r in neg) / len(neg))
            if dsd > 0:
                sortino = mu / dsd * math.sqrt(252)

    streak_l = streak_w = 0
    for t in trades:
        if t["dollars"] <= 0:
            streak_l += 1
            streak_w = 0
        else:
            streak_w += 1
            streak_l = 0
        if t["dollars"] <= 0:
            mcl = 0
        else:
            mcl = 0
    # real max consecutive streaks
    cur_w = cur_l = 0
    max_w = max_l = 0
    for t in trades:
        if t["dollars"] > 0:
            cur_w += 1
            cur_l = 0
        else:
            cur_l += 1
            cur_w = 0
        max_w = max(max_w, cur_w)
        max_l = max(max_l, cur_l)

    rs = [t.get("rMultiple") for t in trades if t.get("rMultiple") is not None]
    return {
        "trades": n, "wins": len(wins), "losses": len(losses),
        "winRate": round(len(wins) / n, 4),
        "grossProfit": round(gp, 2), "grossLoss": round(gl, 2),
        "net": round(net, 2),
        "profitFactor": round(gp / gl, 4) if gl > 0 else None,
        "maxDD": round(mdd, 2),
        "avgTrade": round(net / n, 2),
        "expectancyR": round(sum(rs) / len(rs), 4) if rs else 0.0,
        "sharpe": round(sharpe, 3) if sharpe is not None else None,
        "sortino": round(sortino, 3) if sortino is not None else None,
        "recovery": round(net / mdd, 3) if mdd > 0 else None,
        "maxConsecLosses": max_l, "maxConsecWins": max_w,
        "avgDurationMin": round(sum(t["durationSeconds"] for t in trades) / n / 60.0, 1),
        "commission": round(sum(t.get("commission", 0.0) for t in trades), 2),
    }


def extras(trades: list[dict]) -> dict:
    """Monthly / direction / session breakdowns."""
    monthly: dict[str, float] = {}
    by_dir: dict[str, dict] = {}
    by_sess: dict[str, dict] = {}
    for t in trades:
        m = _day(t["exitTime"])[:7]
        monthly[m] = round(monthly.get(m, 0.0) + t["dollars"], 2)
        d = by_dir.setdefault(t["direction"], {"trades": 0, "dollars": 0.0, "wins": 0})
        d["trades"] += 1
        d["dollars"] = round(d["dollars"] + t["dollars"], 2)
        d["wins"] += 1 if t["dollars"] > 0 else 0
        s = by_sess.setdefault(t.get("session") or "unknown",
                               {"trades": 0, "dollars": 0.0, "wins": 0})
        s["trades"] += 1
        s["dollars"] = round(s["dollars"] + t["dollars"], 2)
        s["wins"] += 1 if t["dollars"] > 0 else 0
    for grp in (by_dir, by_sess):
        for v in grp.values():
            v["winRate"] = round(v["wins"] / v["trades"], 4) if v["trades"] else 0.0
    return {"monthly": monthly, "byDirection": by_dir, "bySession": by_sess}


# ── one backtest ──────────────────────────────────────────────────────────
def run_config(job: dict) -> dict:
    name, params = job["name"], job["params"]
    path = OUT / f"{name}.json"
    req = BacktestRequest(
        instrument=INSTRUMENT, timeframe=TIMEFRAME, start=START, end=END,
        strategy_id="fvg_choch_mtf", strategy_params=params,
        execution=ExecutionConfig(initial_balance=INITIAL_BALANCE),
    )
    t0 = time.time()
    res = BacktestEngine(req, collect_visuals=False).run()
    trades = [{
        "entryTime": t["entryTime"], "exitTime": t["exitTime"],
        "direction": t["direction"], "dollars": t["dollars"],
        "grossDollars": t.get("grossDollars", t["dollars"]),
        "commission": t.get("commission", 0.0),
        "rMultiple": t.get("rMultiple"), "durationSeconds": t["durationSeconds"],
        "session": t.get("session"), "exitReason": t.get("exitReason"),
        "points": t["points"], "maq": t.get("maePoints"),
    } for t in res.trades]
    is_tr = [t for t in trades if t["entryTime"] < SPLIT]
    oos_tr = [t for t in trades if t["entryTime"] >= SPLIT]
    out = {
        "name": name, "phase": job.get("phase"), "group": job.get("group"),
        "params": params, "seconds": round(time.time() - t0, 1),
        "bars": res.bars,
        "all": metrics(trades),
        "is": metrics(is_tr),
        "oos": metrics(oos_tr),
        "extras": extras(trades),
        "trades": trades,
        "engineStats": {k: res.statistics.get(k) for k in
                        ("trades", "netProfit", "profitFactor", "maxDrawdown",
                         "winRate", "sharpe", "expectancy", "avgR", "payoffRatio",
                         "totalCommission", "byExitReason", "byDirection", "bySession")},
    }
    path.write_text(json.dumps(out))
    return {"name": name, "phase": out["phase"], "group": out["group"],
            "trades": out["all"]["trades"], "net": out["all"]["net"],
            "pf": out["all"]["profitFactor"], "mdd": out["all"]["maxDD"],
            "oos_net": out["oos"]["net"], "oos_pf": out["oos"]["profitFactor"],
            "seconds": out["seconds"]}


# ── the study matrix ──────────────────────────────────────────────────────
BASELINES = {
    "base_fresh_rr1": {"freshness": "fresh", "risk_reward": 1.0},
    "base_fresh_rr2": {"freshness": "fresh", "risk_reward": 2.0},
    "base_touched_rr1": {"freshness": "touched", "risk_reward": 1.0},
    "base_touched_rr2": {"freshness": "touched", "risk_reward": 2.0},
}

FILTERS = {
    "sweep": {"require_sweep": True},
    "disp10": {"displacement": "body_atr", "displacement_atr": 1.0},
    "disp15": {"displacement": "body_atr", "displacement_atr": 1.5},
    "disp20": {"displacement": "body_atr", "displacement_atr": 2.0},
    "dispnewfvg": {"displacement": "new_fvg"},
    "wait5": {"max_wait_minutes": 5},
    "wait10": {"max_wait_minutes": 10},
    "wait15": {"max_wait_minutes": 15},
    "htf": {"use_htf_bias": True},
    "asia": {"session": "asia"},
    "london": {"session": "london"},
    "nyam": {"session": "ny_am"},
}


def build_jobs(phases: set[int]) -> list[dict]:
    jobs: list[dict] = []
    if 1 in phases:
        for name, spec in BASELINES.items():
            jobs.append({"name": name, "phase": 1, "group": "baseline",
                         "params": {**BASE, **spec}})
    if 2 in phases:
        for bname, bspec in BASELINES.items():
            for fname, fspec in FILTERS.items():
                jobs.append({"name": f"{bname}__{fname}", "phase": 2, "group": bname,
                             "params": {**BASE, **bspec, **fspec}})
    if 3 in phases:
        combos = json.loads((OUT / "combos.json").read_text()) if (OUT / "combos.json").exists() else []
        for c in combos:
            jobs.append({"name": c["name"], "phase": 3, "group": "combo",
                         "params": {**BASE, **c["params"]}})
    if 6 in phases:          # the 8 session configurations (re-run after the fix)
        for bname, bspec in BASELINES.items():
            for sess in ("asia", "london"):
                jobs.append({"name": f"{bname}__{sess}", "phase": 2, "group": bname,
                             "params": {**BASE, **bspec, "session": sess}})
    if 5 in phases:
        for name, spec in {
            "sens_swing1": {"swing_length": 1}, "sens_swing3": {"swing_length": 3},
            "sens_swing4": {"swing_length": 4}, "sens_swing5": {"swing_length": 5},
        }.items():
            jobs.append({"name": name, "phase": 5, "group": "sensitivity",
                         "params": {**BASE, "freshness": "fresh", "risk_reward": 1.0, **spec}})
    return jobs


def main() -> None:
    phases = {int(a) for a in sys.argv[1:]} or {1, 2}
    jobs = build_jobs(phases)
    print(f"{len(jobs)} configurations to run", flush=True)
    done = 0
    from concurrent.futures import as_completed
    with ProcessPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(run_config, j): j for j in jobs}
        for fut in as_completed(futs):
            job = futs[fut]
            try:
                r = fut.result()
            except Exception as exc:                      # a worker died: retry once
                print(f"[retry] {job['name']}: {type(exc).__name__}: {exc}", flush=True)
                try:
                    r = run_config(job)
                except Exception as exc2:
                    print(f"[fail ] {job['name']}: {exc2}", flush=True)
                    continue
            done += 1
            pf = f"{r['pf']:.3f}" if r["pf"] else "  -  "
            print(f"[{done:3d}/{len(jobs)}] {r['name']:34s} n={r['trades']:5d} "
                  f"net={r['net']:10.2f} PF={pf} DD={r['mdd']:9.2f} "
                  f"OOS net={r['oos_net']:9.2f} ({r['seconds']}s)", flush=True)


if __name__ == "__main__":
    main()
