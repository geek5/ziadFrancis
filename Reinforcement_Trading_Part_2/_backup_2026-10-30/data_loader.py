from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

OHLCV = ["Open", "High", "Low", "Close", "Volume"]


def _standardize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Normalise les noms de colonnes OHLCV (espaces, casse) vers Open/High/Low/Close/Volume."""
    df = df.copy()
    df.columns = [c.strip() for c in df.columns]

    # Gère les petites variations de casse ou les espaces accidentels en fin de nom.
    mapping = {}
    for c in df.columns:
        low = c.lower().strip()
        if low == "open": mapping[c] = "Open"
        if low == "high": mapping[c] = "High"
        if low == "low": mapping[c] = "Low"
        if low == "close": mapping[c] = "Close"
        if low == "volume": mapping[c] = "Volume"
    return df.rename(columns=mapping)


def load_mt_ohlcv_csv(
    path: str | Path,
    time_col: str = "Time (EET)",
    source_tz: str = "Europe/Helsinki",
    timestamp_is_bar_open: bool = True,
    bar_duration: str = "1min",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    max_days_for_demo: Optional[int] = None,
) -> pd.DataFrame:
    """Charge un CSV OHLCV MT4/MT5 avec une colonne d'heure broker du type 'Time (EET)'.

    Retourne un DataFrame avec fuseau horaire, indexé par l'heure de CLÔTURE des barres (heure broker/serveur).
    Les exports MT4/MT5 horodatent généralement les bougies à leur ouverture ; quand
    timestamp_is_bar_open=True, l'index est décalé vers l'avant de bar_duration.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"CSV not found: {path}. Put your file there or change CFG.csv_path."
        )

    df = pd.read_csv(path)
    df = _standardize_columns(df)

    if time_col not in df.columns:
        # Repli robuste : cherche une colonne dont le nom commence par Time.
        candidates = [c for c in df.columns if c.lower().startswith("time")]
        if not candidates:
            raise ValueError(f"Could not find time column '{time_col}'. Columns: {df.columns.tolist()}")
        time_col = candidates[0]

    missing = [c for c in OHLCV if c not in df.columns]
    if missing:
        raise ValueError(f"Missing OHLCV columns: {missing}. Columns found: {df.columns.tolist()}")

    # Conversion numérique, robuste aux espaces accidentels.
    for c in OHLCV:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    # Le format habituel est 2020.01.09 01:00:00.
    ts = pd.to_datetime(df[time_col].astype(str).str.strip(), errors="coerce", format="%Y.%m.%d %H:%M:%S")
    if ts.isna().mean() > 0.01:
        # Repli plus souple.
        ts = pd.to_datetime(df[time_col].astype(str).str.strip(), errors="coerce")

    df = df.loc[~ts.isna()].copy()
    ts = ts.loc[~ts.isna()]

    # Localise l'heure broker/serveur. Une ambiguïté liée à l'heure d'été peut survenir ; repli sécurisé.
    try:
        idx = ts.dt.tz_localize(source_tz, ambiguous="infer", nonexistent="shift_forward")
    except Exception:
        idx = ts.dt.tz_localize(source_tz, ambiguous=True, nonexistent="shift_forward")

    idx = pd.DatetimeIndex(idx, name="Time")
    if timestamp_is_bar_open:
        bar_delta = pd.to_timedelta(bar_duration)
        if bar_delta <= pd.Timedelta(0):
            raise ValueError(f"bar_duration must be positive, got {bar_duration!r}")
        idx = idx + bar_delta

    df.index = idx
    df = df[OHLCV].sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    df["Volume"] = df["Volume"].fillna(0.0)

    # Filtres de cohérence de base (High/Low doivent encadrer Open et Close).
    df = df[(df["High"] >= df[["Open", "Close"]].max(axis=1)) &
            (df["Low"] <= df[["Open", "Close"]].min(axis=1))]

    if start_date:
        df = df.loc[pd.Timestamp(start_date, tz=source_tz):]
    if end_date:
        df = df.loc[:pd.Timestamp(end_date, tz=source_tz)]

    if max_days_for_demo is not None and len(df):
        last = df.index.max()
        first = last - pd.Timedelta(days=max_days_for_demo)
        df = df.loc[first:last]

    return df


