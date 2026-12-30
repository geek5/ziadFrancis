"""Pydantic schemas for the REST API (shared with the TypeScript client)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class Candle(BaseModel):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class CandlesResponse(BaseModel):
    instrument: str
    timeframe: str
    candles: list[Candle]
    first: int | None = None
    last: int | None = None
    hasMoreBefore: bool = False
    baseTimeframe: str | None = None


class IndicatorParamSpec(BaseModel):
    default: Any = None
    type: str = "number"
    label: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    options: list[list[str]] | None = None
    help: str | None = None


class IndicatorDescriptor(BaseModel):
    id: str
    name: str
    version: str
    description: str = ""
    category: str = "structure"
    params: dict[str, dict] = Field(default_factory=dict)
    candlePriority: int = 50


class IndicatorRequestItem(BaseModel):
    id: str
    params: dict[str, Any] = Field(default_factory=dict)


class IndicatorCalculateRequest(BaseModel):
    instrument: str
    timeframe: str = "15s"
    start: int | None = None
    end: int | None = None
    indicators: list[IndicatorRequestItem]
    visualStart: int | None = None
    visualEnd: int | None = None


class StrategyDescriptor(BaseModel):
    id: str
    name: str
    version: str
    description: str = ""
    params: dict[str, dict] = Field(default_factory=dict)
    indicators: dict[str, Any] = Field(default_factory=dict)


class ExecutionConfigModel(BaseModel):
    initial_balance: float = 10_000.0
    commission_per_contract: float | None = None
    slippage_ticks: float | None = None
    spread_ticks: float | None = None
    sl_tp_policy: Literal["sl_first", "tp_first", "optimistic"] = "sl_first"
    allow_pyramiding: bool = False
    max_trades_per_day: int | None = None
    tick_size: float | None = None
    point_value: float | None = None
    breakeven_at_r: float | None = None
    trailing_start_r: float | None = None
    trailing_distance_points: float | None = None
    partial_targets: list[list[float]] = Field(default_factory=list)
    force_close_time: str | None = None
    daily_loss_limit: float | None = None
    max_drawdown: float | None = None
    prop_firm: dict[str, Any] | None = None


class BacktestCreateRequest(BaseModel):
    instrument: str = "MNQ"
    timeframe: str = "15s"
    start: int | None = None
    end: int | None = None
    strategyId: str = "session_liquidity"
    strategyParams: dict[str, Any] = Field(default_factory=dict)
    indicatorParams: dict[str, dict] = Field(default_factory=dict)
    execution: ExecutionConfigModel | None = None
    warmupBars: int = 0
    instruments: list[str] | None = None


class BacktestAccepted(BaseModel):
    id: str
    status: str
    progress: float = 0.0


class BacktestProgress(BaseModel):
    id: str
    status: Literal["queued", "running", "done", "error", "cancelled"]
    progress: float
    message: str | None = None
    error: str | None = None


class OptimizationRequest(BaseModel):
    instrument: str = "MNQ"
    timeframe: str = "15s"
    start: int | None = None
    end: int | None = None
    strategyId: str = "session_liquidity"
    baseParams: dict[str, Any] = Field(default_factory=dict)
    grid: dict[str, list[Any]] = Field(default_factory=dict)
    execution: ExecutionConfigModel | None = None
    metric: str = "netProfit"
    inSampleSplit: float | None = None      # 0.7 -> 70 % IS / 30 % OOS
    walkForward: dict[str, Any] | None = None
    monteCarloRuns: int | None = None
    costSensitivity: bool = False


class ReplayCreateRequest(BaseModel):
    instrument: str = "MNQ"
    timeframe: str = "15s"
    start: int | None = None
    end: int | None = None
    indicators: list[IndicatorRequestItem] = Field(default_factory=list)
    strategyId: str | None = None
    strategyParams: dict[str, Any] = Field(default_factory=dict)
    candles: int = 5000


class ReplayStepRequest(BaseModel):
    steps: int = 1
