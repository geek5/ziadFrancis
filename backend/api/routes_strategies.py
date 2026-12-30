"""Strategy endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..strategies import registry

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


@router.get("")
def list_strategies() -> dict:
    return {"strategies": registry.describe_all()}


@router.get("/{strategy_id}")
def get_strategy(strategy_id: str) -> dict:
    try:
        return registry.get(strategy_id).describe()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