def resample_ohlcv(df: pd.DataFrame, rule: str = "5min") -> pd.DataFrame:
    """Rééchantillonne l'OHLCV en conservant l'index avec fuseau horaire."""
    out = df.resample(rule, label="right", closed="right").agg({
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
    })
    return out.dropna(subset=["Open", "High", "Low", "Close"])


def describe_data(df: pd.DataFrame) -> pd.DataFrame:
    """Petit tableau récapitulatif pour vérifier les données dans un notebook."""
    if df.empty:
        return pd.DataFrame({"value": []})
    diffs = df.index.to_series().diff().dropna()
    return pd.DataFrame({
        "value": {
            "rows": len(df),
            "start": str(df.index.min()),
            "end": str(df.index.max()),
            "timezone": str(df.index.tz),
            "median_spacing": str(diffs.median()) if len(diffs) else "NA",
            "missing_ohlc_rows": int(df[["Open", "High", "Low", "Close"]].isna().any(axis=1).sum()),
            "duplicated_timestamps": int(df.index.duplicated().sum()),
            "min_close": float(df["Close"].min()),
            "max_close": float(df["Close"].max()),
        }
    })


def split_train_val_test(df: pd.DataFrame, train_frac=0.60, val_frac=0.20, embargo_bars=200):
    """Split temporel avec écarts d'embargo optionnels.

    Les valeurs par défaut correspondent à ProjectConfig. embargo_bars retire ce nombre de barres de chaque
    côté de chaque frontière de split pour empêcher les features basées sur des EWM de transporter
    de l'information de la période d'entraînement vers les observations de val/test.
    """
    n = len(df)
    # Frontières des segments, puis retrait de l'embargo de chaque côté
    train_end = int(n * train_frac)
    val_end = int(n * (train_frac + val_frac))
    train = df.iloc[:max(train_end - embargo_bars, 0)]
    val = df.iloc[min(train_end + embargo_bars, n):max(val_end - embargo_bars, 0)]
    test = df.iloc[min(val_end + embargo_bars, n):]
    return train, val, test


def make_walk_forward_folds(
    df: pd.DataFrame,
    n_folds: int = 5,
    test_frac: float = 0.15,
    embargo_bars: int = 200,
    anchored: bool = True,
):
    """Folds walk-forward glissants / ancrés avec un segment de test final scellé.

    Les ``test_frac`` dernières lignes sont réservées comme holdout scellé.  Quand
    ``test_frac == 1 - train_frac - val_frac``, ce holdout est le *même*
    segment que celui retourné comme ``test`` par :func:`split_train_val_test` (même
    index de départ et même embargo) : un modèle produit par l'un ou l'autre schéma est donc jugé
    sur exactement les mêmes données intactes.

    La région de « développement » restante est découpée en ``n_folds + 1`` blocs égaux.
    Le fold ``k`` (1‥n_folds) valide sur le bloc ``k`` et s'entraîne sur les blocs
    précédents::

        anchored=True   → train = blocks[0 … k-1]   (fenêtre croissante)
        anchored=False  → train = block  [k-1]       (fenêtre glissante de taille fixe)

    ``embargo_bars`` barres sont retirées de chaque côté de chaque frontière train/val afin que
    les features basées sur des EWM ne puissent pas faire fuiter d'information à travers la coupure.

    Paramètres
    ----------
    df : DataFrame
        Features en ordre chronologique (sortie de prepare_feature_frame).
    n_folds, test_frac, embargo_bars, anchored
        Voir :class:`config.ProjectConfig`.

    Retourne
    --------
    folds : list[tuple[DataFrame, DataFrame]]
        ``[(train_0, val_0), (train_1, val_1), …]`` en ordre chronologique.
    test : DataFrame
        Le segment de test final scellé (jamais utilisé pour l'entraînement ni la sélection).
    """
    if n_folds < 1:
        raise ValueError(f"n_folds must be >= 1, got {n_folds}")

    n = len(df)
    # Test scellé : final, après embargo ; le reste forme la zone de développement
    test_start = int(n * (1.0 - test_frac))
    test = df.iloc[min(test_start + embargo_bars, n):]
    dev = df.iloc[:test_start]
    m = len(dev)

    # Découpage de la zone de développement en blocs égaux
    n_blocks = n_folds + 1
    block = m // n_blocks
    if block <= 2 * embargo_bars:
        raise ValueError(
            f"Walk-forward block size ({block} bars) is too small for an embargo "
            f"of {embargo_bars} bars. Reduce n_folds/embargo or use more data."
        )

    folds: list[tuple[pd.DataFrame, pd.DataFrame]] = []
    for k in range(1, n_folds + 1):
        # Fold k : validation sur le bloc k, entraînement sur les blocs précédents
        val_start = k * block
        # Le dernier fold absorbe les barres restantes pour ne perdre aucune donnée de développement.
        val_end = (k + 1) * block if k < n_folds else m
        train_start = 0 if anchored else (k - 1) * block
        train_end = val_start

        train = dev.iloc[train_start:max(train_end - embargo_bars, train_start)]
        val = dev.iloc[min(val_start + embargo_bars, m):val_end]
        folds.append((train, val))

    return folds, test


