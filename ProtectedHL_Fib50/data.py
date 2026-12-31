"""Chargement des CSV M1 Dukascopy et construction des bougies du timeframe de travail."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd


def load_m1(data_dir: str | Path, start_date: Optional[str] = None,
            end_date: Optional[str] = None) -> pd.DataFrame:
    """CSV mensuels ``<marché>_1m_AAAA-MM.csv`` → DataFrame OHLC indexé par l'heure d'OUVERTURE (UTC)."""
    files = sorted(Path(data_dir).glob("*_1m_*.csv"))
    if start_date:
        files = [f for f in files if f.stem[-7:] >= pd.Timestamp(start_date).strftime("%Y-%m")]
    if end_date:
        files = [f for f in files if f.stem[-7:] <= pd.Timestamp(end_date).strftime("%Y-%m")]
    if not files:
        raise FileNotFoundError(f"Aucun fichier *_1m_*.csv dans {data_dir}")
    df = pd.concat((pd.read_csv(f) for f in files), ignore_index=True)
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("time"), utc=True), name="time")
    df = df.rename(columns=str.capitalize)[["Open", "High", "Low", "Close", "Volume"]]
    df = df[~df.index.duplicated(keep="last")].sort_index()
    if start_date:
        df = df.loc[pd.Timestamp(start_date, tz="UTC"):]
    if end_date:
        df = df.loc[:pd.Timestamp(end_date, tz="UTC")]
    return df


def make_bars(m1: pd.DataFrame, timeframe: str) -> tuple[pd.DataFrame, np.ndarray]:
    """Bougies du timeframe (index = heure d'ouverture, comme TradingView) + numéro de bougie de chaque M1.

    Ajoute aussi l'ordre intrabar tiré du M1, utilisé par l'indicateur :
    ``hi_after_lo`` : le plus haut de la bougie est atteint APRÈS son plus bas (≡ f_nHiAfterLo) ;
    ``lo_after_hi`` : le plus bas est atteint APRÈS le plus haut (≡ f_nLoAfterHi).
    """
    key = m1.index.floor(timeframe)
    g = m1.groupby(key)
    bars = pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(),
                         "Low": g["Low"].min(), "Close": g["Close"].last(),
                         "Volume": g["Volume"].sum()})
    bar_id = bars.index.get_indexer(key)

    pos = g.cumcount().to_numpy()
    H = bars["High"].to_numpy()[bar_id]
    L = bars["Low"].to_numpy()[bar_id]
    hit_hi = m1["High"].to_numpy() >= H
    hit_lo = m1["Low"].to_numpy() <= L
    big, small = np.iinfo(np.int64).max, -1
    s = lambda mask, fill: pd.Series(np.where(mask, pos, fill)).groupby(bar_id)
    first_lo, last_lo = s(hit_lo, big).min(), s(hit_lo, small).max()
    first_hi, last_hi = s(hit_hi, big).min(), s(hit_hi, small).max()
    # Comme le Pine : premier M1 qui touche le plus bas, puis un M1 STRICTEMENT plus tard qui touche le plus haut.
    bars["hi_after_lo"] = (last_hi > first_lo).to_numpy()
    bars["lo_after_hi"] = (last_lo > first_hi).to_numpy()

    tr = pd.concat([bars["High"] - bars["Low"], (bars["High"] - bars["Close"].shift()).abs(),
                    (bars["Low"] - bars["Close"].shift()).abs()], axis=1).max(axis=1)
    bars["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    return bars, bar_id
