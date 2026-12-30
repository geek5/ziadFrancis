"""FastAPI application entry point.

Run with::

    uvicorn backend.api.main:app --reload --port 8000
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..core.config import ensure_dirs
from . import (routes_backtests, routes_data, routes_indicators, routes_optimizations,
               routes_replay, routes_strategies)

app = FastAPI(title="Trading Platform API", version="1.0.0",
              description="Backtesting and chart analysis for ICT / SMC / Wyckoff strategies.")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(routes_data.router)
app.include_router(routes_indicators.router)
app.include_router(routes_strategies.router)
app.include_router(routes_backtests.router)
app.include_router(routes_backtests.ws_router)
app.include_router(routes_optimizations.router)
app.include_router(routes_replay.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.on_event("startup")
def _startup() -> None:
    ensure_dirs()