def make_sliding_folds(
    df: pd.DataFrame,
    train_years: float = 5.0,
    val_months: int = 6,
    test_months: int = 6,
    step_months: int = 6,
    embargo_bars: int = 200,
):
    """Walk-forward glissant train / val / test avec des fenêtres de durée calendaire.

    Simule un ré-entraînement périodique.  Chaque fold est::

        train = [t0,            t0 + train_years)
        val   = [train_end,     + val_months)     ← sélection du checkpoint
        test  = [val_end,       + test_months)    ← VRAI hors-échantillon

    puis ``t0`` avance de ``step_months`` et toute la fenêtre glisse vers l'avant.
    Avec ``step_months == test_months``, les fenêtres de test sont contiguës : les mettre
    bout à bout donne un historique hors-échantillon continu — exactement le workflow réel
    « ré-entraîner tous les step_months, trader les test_months suivants ».

    ``embargo_bars`` barres sont purgées au DÉBUT des fenêtres val et test pour que les
    features basées sur des EWM ne puissent pas déborder du segment précédent.

    Retourne
    --------
    list[tuple[DataFrame, DataFrame, DataFrame]]
        ``[(train, val, test), …]`` en ordre chronologique.  Seuls les folds dont la
        fenêtre de test complète tient dans les données sont retournés : chaque fold est
        donc un triplet train / val / test complet.
    """
    if df.empty:
        return []

    idx = df.index
    start, end = idx.min(), idx.max()
    train_off = pd.DateOffset(months=int(round(train_years * 12)))
    # Durées calendaires de chaque fenêtre
    val_off = pd.DateOffset(months=val_months)
    test_off = pd.DateOffset(months=test_months)
    step_off = pd.DateOffset(months=step_months)

    folds: list[tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]] = []
    t0 = start
    while True:
        val_start = t0 + train_off
        test_start = val_start + val_off
        test_end = test_start + test_off
        if test_end > end:
            break  # exige une fenêtre de test complète ; on s'arrête quand elle ne tient plus

        # Positions des frontières (début train, début val, début test, fin test)
        a = int(idx.searchsorted(t0, side="left"))
        b = int(idx.searchsorted(val_start, side="left"))
        c = int(idx.searchsorted(test_start, side="left"))
        d = int(idx.searchsorted(test_end, side="left"))

        # Embargo : retiré en fin de train, au début de val et au début de test
        train = df.iloc[a:max(b - embargo_bars, a)]
        val = df.iloc[min(b + embargo_bars, c):c]
        test = df.iloc[min(c + embargo_bars, d):d]

        if len(train) and len(val) and len(test):
            folds.append((train, val, test))

        t0 = t0 + step_off
        if t0 + train_off >= end:
            break  # la prochaine fenêtre d'entraînement dépasserait les données

    return folds
