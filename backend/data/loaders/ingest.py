"""Raw CSV ingestion: validation, de-duplication and Parquet conversion.

Layout produced::

    data/parquet/{instrument}/{timeframe}/{trading_day}.parquet

with columns ``ts`` (UTC epoch **seconds**, candle open time), ``open``,
``high``, ``low``, ``close``, ``volume`` and the optional order-flow columns
``vol_bid``, ``vol_ask``, ``trades``, ``trades_bid``, ``trades_ask``.

The raw CSV timestamps are naive and expressed in the vendor's timezone
(``America/Chicago`` for CME futures).  They are converted to UTC here, once,
so every downstream consumer only ever sees UTC.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from ...core import timeframes as tf_mod
from ...core.config import DATA_DIR, DEFAULT_SOURCE_TZ, PARQUET_DIR, ensure_dirs

OHLCV_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]
EXTRA_COLUMNS = ["vol_bid", "vol_ask", "trades", "trades_bid", "trades_ask"]


@dataclass
class ValidationReport:
    instrument: str
    timeframe: str
    files: int = 0
    rows_raw: int = 0
    rows_kept: int = 0
    duplicates: int = 0
    invalid_ohlc: int = 0
    empty_bars: int = 0
    missing_bars: int = 0
    first_ts: int | None = None
    last_ts: int | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def csv_dir(instrument: str, timeframe: str) -> Path:
    return DATA_DIR / instrument / timeframe


def list_csv_files(instrument: str, timeframe: str) -> list[Path]:
    d = csv_dir(instrument, timeframe)
    if not d.exists():
        return []
    return sorted(d.glob("*.csv"))


def _read_csv(path: Path, source_tz: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "time" not in df.columns:
        # some exports use ``timestamp`` or a leading unnamed index column
        for alt in ("timestamp", "datetime", "date", "Time"):
            if alt in df.columns:
                df = df.rename(columns={alt: "time"})
                break
        else:
            df = df.rename(columns={df.columns[0]: "time"})
    ts = pd.to_datetime(df["time"], utc=False, format="ISO8601")
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize(ZoneInfo(source_tz), ambiguous="NaT", nonexistent="shift_forward")
    ts = ts.dt.tz_convert("UTC").astype("int64") // 10**9
    out = pd.DataFrame({"ts": ts.astype("int64")})
    for col in ("open", "high", "low", "close", "volume"):
        key = col if col in df.columns else ("Open" if col.capitalize() in df.columns else col)
        if key in df.columns:
            out[col] = pd.to_numeric(df[key], errors="coerce")
        elif col in ("volume",) and "Volume" in df.columns:
            out[col] = pd.to_numeric(df["Volume"], errors="coerce")
        elif col == "volume":
            out[col] = 0.0
        else:
            raise ValueError(f"{path}: missing column {col}")
    for col in EXTRA_COLUMNS:
        if col in df.columns:
            out[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype("int64")
    return out


def validate_frame(df: pd.DataFrame, timeframe: str, report: ValidationReport) -> pd.DataFrame:
    """Drop duplicated timestamps and bars with inconsistent OHLC."""
    n_raw = len(df)
    df = df.sort_values("ts")
    dup = df.ts.duplicated(keep="first")
    report.duplicates += int(dup.sum())
    df = df.loc[~dup]

    for c in ("open", "high", "low", "close"):
        bad = df[c].isna() | ~np.isfinite(df[c])
        df = df.loc[~bad]
    report.rows_raw += n_raw

    hi_bad = (df.high < df[["open", "close"]].max(axis=1)) | (df.low > df[["open", "close"]].min(axis=1))
    hi_bad |= df.high < df.low
    report.invalid_ohlc += int(hi_bad.sum())
    if hi_bad.any():
        df = df.loc[~hi_bad]

    zero = (df.open == df.high) & (df.high == df.low) & (df.low == df.close) & (df.volume <= 0)
    report.empty_bars += int(zero.sum())
    df = df.loc[~zero]

    # simple missing-bar accounting on the dominant grid
    if len(df) > 1:
        step = tf_mod.seconds(timeframe)
        diffs = np.diff(df.ts.to_numpy())
        gaps = diffs[diffs > step]
        report.missing_bars += int(((gaps // step) - 1).sum())
    report.rows_kept += len(df)
    return df.reset_index(drop=True)


def trading_day_from_name(path: Path) -> str:
    stem = path.stem
    parts = stem.split("_")
    for p in reversed(parts):
        if len(p) == 10 and p[4] == "-" and p[7] == "-":
            return p
    return "all"


def convert_instrument(
    instrument: str,
    timeframe: str,
    source_tz: str = DEFAULT_SOURCE_TZ,
    overwrite: bool = False,
    limit: int | None = None,
) -> ValidationReport:
    """Convert every raw CSV file of an instrument/timeframe to Parquet."""
    ensure_dirs()
    files = list_csv_files(instrument, timeframe)
    report = ValidationReport(instrument, timeframe, files=len(files))
    if not files:
        report.warnings.append(f"no csv files found in {csv_dir(instrument, timeframe)}")
        return report
    if limit:
        files = files[:limit]
        report.files = len(files)
    out_dir = PARQUET_DIR / instrument / timeframe
    out_dir.mkdir(parents=True, exist_ok=True)
    for path in files:
        day = trading_day_from_name(path)
        target = out_dir / f"{day}.parquet"
        if target.exists() and not overwrite:
            continue
        df = _read_csv(path, source_tz)
        df = validate_frame(df, timeframe, report)
        if df.empty:
            continue
        table = pa.Table.from_pandas(df, preserve_index=False)
        pq.write_table(table, target, compression="zstd")
    if report.rows_kept:
        report.first_ts = int(pq.read_table(next(iter(sorted(out_dir.glob('*.parquet')))), columns=["ts"]).column("ts")[0].as_py())
    (out_dir / "_ingest_report.json").write_text(json.dumps(report.to_dict(), indent=2))
    return report


def convert_all(
    instrument: str,
    timeframe: str,
    source_tz: str = DEFAULT_SOURCE_TZ,
    overwrite: bool = False,
) -> ValidationReport:
    return convert_instrument(instrument, timeframe, source_tz=source_tz, overwrite=overwrite)


def available_instruments() -> list[str]:
    """Instruments that have raw CSV data or converted Parquet data."""
    found: set[str] = set()
    if DATA_DIR.exists():
        for p in DATA_DIR.iterdir():
            if p.is_dir() and p.name != "parquet" and any(c.is_dir() for c in p.iterdir()):
                found.add(p.name)
    if PARQUET_DIR.exists():
        for p in PARQUET_DIR.iterdir():
            if p.is_dir():
                found.add(p.name)
    return sorted(found)


def available_timeframes(instrument: str) -> list[str]:
    """Base (raw) timeframes available for an instrument."""
    out = []
    if PARQUET_DIR.joinpath(instrument).exists():
        out += [p.name for p in PARQUET_DIR.joinpath(instrument).iterdir() if p.is_dir()]
    if DATA_DIR.joinpath(instrument).exists():
        for p in DATA_DIR.joinpath(instrument).iterdir():
            if p.is_dir() and p.name not in out:
                out.append(p.name)
    return sorted(out, key=lambda t: tf_mod.seconds(t) if t in tf_mod.TIMEFRAMES else 1e9)
