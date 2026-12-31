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


def load_qdb_ohlcv(
    symbol: str = "XAUUSD",
    source: str = "dukascopy_cfd",
    timeframe: str = "1m",
    qdb_module_dir: str | Path | None = None,
    target_tz: str = "Europe/Helsinki",
    timestamp_is_bar_open: bool = True,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    cache_dir: str | Path | None = "data/qdb_cache",
    refresh: bool = False,
) -> pd.DataFrame:
    """Charge des bougies M1 depuis QuestDB (table ``bars_<source>_<tf>_<symbole>``) via ``qdb.py``.

    Même sortie que :func:`load_mt_ohlcv_csv` : colonnes OHLCV, index = heure de CLÔTURE,
    converti dans ``target_tz``.  QuestDB stocke ``ts`` en UTC à l'ouverture de la bougie.
    Le résultat est mis en cache en Parquet dans ``cache_dir`` (``refresh=True`` pour re-télécharger).
    Lecture seule : aucune écriture dans QuestDB.
    """
    import sys

    cache = None
    if cache_dir is not None:
        tag = f"{source}_{timeframe}_{symbol.lower()}_{start_date or 'all'}_{end_date or 'all'}".replace(":", "")
        cache = Path(cache_dir) / f"{tag}.parquet"

    if cache is not None and cache.exists() and not refresh:
        raw = pd.read_parquet(cache)
    else:
        if qdb_module_dir is not None and str(qdb_module_dir) not in sys.path:
            sys.path.insert(0, str(qdb_module_dir))
        try:
            import qdb
        except ImportError as exc:
            raise ImportError(
                f"Module qdb introuvable (CFG.qdb_module_dir = {qdb_module_dir}). "
                "Il est dans « pine indicateurs/lgbm_edge »."
            ) from exc
        table = qdb.bar_table(source=source, symbol=symbol, timeframe=timeframe)
        where = [f"source = '{source}'"]
        if start_date:
            where.append(f"ts >= '{pd.Timestamp(start_date, tz='UTC').strftime('%Y-%m-%dT%H:%M:%S.%fZ')}'")
        if end_date:
            where.append(f"ts < '{pd.Timestamp(end_date, tz='UTC').strftime('%Y-%m-%dT%H:%M:%S.%fZ')}'")
        q = (f"select ts, open, high, low, close, volume from {table} "
             f"where {' and '.join(where)} order by ts")
        print(f"QuestDB : {q}")
        raw = qdb.query(q)  # export Parquet HTTP, horodatages UTC
        if raw.empty:
            raise ValueError(
                f"Aucune bougie dans {table}. Vérifier CFG.qdb_symbol / CFG.qdb_source "
                "(liste : qdb.bar_datasets(source=...))."
            )
        if cache is not None:
            cache.parent.mkdir(parents=True, exist_ok=True)
            raw.to_parquet(cache)
            print(f"QuestDB : {len(raw):,} bougies mises en cache → {cache}")

    df = raw.rename(columns={"open": "Open", "high": "High", "low": "Low",
                             "close": "Close", "volume": "Volume"})
    ts = pd.to_datetime(df["ts"], utc=True)
    idx = pd.DatetimeIndex(ts, name="Time")
    if timestamp_is_bar_open:
        idx = idx + pd.to_timedelta("1min" if timeframe == "1m" else timeframe)
    df.index = idx.tz_convert(target_tz)
    df = df[OHLCV].astype(float).sort_index()
    # Les originaux peuvent contenir plusieurs lignes à la même heure (source_file/source_row).
    df = df[~df.index.duplicated(keep="last")]
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    df["Volume"] = df["Volume"].fillna(0.0)
    df = df[(df["High"] >= df[["Open", "Close"]].max(axis=1)) &
            (df["Low"] <= df[["Open", "Close"]].min(axis=1))]
    return df


