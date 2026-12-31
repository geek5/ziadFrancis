"""Grille : tendance 15 min × déclencheur (iFVG / FVG / CHoCH) × petit timeframe × TP × risque minimal.

Classement sur 2012-2019 uniquement, lecture sur 2020 → fin des données.

    python mtf_search.py _cache/xau_m1.npz        # → outputs/mtf_search.csv
"""
from __future__ import annotations

import itertools
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

import mtf_entries as mt
from config import CFG
from search_entries import SPLIT, SPREAD, _load, _stats

TFS = ["5min", "3min", "2min", "1min"]
TRIGGERS = ["ifvg", "fvg", "choch"]
TPS = [1.0, 1.5, 2.0, 3.0]
MIN_RISK_BPS = [0, 5, 10]          # risque minimal en points de base du prix (5 bp ≈ 1 $ à 2 000 $)


def job(args):
    cache, tf, trig = args
    m1 = _load(cache)
    t0 = time.time()
    sig = mt.build_signals(m1, tf, trig)
    rows = []
    for tp, mr in itertools.product(TPS, MIN_RISK_BPS):
        # Risque minimal en bp du prix médian : écarte les stops minuscules que le spread rend perdants.
        tr = mt.simulate(m1, sig, tp, SPREAD, CFG.slippage_bps,
                         min_risk=float(m1["Close"].median()) * mr / 1e4)
        row = dict(tf=tf, trigger=trig, tp_r=tp, min_risk_bps=mr, n_signals=len(sig))
        if len(tr):
            st = pd.to_datetime(tr["signal_time"], utc=True)
            row.update(_stats(tr.loc[st < SPLIT, "r_net"], "train"))
            row.update(_stats(tr.loc[st >= SPLIT, "r_net"], "test"))
            row["train_avgR_gross"] = tr.loc[st < SPLIT, "r_gross"].mean()
            row["risk_median"] = tr["risk"].median()
        rows.append(row)
    print(f"  {tf} {trig}: {len(sig):,} signaux [{time.time() - t0:.0f}s]", flush=True)
    return rows


def main(cache, out="outputs/mtf_search.csv", workers=None):
    t0 = time.time()
    jobs = [(cache, tf, trig) for tf in TFS for trig in TRIGGERS]
    rows = []
    with ProcessPoolExecutor(workers or os.cpu_count()) as ex:
        for r in ex.map(job, jobs):
            rows += r
    df = pd.DataFrame(rows)
    Path(out).parent.mkdir(exist_ok=True, parents=True)
    df.to_csv(out, index=False)
    print(f"→ {out} [{time.time() - t0:.0f}s]")
    return df


if __name__ == "__main__":
    main(sys.argv[1], *(sys.argv[2:3]))
