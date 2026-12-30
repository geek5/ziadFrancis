"""Optimization endpoints (background job)."""
from __future__ import annotations

import threading
import traceback
import uuid

from fastapi import APIRouter, HTTPException

from ..execution.config import ExecutionConfig, PropFirmRules
from ..optimization.optimizer import OptimizationRequest, optimize
from .jobs import manager
from .schemas import OptimizationRequest as SchemaOptimizationRequest

router = APIRouter(prefix="/api/optimizations", tags=["optimizations"])
_store: dict[str, dict] = {}


@router.post("")
def create_optimization(req: SchemaOptimizationRequest) -> dict:
    oid = uuid.uuid4().hex[:12]
    execution = ExecutionConfig()
    if req.execution:
        data = req.execution.model_dump()
        prop = data.pop("prop_firm", None)
        partials = data.pop("partial_targets", []) or []
        execution = ExecutionConfig(**data)
        execution.partial_targets = [(float(p[0]), float(p[1])) for p in partials]
        if prop:
            execution.prop_firm = PropFirmRules(**prop)

    request = OptimizationRequest(
        instrument=req.instrument, timeframe=req.timeframe, start=req.start, end=req.end,
        strategy_id=req.strategyId, base_params=req.baseParams, grid=req.grid,
        execution=execution, metric=req.metric, in_sample_split=req.inSampleSplit,
        walk_forward=req.walkForward, monte_carlo_runs=req.monteCarloRuns,
        cost_sensitivity=req.costSensitivity,
    )
    job = manager.new_job("optimization")
    _store[oid] = {"id": oid, "jobId": job.id, "status": "running", "progress": 0.0,
                   "result": None, "error": None, "request": req.model_dump()}

    def run() -> None:
        entry = _store[oid]
        try:
            result = optimize(request,
                              progress=lambda pct: entry.update(progress=pct),
                              cancel=lambda: job._cancel.is_set())
            entry["result"] = result
            entry["status"] = "cancelled" if job._cancel.is_set() else "done"
            entry["progress"] = 100.0
        except Exception as exc:  # noqa: BLE001
            entry["status"] = "error"
            entry["error"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-1500:]}"

    threading.Thread(target=run, name=f"opt-{oid}", daemon=True).start()
    return {"id": oid, "status": "running", "progress": 0.0}


@router.get("/{optimization_id}")
def get_optimization(optimization_id: str) -> dict:
    entry = _store.get(optimization_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="optimization not found")
    return entry


@router.post("/{optimization_id}/cancel")
def cancel_optimization(optimization_id: str) -> dict:
    entry = _store.get(optimization_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="optimization not found")
    return {"cancelled": manager.cancel(entry["jobId"])}
