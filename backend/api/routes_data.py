"""Data endpoints: instruments, timeframes, candles."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..core import timeframes as tf_mod
from ..core.config import get_spec
from ..data.loaders import ingest
from ..data.loaders.loader import base_timeframes, data_range, load_series
from ..data.resampling.resample import ResampleError
from .schemas import Candle, CandlesResponse

router = APIRouter(prefix="/api", tags=["data"])

_TIMEFRAME_ORDER = list(tf_mod.TIMEFRAMES.keys())


@router.get("/instruments")
def instruments() -> dict:
    out = []
    for symbol in ingest.available_instruments():
        tfs = base_timeframes(symbol)
        if not tfs:
            continue
        spec = get_spec(symbol)
        out.append({
            "symbol": symbol, "name": spec.name, "tickSize": spec.tick_size,
            "tickValue": spec.tick_value, "pointValue": spec.point_value,
            "feePerContract": spec.fee_per_contract, "venue": spec.venue,
            "assetClass": spec.asset_class, "baseTimeframes": tfs,
        })
    return {"instruments": out}


@router.get("/timeframes")
def timeframes(instrument: str | None = Query(default=None)) -> dict:
    base = base_timeframes(instrument) if instrument else []
    available = []
    if base:
        finest = min(base, key=tf_mod.seconds)
        available = [tf for tf in _TIMEFRAME_ORDER
                     if tf_mod.can_resample(finest, tf)]
    return {
        "timeframes": _TIMEFRAME_ORDER,
        "available": available or _TIMEFRAME_ORDER,
        "base": base,
    }


@router.get("/candles", response_model=CandlesResponse)
def candles(
    instrument: str = Query(...),
    timeframe: str = Query("15s"),
    start: int | None = Query(default=None, description="UTC epoch seconds (inclusive)"),
    end: int | None = Query(default=None, description="UTC epoch seconds (exclusive)"),
    limit: int = Query(default=3000, ge=1, le=60000),
) -> CandlesResponse:
    try:
        tf = tf_mod.normalize(timeframe)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        series = load_series(instrument, tf, start, end)
    except (FileNotFoundError, ResampleError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    total = len(series)
    if total == 0:
        return CandlesResponse(instrument=instrument, timeframe=tf, candles=[])
    lo = max(0, total - limit)
    out = [
        Candle(time=int(series.ts[i]), open=float(series.open[i]), high=float(series.high[i]),
               low=float(series.low[i]), close=float(series.close[i]),
               volume=float(series.volume[i]))
        for i in range(lo, total)
    ]
    base = base_timeframes(instrument)
    return CandlesResponse(
        instrument=instrument, timeframe=tf, candles=out,
        first=int(series.ts[lo]), last=int(series.ts[total - 1]),
        hasMoreBefore=lo > 0,
        baseTimeframe=base[0] if base else None,
    )


@router.get("/data/range")
def range_info(instrument: str, timeframe: str = "15s") -> dict:
    try:
        return data_range(instrument, timeframe)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/data/ingest")
def ingest_instrument(instrument: str, timeframe: str = "15s", overwrite: bool = False) -> dict:
    report = ingest.convert_instrument(instrument, timeframe, overwrite=overwrite)
    return report.to_dict()