def load_dukascopy_dir(
    data_dir: str | Path,
    target_tz: str = "Europe/Helsinki",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> pd.DataFrame:
    """Charge les CSV mensuels écrits par « pine indicateurs/backtest/download_dukascopy.py ».

    Fichiers ``<marché>_1m_AAAA-MM.csv``, colonnes time (UTC, ouverture de la bougie), open, high,
    low, close, volume.  Prix « mid » par défaut dans le script → CFG.price_is_bid = False.
    Même sortie que :func:`load_mt_ohlcv_csv` : index = heure de CLÔTURE dans ``target_tz``.
    """
    data_dir = Path(data_dir)
    files = sorted(data_dir.glob("*_1m_*.csv"))
    if start_date:
        files = [f for f in files if f.stem[-7:] >= pd.Timestamp(start_date).strftime("%Y-%m")]
    if end_date:
        files = [f for f in files if f.stem[-7:] <= pd.Timestamp(end_date).strftime("%Y-%m")]
    if not files:
        raise FileNotFoundError(
            f"Aucun fichier *_1m_*.csv dans {data_dir}. Lancer : python3 backtest/download_dukascopy.py "
            "--markets XAUUSD --start 2012-01-01 (depuis « pine indicateurs »)."
        )
    df = pd.concat((pd.read_csv(f) for f in files), ignore_index=True)
    df = df.rename(columns={"open": "Open", "high": "High", "low": "Low",
                            "close": "Close", "volume": "Volume"})
    idx = pd.DatetimeIndex(pd.to_datetime(df["time"], utc=True), name="Time") + pd.Timedelta(minutes=1)
    df.index = idx.tz_convert(target_tz)
    df = df[OHLCV].astype(float).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    df = df[(df["High"] >= df[["Open", "Close"]].max(axis=1)) &
            (df["Low"] <= df[["Open", "Close"]].min(axis=1))]
    if start_date:
        df = df.loc[pd.Timestamp(start_date, tz=target_tz):]
    if end_date:
        df = df.loc[:pd.Timestamp(end_date, tz=target_tz)]
    print(f"Dukascopy : {len(files)} fichiers, {len(df):,} bougies M1 "
          f"({df.index.min()} → {df.index.max()})")
    return df


def load_m1(cfg) -> pd.DataFrame:
    """Point d'entrée unique des données d'exécution selon cfg.data_source :
    "dukascopy" (CSV mensuels du téléchargeur), "questdb" ou "csv" (fichier MT4/MT5)."""
    if cfg.data_source == "dukascopy":
        df = load_dukascopy_dir(cfg.dukascopy_dir, target_tz=cfg.source_tz,
                                start_date=cfg.start_date, end_date=cfg.end_date)
        if cfg.max_days_for_demo is not None and len(df):
            last = df.index.max()
            df = df.loc[last - pd.Timedelta(days=cfg.max_days_for_demo):last]
        return df
    if cfg.data_source == "questdb":
        df = load_qdb_ohlcv(
            symbol=cfg.qdb_symbol,
            source=cfg.qdb_source,
            timeframe=cfg.qdb_timeframe,
            qdb_module_dir=cfg.qdb_module_dir,
            target_tz=cfg.source_tz,
            timestamp_is_bar_open=cfg.timestamp_is_bar_open,
            start_date=cfg.start_date,
            end_date=cfg.end_date,
            cache_dir=cfg.qdb_cache_dir,
        )
        if cfg.max_days_for_demo is not None and len(df):
            last = df.index.max()
            df = df.loc[last - pd.Timedelta(days=cfg.max_days_for_demo):last]
        return df
    if cfg.data_source != "csv":
        raise ValueError(f"data_source inconnu : {cfg.data_source!r} (attendu 'dukascopy', 'questdb' ou 'csv')")
    return load_mt_ohlcv_csv(
        cfg.csv_path,
        time_col=cfg.time_col,
        source_tz=cfg.source_tz,
        timestamp_is_bar_open=cfg.timestamp_is_bar_open,
        bar_duration=cfg.pandas_execution_tf,
        start_date=cfg.start_date,
        end_date=cfg.end_date,
        max_days_for_demo=cfg.max_days_for_demo,
    )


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
