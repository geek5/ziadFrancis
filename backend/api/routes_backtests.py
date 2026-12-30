"""Backtest endpoints + websocket progress."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect

from ..backtesting.engine import BacktestRequest
from ..execution.config import ExecutionConfig, PropFirmRules
from ..results.statistics import filter_trades
from ..results.manager import ResultsManager
from .jobs import manager
from .schemas import BacktestAccepted, BacktestCreateRequest

router = APIRouter(prefix="/api/backtests", tags=["backtests"])
results = ResultsManager()


def _to_execution(model: Any) -> ExecutionConfig:
    if model is None:
        return ExecutionConfig()
    data = model.model_dump()
    prop = data.pop("prop_firm", None)
    partials = data.pop("partial_targets", []) or []
    cfg = ExecutionConfig(**{k: v for k, v in data.items() if k != "prop_firm"})
    cfg.partial_targets = [(float(p[0]), float(p[1])) for p in partials]
    if prop:
        cfg.prop_firm = PropFirmRules(**prop)
    return cfg


@router.post("", response_model=BacktestAccepted)
def create_backtest(req: BacktestCreateRequest) -> BacktestAccepted:
    request = BacktestRequest(
        instrument=req.instrument, timeframe=req.timeframe, start=req.start, end=req.end,
        strategy_id=req.strategyId, strategy_params=req.strategyParams,
        indicator_params=req.indicatorParams, execution=_to_execution(req.execution),
        warmup_bars=req.warmupBars, instruments=req.instruments,
    )
    job = manager.start_backtest(request)
    return BacktestAccepted(id=job.id, status=job.status, progress=0.0)


@router.get("")
def list_backtests() -> dict:
    return {"backtests": results.list_backtests(), "jobs": manager.list()}


@router.get("/{backtest_id}")
def get_backtest(backtest_id: str) -> dict:
    job = manager.get(backtest_id)
    if job is not None:
        info = {"job": job.to_dict()}
        if job.result_id:
            info["backtest"] = results.get_backtest(job.result_id)
            info["statistics"] = results.get_backtest(job.result_id)["statistics"]
        return info
    info = results.get_backtest(backtest_id)
    if info is None:
        raise HTTPException(status_code=404, detail="backtest not found")
    return {"job": None, "backtest": info, "statistics": info["statistics"]}


@router.post("/{backtest_id}/cancel")
def cancel_backtest(backtest_id: str) -> dict:
    ok = manager.cancel(backtest_id)
    return {"cancelled": ok}


@router.get("/{backtest_id}/trades")
def get_trades(
    backtest_id: str,
    instrument: str | None = None,
    direction: str | None = None,
    session: str | None = None,
    weekday: int | None = None,
    hour: int | None = None,
    outcome: str | None = None,
    minR: float | None = None,
    maxR: float | None = None,
    start: int | None = None,
    end: int | None = None,
    limit: int = 2000,
    offset: int = 0,
) -> dict:
    trades = results.get_trades(backtest_id)
    trades = filter_trades(trades, instrument=instrument, direction=direction,
                           session=session, weekday=weekday, hour=hour,
                           outcome=outcome, min_r=minR, max_r=maxR, start=start, end=end)
    total = len(trades)
    return {"trades": trades[offset:offset + limit], "total": total,
            "offset": offset, "limit": limit}


@router.get("/{backtest_id}/result-file")
def get_result_file(backtest_id: str) -> dict:
    """Runtime facts saved with the run (bars, duration, versions, fingerprint)."""
    data = results.get_payload("result.json", backtest_id)
    if data is None:
        raise HTTPException(status_code=404, detail="result file not found")
    data.pop("config", None)
    data.pop("statistics", None)
    return data


@router.get("/{backtest_id}/statistics")
def get_statistics(backtest_id: str) -> dict:
    info = results.get_backtest(backtest_id)
    if info is None:
        raise HTTPException(status_code=404, detail="backtest not found")
    return info["statistics"]


@router.get("/{backtest_id}/visuals")
def get_visuals(backtest_id: str, limit: int = 5000) -> dict:
    data = results.get_payload("visuals.json", backtest_id) or []
    return {"visuals": data[:limit], "total": len(data)}


@router.get("/{backtest_id}/events")
def get_events(backtest_id: str, limit: int = 5000) -> dict:
    data = results.get_payload("events.json", backtest_id) or []
    return {"events": data[:limit], "total": len(data)}


@router.get("/{backtest_id}/ignored")
def get_ignored(backtest_id: str) -> dict:
    return {"ignored": results.get_payload("ignored.json", backtest_id) or []}


@router.get("/{backtest_id}/equity")
def get_equity(backtest_id: str) -> dict:
    info = results.get_backtest(backtest_id)
    if info is None:
        raise HTTPException(status_code=404, detail="backtest not found")
    from ..results.statistics import downsample

    path = info["path"] + "/equity.parquet"
    try:
        import pandas as pd
        df = pd.read_parquet(path)
        rows = json.loads(df.to_json(orient="records"))
        return {"equity": downsample(rows, 2500), "total": len(rows)}
    except Exception:  # noqa: BLE001
        return {"equity": [], "total": 0}


@router.delete("/{backtest_id}")
def delete_backtest(backtest_id: str) -> dict:
    return {"deleted": results.delete_backtest(backtest_id)}


# ── websocket progress ───────────────────────────────────────────────────
ws_router = APIRouter()


@ws_router.websocket("/ws/backtests/{job_id}")
async def ws_backtest(websocket: WebSocket, job_id: str) -> None:
    await websocket.accept()
    try:
        while True:
            job = manager.get(job_id)
            if job is None:
                await websocket.send_json({"error": "unknown job"})
                break
            await websocket.send_json(job.to_dict())
            if job.status in ("done", "error", "cancelled"):
                break
            await asyncio.sleep(0.25)
    except WebSocketDisconnect:
        return
    try:
        await websocket.close()
    except RuntimeError:
        pass
