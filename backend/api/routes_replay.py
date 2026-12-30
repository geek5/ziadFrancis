"""Replay endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..replay.engine import replay_manager
from .schemas import ReplayCreateRequest, ReplayStepRequest

router = APIRouter(prefix="/api/replay", tags=["replay"])


@router.post("")
def create_replay(req: ReplayCreateRequest) -> dict:
    try:
        session = replay_manager.create(
            instrument=req.instrument, timeframe=req.timeframe, start=req.start,
            end=req.end, indicators=[i.model_dump() for i in req.indicators],
            strategy_id=req.strategyId, strategy_params=req.strategyParams,
            warmup_bars=max(0, min(req.candles, 200000) // 10),
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return session.state()


@router.post("/{replay_id}/step")
def step_replay(replay_id: str, req: ReplayStepRequest) -> dict:
    session = replay_manager.get(replay_id)
    if session is None:
        raise HTTPException(status_code=404, detail="replay not found")
    return session.step(req.steps)


@router.get("/{replay_id}/state")
def replay_state(replay_id: str) -> dict:
    session = replay_manager.get(replay_id)
    if session is None:
        raise HTTPException(status_code=404, detail="replay not found")
    return session.state()


@router.post("/{replay_id}/reset")
def reset_replay(replay_id: str) -> dict:
    session = replay_manager.get(replay_id)
    if session is None:
        raise HTTPException(status_code=404, detail="replay not found")
    session.reset()
    return session.state()


@router.delete("/{replay_id}")
def delete_replay(replay_id: str) -> dict:
    return {"deleted": replay_manager.drop(replay_id)}
