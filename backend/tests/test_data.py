"""Data Manager: aggregation, timeframe rules, ingestion validation."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.core import timeframes as tf_mod
from backend.core.types import BarSeries
from backend.data.loaders.ingest import ValidationReport, _read_csv, validate_frame
from backend.data.resampling.resample import ResampleError, resample

from .conftest import make_series


def test_timeframe_normalisation_and_ordering():
    assert tf_mod.normalize("15S") == "15s"
    assert tf_mod.normalize("1h") == "1h"
    assert tf_mod.normalize("1d") == "1D"
    assert tf_mod.seconds("1m") == 60
    assert tf_mod.can_resample("15s", "1m")
    assert tf_mod.can_resample("15s", "1D")
    assert not tf_mod.can_resample("1D", "15s")


def test_custom_timeframes():
    """Any "<n><unit>" timeframe can be requested, as long as the data builds it."""
    assert tf_mod.normalize("2m") == "2m"
    assert tf_mod.normalize("45S") == "45s"
    assert tf_mod.normalize("3h") == "3h"
    assert tf_mod.seconds("2m") == 120
    assert tf_mod.can_resample("15s", "45s")
    assert not tf_mod.can_resample("15s", "20s")
    with pytest.raises(ValueError):
        tf_mod.normalize("abc")
    with pytest.raises(ValueError):
        tf_mod.normalize("0m")
    # a 15s series can be aggregated to a custom 45s without inventing candles
    s = make_series([100, 101, 102, 103, 104, 105], step=15)
    c = resample(s, "45s")
    assert len(c) >= 1
    assert (c.ts % 45 == 0).all()
    assert c.high[0] == max(x for t, x in zip(s.ts, s.high) if t - t % 45 == c.ts[0])


def test_never_fabricate_finer_candles():
    """A 15s series must never be turned into 1s or 5s candles."""
    s = make_series([100, 101, 102, 103], step=15)
    for target in ("1s", "5s"):
        with pytest.raises(ResampleError):
            resample(s, target)
    # the same series can still be aggregated upwards, on UTC boundaries
    m = resample(s, "1m")
    assert len(m) == 2
    assert (m.ts % 60 == 0).all()
    assert m.ts[0] == int(s.ts[0] - s.ts[0] % 60)


def test_ohlcv_aggregation_is_exact():
    """15s -> 1m: open=first open, high=max, low=min, close=last close, volume=sum."""
    start = 1_750_000_020  # aligned on a minute boundary +20s
    closes = np.array([100, 101, 102, 99, 98, 97, 96, 95, 94, 93, 92, 91], dtype=float)
    s = make_series(closes, start=start - 20, step=15, spread=0.0, volume=5.0)
    m = resample(s, "1m")
    assert len(m) >= 2
    # first bucket: bars with ts in [start-20, ...): 3 bars (ts start-20, start-5, start+10)
    first_bucket = m.ts[0]
    expected = s.ts < first_bucket + 60
    assert m.open[0] == pytest.approx(s.open[expected][0])
    assert m.high[0] == pytest.approx(s.high[expected].max())
    assert m.low[0] == pytest.approx(s.low[expected].min())
    assert m.close[0] == pytest.approx(s.close[expected][-1])
    assert m.volume[0] == pytest.approx(s.volume[expected].sum())


def test_aggregation_preserves_timestamp_alignment():
    start = 1_750_000_200  # aligned on a 5-minute boundary
    assert start % 300 == 0
    s = make_series(np.arange(240, dtype=float), start=start, step=15, spread=0.0)
    m5 = resample(s, "5m")
    assert (m5.ts % 300 == 0).all()
    assert len(m5) == 12


def test_aggregation_skips_empty_buckets():
    """A gap in the source data must not create a synthetic candle."""
    ts = np.array([1_750_000_000, 1_750_000_015, 1_750_001_000, 1_750_001_015], dtype=np.int64)
    o = np.array([1.0, 1.0, 2.0, 2.0])
    s = BarSeries(ts, o, o + 1, o - 1, o, np.ones(4), "15s", "TEST")
    m = resample(s, "1m")
    assert len(m) == 2
    assert m.open[1] == 2.0


def test_validation_drops_duplicates_and_bad_ohlc():
    df = pd.DataFrame({
        "ts": [1_750_000_000, 1_750_000_000, 1_750_000_015, 1_750_000_030],
        "open": [10.0, 10.0, 10.0, 10.0],
        "high": [11.0, 11.0, 9.0, 12.0],       # row 2 has high < open
        "low": [9.0, 9.0, 8.0, 9.0],
        "close": [10.5, 10.5, 9.5, 11.5],
        "volume": [1.0, 1.0, 1.0, 1.0],
    })
    report = ValidationReport("TEST", "15s")
    clean = validate_frame(df, "15s", report)
    assert report.duplicates == 1
    assert report.invalid_ohlc == 1
    assert len(clean) == 2
    assert clean.ts.is_unique


def test_engine_timeframe_of_a_resampled_series():
    s = make_series([1, 2, 3, 4], step=900)
    assert resample(s, "15m").timeframe == "15m"
    assert resample(s, "15m").instrument == "MNQ"
