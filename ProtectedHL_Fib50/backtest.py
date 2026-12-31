"""Backtest complet : indicateur → entrées → statistiques pour chaque variante d'entrée
(CFG.entry_modes : limite 50 % / entrée directe) × chaque TP de CFG.tp_r_grid.

    python backtest.py            # résultats dans outputs/
"""
from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

import pandas as pd

from config import CFG
from data import load_m1, make_bars
from protected_hl import run_indicator
from strategy import run_strategy, summarize


def prepare(cfg=CFG):
    """Charge le M1, construit les bougies et exécute l'indicateur (commun à tous les TP)."""
    m1 = load_m1(cfg.data_dir, cfg.start_date, cfg.end_date)
    bars, bar_id = make_bars(m1, cfg.timeframe)
    state, events = run_indicator(bars, cfg.piv_left, cfg.piv_right, cfg.lookback)
    return m1, bars, bar_id, state, events


def backtest(cfg=CFG, prepared=None):
    m1, bars, bar_id, state, events = prepared or prepare(cfg)
    return run_strategy(bars, m1, bar_id, events, tp_r=cfg.tp_r, entry_fib=cfg.entry_fib,
                        entry_mode=cfg.entry_mode, sl_mode=cfg.sl_mode,
                        sl_buffer_atr=cfg.sl_buffer_atr, max_pending_bars=cfg.max_pending_bars,
                        min_risk_atr=cfg.min_risk_atr, spread_bps=cfg.spread_bps,
                        slippage_bps=cfg.slippage_bps)


def main(cfg=CFG, out_dir="outputs"):
    t0 = time.time()
    prepared = prepare(cfg)
    m1, bars, _, _, events = prepared
    print(f"M1 : {len(m1):,} bougies {m1.index.min()} → {m1.index.max()}")
    print(f"{cfg.timeframe} : {len(bars):,} bougies — {len(events):,} niveaux PH/PL "
          f"({events['cause'].value_counts().to_dict()})  [{time.time() - t0:.0f}s]")

    out = Path(out_dir); out.mkdir(exist_ok=True)
    labels = {"fib": f"Limite {cfg.entry_fib:.0%}", "market": "Direct"}
    rows = {}
    sl_labels = {"level": "SL PL/PH", "confirm_candle": "SL bougie conf."}
    for mode in cfg.entry_modes:
        for slm in cfg.sl_modes:
            for tp in cfg.tp_r_grid:
                trades, setups, _ = backtest(replace(cfg, tp_r=tp, entry_mode=mode, sl_mode=slm), prepared)
                trades.to_csv(out / f"trades_{mode}_{slm}_tp{tp:g}R.csv", index=False)
                name = f"{labels[mode]} · {sl_labels[slm]} · TP {tp:g}R"
                rows[name] = summarize(trades)
                print(f"{name} : ordres {setups['status'].value_counts().to_dict()}")
    summary = pd.DataFrame(rows)
    summary.to_csv(out / "summary.csv")
    print(summary.round(3).to_string())
    print(f"Terminé en {time.time() - t0:.0f}s → {out}/")
    return summary


if __name__ == "__main__":
    main()
