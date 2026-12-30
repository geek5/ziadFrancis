"""Indicator endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..indicators import registry, service
from .schemas import IndicatorCalculateRequest, IndicatorDescriptor

router = APIRouter(prefix="/api/indicators", tags=["indicators"])


@router.get("")
def list_indicators() -> dict:
    return {"indicators": registry.describe_all()}


@router.get("/{indicator_id}")
def get_indicator(indicator_id: str) -> dict:
    try:
        cls = registry.get(indicator_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return cls().describe()


@router.post("/calculate")
def calculate(req: IndicatorCalculateRequest) -> dict:
    definitions = [{"id": i.id, "params": i.params} for i in req.indicators]
    try:
        return service.compute_many(
            definitions, req.instrument, req.timeframe, req.start, req.end,
            visual_start=req.visualStart, visual_end=req.visualEnd,
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
