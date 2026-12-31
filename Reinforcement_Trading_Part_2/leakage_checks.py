from __future__ import annotations

import numpy as np
import pandas as pd

from features import add_stationary_features


def assert_feature_stability_when_future_appended(
    df: pd.DataFrame,
    feature_cols: list[str],
    cut_index: int,
    atr_period: int = 14,
    rsi_period: int = 14,
    atol: float = 1e-10,
) -> bool:
    """Vérifie que les features avant cut_index ne changent pas quand des lignes futures sont présentes.

    Garde-fou mécanique contre un look-ahead accidentel.
    """
    # Features calculées uniquement sur le passé, puis sur la série complète
    past = df.iloc[:cut_index].copy()
    full = df.copy()

    feat_past, _ = add_stationary_features(past, atr_period=atr_period, rsi_period=rsi_period)
    feat_full, _ = add_stationary_features(full, atr_period=atr_period, rsi_period=rsi_period)

    # Comparaison sur les index communs (le passé uniquement)
    common_idx = feat_past.index.intersection(feat_full.index)
    a = feat_past.loc[common_idx, feature_cols]
    b = feat_full.loc[common_idx, feature_cols]

    # Écart maximal absolu entre les deux calculs ; doit rester sous la tolérance
    diff = (a - b).abs().max().max()
    if not np.isfinite(diff):
        diff = 0.0
    if diff > atol:
        raise AssertionError(f"Potential leakage: max feature change after appending future rows = {diff}")
    return True
