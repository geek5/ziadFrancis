"""Paramètres de la stratégie Protected High/Low + ordre limite à 50 % de la jambe."""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Tuple


@dataclass
class Config:
    # ── Données ──────────────────────────────────────────────────────────────
    # CSV mensuels de « pine indicateurs/backtest/download_dukascopy.py » (UTC, prix mid).
    data_dir: Path = Path("/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m")
    start_date: Optional[str] = None      # ex. "2018-01-01"
    end_date: Optional[str] = None
    timeframe: str = "15min"              # timeframe du graphique (pivots, PH/PL) ; le M1 sert à l'exécution

    # ── Indicateur (identique au Pine) ──────────────────────────────────────
    piv_left: int = 5
    piv_right: int = 5
    lookback: int = 1500                  # nLookback du Pine

    # ── Ordres ──────────────────────────────────────────────────────────────
    entry_mode: str = "fib"               # "fib" = limite à entry_fib de la jambe ; "market" = entrée directe à la confirmation
    entry_modes: Tuple[str, ...] = ("fib", "market")   # variantes comparées par backtest.py
    # "level"          : SL au PL / PH.
    # "confirm_candle" : SL au plus bas (achat) / plus haut (vente) de la bougie qui a confirmé le PL/PH.
    #                    En mode limite 50 %, l'ordre est sauté si l'entrée tombe sous ce SL.
    sl_mode: str = "level"
    sl_modes: Tuple[str, ...] = ("level", "confirm_candle")
    entry_fib: float = 0.5                # 0.5 = 50 % de la jambe
    tp_r: float = 1.5                     # TP en multiple de R (risque = entrée − SL)
    tp_r_grid: Tuple[float, ...] = (1.0, 1.5)   # valeurs comparées par backtest.py
    sl_buffer_atr: float = 0.0            # marge sous le PL / au-dessus du PH, en ATR(14) ; 0 = pile au niveau
    max_pending_bars: Optional[int] = None  # annule un ordre jamais touché après N bougies (None = jamais)
    min_risk_atr: float = 0.0             # ignore les jambes trop petites (risque < x ATR)

    # ── Coûts (prix mid) ────────────────────────────────────────────────────
    spread_bps: float = 1.0               # ≈ 0,20 $ à 2 000 $/oz, payé une fois par trade
    slippage_bps: float = 0.1             # par côté

    # Niveaux tracés dans le notebook
    fib_levels: Tuple[float, ...] = field(default=(0.0, 0.382, 0.5, 0.618, 0.786, 1.0))


CFG = Config()
