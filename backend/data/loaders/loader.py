"""Historical data loader backed by DuckDB over partitioned Parquet."""
from __future__ import annotations

import functools
from pathlib import Path

import duckdb
import numpy as np

from ...core import timeframes as tf_mod
from ...core.config import PARQUET_DIR, ensure_dirs
from ...core.types import BarSeries
from .ingest import available_timeframes, convert_instrument, csv_dir, list_csv_files
from ..resampling.resample import default_base_timeframe, resample


class DataNotFound(FileNotFoundError):
    pass


def _glob(instrument: str, timeframe: str) -> str:
    return str(PARQUET_DIR / instrument / timeframe / "*.parquet")


def ensure_converted(instrument: str, timeframe: str | None = None, auto: bool = True) -> None:
    """Make sure Parquet exists for the instrument, converting CSV on demand."""
    ensure_dirs()
    tfs = [timeframe] if timeframe else available_timeframes(instrument)
    for tf in tfs:
        if tf is None:
            continue
        target_dir = PARQUET_DIR / instrument / tf
        if target_dir.exists() and any(target_dir.glob("*.parquet")):
            continue
        if auto and list_csv_files(instrument, tf):
            convert_instrument(instrument, tf)


def base_timeframes(instrument: str) -> list[str]:
    """Timeframes available for an instrument (never triggers a conversion)."""
    return available_timeframes(instrument)


def query_range(instrument: str, base_tf: str) -> tuple[int | None, int | None, int]:
    files = sorted((PARQUET_DIR / instrument / base_tf).glob("*.parquet"))
    if not files:
        return None, None, 0
    con = duckdb.connect()
    row = con.execute(
        "SELECT min(ts), max(ts), count(*) FROM read_parquet(?)",
        [_glob(instrument, base_tf)],
    ).fetchone()
    con.close()
    return int(row[0]), int(row[1]), int(row[2])


def data_range(instrument: str, timeframe: str | None = None) -> dict:
    tfs = base_timeframes(instrument)
    if not tfs:
        raise DataNotFound(f"no data for {instrument}")
    base = tf_mod.normalize(timeframe) if timeframe else tfs[-1]
    src = default_base_timeframe(instrument, base, tfs)
    lo, hi, n = query_range(instrument, src)
    step = tf_mod.seconds(base)
    return {
        "instrument": instrument,
        "timeframe": base,
        "baseTimeframe": src,
        "first": lo,
        "last": (hi + tf_mod.seconds(src)) if hi else None,
        "bars": n,
        "step": step,
    }


def _query_parquet(instrument: str, base_tf: str, start: int | None, end: int | None) -> BarSeries:
    files = sorted((PARQUET_DIR / instrument / base_tf).glob("*.parquet"))
    if not files:
        raise DataNotFound(f"no parquet data for {instrument} {base_tf}")
    con = duckdb.connect()
    sql = ["SELECT ts, open, high, low, close, volume FROM read_parquet(?)"]
    params: list = [_glob(instrument, base_tf)]
    where = []
    if start is not None:
        where.append("ts >= ?")
        params.append(int(start))
    if end is not None:
        where.append("ts < ?")
        params.append(int(end))
    if where:
        sql.append("WHERE " + " AND ".join(where))
    sql.append("ORDER BY ts")
    df = con.execute(" ".join(sql), params).fetchdf()
    con.close()
    return BarSeries(
        df.ts.to_numpy(np.int64), df.open.to_numpy(np.float64), df.high.to_numpy(np.float64),
        df.low.to_numpy(np.float64), df.close.to_numpy(np.float64), df.volume.to_numpy(np.float64),
        base_tf, instrument,
    )


def _extra_columns(instrument: str, base_tf: str, start: int, end: int) -> dict[str, np.ndarray]:
    """Order-flow columns (vol_bid/vol_ask/trades) when present in the data."""
    con = duckdb.connect()
    desc = con.execute("SELECT * FROM read_parquet(?) LIMIT 0", [_glob(instrument, base_tf)]).description
    cols = {c[0] for c in desc}
    wanted = [c for c in ("vol_bid", "vol_ask", "trades", "trades_bid", "trades_ask") if c in cols]
    if not wanted:
        con.close()
        return {}
    df = con.execute(
        f"SELECT ts, {', '.join(wanted)} FROM read_parquet(?) WHERE ts >= ? AND ts < ? ORDER BY ts",
        [_glob(instrument, base_tf), int(start), int(end)],
    ).fetchdf()
    con.close()
    out = {"ts": df.ts.to_numpy(np.int64)}
    for c in wanted:
        out[c] = df[c].to_numpy(np.int64)
    return out


@functools.lru_cache(maxsize=64)
def _load_cached(instrument: str, timeframe: str, start: int | None, end: int | None) -> BarSeries:
    ensure_converted(instrument)
    tfs = available_timeframes(instrument)
    if not tfs:
        raise DataNotFound(f"no data for {instrument}")
    target = tf_mod.normalize(timeframe)
    src = default_base_timeframe(instrument, target, tfs)
    series = _query_parquet(instrument, src, start, end)
    if src != target:
        series = resample(series, target)
    return series


def load_series(
    instrument: str,
    timeframe: str = "15s",
    start: int | None = None,
    end: int | None = None,
) -> BarSeries:
    """Load an OHLCV series in UTC epoch seconds, resampled if needed."""
    return _load_cached(instrument, tf_mod.normalize(timeframe), start, end)
