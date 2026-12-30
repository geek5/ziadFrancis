"""Market Replay.

Bars are fed one at a time to the *same* indicator instances the backtester
uses, so the state at a given instant is identical to the backtest state at the
same instant.  Elements whose ``availableAt`` is in the future are never
returned: the future simply does not exist yet.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from ..core import timeframes as tf_mod
from ..core.config import get_spec
from ..core.types import Bar, BarSeries
from ..data.loaders.loader import load_series
from ..execution.config import ExecutionConfig
from ..execution.engine import ExecutionEngine
from ..indicators import registry as indicator_registry
from ..indicators.base import IndicatorContext
from ..strategies import registry as strategy_registry
from ..strategies.base import StrategyContext


@dataclass
class ReplaySession:
    sid: str
    instrument: str
    timeframe: str
    series: BarSeries
    indicators: dict[str, Any] = field(default_factory=dict)
    cursor: int = 0
    initial_cursor: int = 0
    engine: ExecutionEngine | None = None
    strategy: Any = None
    sctx: StrategyContext | None = None
    new_events: list[dict] = field(default_factory=list)
    event_log: list[dict] = field(default_factory=list)
    new_trades: list[dict] = field(default_factory=list)
    finished: bool = False
    _seen_engine_events: int = 0

    @property
    def now(self) -> int:
        if self.cursor <= 0:
            return int(self.series.ts[0]) if len(self.series) else 0
        return int(self.series.ts[self.cursor - 1])

    # ── stepping ─────────────────────────────────────────────────────────
    def step(self, steps: int = 1) -> dict:
        out_bars: list[dict] = []
        for _ in range(max(0, steps)):
            if self.cursor >= len(self.series):
                self.finished = True
                break
            bar = self.series.bar(self.cursor)
            self.cursor += 1
            self._process(bar)
            out_bars.append({"time": bar.t, "open": bar.o, "high": bar.h,
                             "low": bar.l, "close": bar.c, "volume": bar.v})
        payload = self.state()
        payload["bars"] = out_bars
        return payload

    def _process(self, bar: Bar) -> None:
        for ind in self.indicators.values():
            if ind.ctx.timeframe == self.timeframe:
                ind.on_bar(bar, ind.ctx)
        for key, ind in self.indicators.items():
            for ev in ind.pop_new_events():
                rec = ev.to_dict()
                self.new_events.append(rec)
                self.event_log.append(rec)
        if self.engine is not None:
            self.engine.process_bar(bar, tf_mod.seconds(self.timeframe))
            while self._seen_engine_events < len(self.engine.events):
                e = self.engine.events[self._seen_engine_events]
                self._seen_engine_events += 1
                if e["type"] == "trade_closed":
                    self.new_trades.append(e)
            if self.strategy is not None and self.sctx is not None:
                self.sctx.bar = bar
                self.sctx.now = bar.t
                self.sctx.index = self.cursor - 1
                self.strategy.on_bar(bar, self.sctx)

    # ── views ────────────────────────────────────────────────────────────
    def state(self, lookback: int = 600) -> dict:
        now = self.now
        lo = max(0, self.cursor - lookback)
        candles = [{"time": int(self.series.ts[i]), "open": float(self.series.open[i]),
                    "high": float(self.series.high[i]), "low": float(self.series.low[i]),
                    "close": float(self.series.close[i]),
                    "volume": float(self.series.volume[i])}
                   for i in range(lo, self.cursor)]
        visuals: list[dict] = []
        colors: list[dict] = []
        for ind in self.indicators.values():
            for v in ind.get_visuals():
                avail = v.get("availableAt") or v.get("startTime") or 0
                if avail <= now:
                    visuals.append(v)
            for t, rec in ind.get_candle_colors().items():
                if t <= now:
                    colors.append(rec)
        payload = {
            "id": self.sid, "instrument": self.instrument, "timeframe": self.timeframe,
            "cursor": self.cursor, "totalBars": len(self.series), "now": now,
            "finished": self.finished, "candles": candles, "visuals": visuals,
            "candleColors": colors,
            "events": self.new_events[-200:],
            "states": {k: _jsonable(i.get_state()) for k, i in self.indicators.items()},
            "position": self.engine.open_position_snapshot() if self.engine else None,
            "trades": self.new_trades[-50:],
            "equity": round(self.engine.equity, 2) if self.engine else None,
        }
        self.new_events = []
        self.new_trades = []
        return payload

    def reset(self) -> None:
        self.cursor = self.initial_cursor
        for ind in self.indicators.values():
            ind.initialize(ind.ctx)
        if self.engine is not None:
            self.engine = ExecutionEngine(self.engine.spec, self.engine.cfg)
        self.new_events.clear()
        self.event_log.clear()
        self.new_trades.clear()
        self.finished = False
        self._seen_engine_events = 0


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


class ReplayManager:
    def __init__(self) -> None:
        self.sessions: dict[str, ReplaySession] = {}

    def create(self, *, instrument: str, timeframe: str, start: int | None = None,
               end: int | None = None, indicators: list[dict] | None = None,
               strategy_id: str | None = None, strategy_params: dict | None = None,
               warmup_bars: int = 0) -> ReplaySession:
        series = load_series(instrument, timeframe, start, end)
        sid = uuid.uuid4().hex[:12]
        inds: dict[str, Any] = {}
        for idx, definition in enumerate(indicators or []):
            iid = definition.get("id") or definition.get("indicatorId")
            params = definition.get("params") or {}
            ind = indicator_registry.create(iid, **params)
            ind.initialize(IndicatorContext(instrument, tf_mod.normalize(timeframe)))
            inds[f"{iid}-{idx}"] = ind

        session = ReplaySession(sid=sid, instrument=instrument,
                               timeframe=tf_mod.normalize(timeframe), series=series,
                               indicators=inds, cursor=warmup_bars,
                               initial_cursor=warmup_bars)

        if strategy_id:
            cls = strategy_registry.get(strategy_id)
            strategy = cls(**(strategy_params or {}))
            engine = ExecutionEngine(get_spec(instrument), ExecutionConfig())
            sctx = StrategyContext(instrument=instrument, timeframe=session.timeframe,
                                   engine=engine, indicators=inds,
                                   params=strategy.params)
            strategy.initialize(sctx)
            session.strategy = strategy
            session.engine = engine
            session.sctx = sctx

        # warm-up: feed the hidden bars so indicators are ready
        for i in range(min(warmup_bars, len(series))):
            session._process(series.bar(i))
        session.new_events = []
        session.new_trades = []
        session.cursor = warmup_bars
        self.sessions[sid] = session
        return session

    def get(self, sid: str) -> ReplaySession | None:
        return self.sessions.get(sid)

    def drop(self, sid: str) -> bool:
        return self.sessions.pop(sid, None) is not None


replay_manager = ReplayManager()
