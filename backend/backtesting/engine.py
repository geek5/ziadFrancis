"""Chronological, event-driven backtesting engine.

Pipeline::

    Historical Data → Indicator Engine → Strategy Engine → Risk Manager
                    → Execution Engine → Results Manager

Guarantees
----------
* No look-ahead: a bar's high/low/close is only visible after its close, the
  strategy acts at the close of bar *N* on the open of bar *N+1*.
* Pivots are published only once confirmed (``L`` bars later).
* Higher timeframes are aggregated and published only when closed.
* The indicator instances used here are the same objects the Viewer and the
  Replay Engine use, so an event has one single definition.
"""
from __future__ import annotations

import time as _time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..core import timeframes as tf_mod
from ..core.config import get_spec
from ..core.types import Bar, BarSeries
from ..data.loaders.loader import load_series
from ..execution.config import ExecutionConfig
from ..execution.engine import ExecutionEngine
from ..indicators import registry as indicator_registry
from ..indicators.base import IndicatorContext
from ..strategies import registry as strategy_registry
from ..strategies.base import BaseStrategy, StrategyContext
from .mtf import TimeframeAggregator


@dataclass
class BacktestRequest:
    instrument: str = "MNQ"
    timeframe: str = "15s"
    start: int | None = None
    end: int | None = None
    strategy_id: str = "session_liquidity"
    strategy_params: dict[str, Any] = field(default_factory=dict)
    indicator_params: dict[str, dict] = field(default_factory=dict)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    warmup_bars: int = 0
    instruments: list[str] | None = None

    def to_dict(self) -> dict:
        return {
            "instrument": self.instrument, "timeframe": self.timeframe,
            "start": self.start, "end": self.end, "strategyId": self.strategy_id,
            "strategyParams": self.strategy_params,
            "indicatorParams": self.indicator_params,
            "execution": self.execution.to_dict(),
            "warmupBars": self.warmup_bars,
            "instruments": self.instruments,
        }


@dataclass
class BacktestResult:
    config: dict
    trades: list[dict]
    equity_curve: list[dict]
    statistics: dict
    events: list[dict]
    visuals: list[dict]
    ignored: list[dict]
    logs: list[dict]
    data_fingerprint: str
    indicator_versions: dict[str, str]
    strategy_version: str
    bars: int
    duration_seconds: float
    started_at: int
    finished_at: int
    cancelled: bool = False
    per_instrument: dict = field(default_factory=dict)


class BacktestEngine:
    def __init__(self, request: BacktestRequest,
                 progress: Callable[[float], None] | None = None,
                 cancel: Callable[[], bool] | None = None,
                 collect_visuals: bool = True):
        self.req = request
        self.progress = progress or (lambda pct: None)
        self.cancel = cancel or (lambda: False)
        self.collect_visuals = collect_visuals

    # ── public ───────────────────────────────────────────────────────────
    def run(self) -> BacktestResult:
        instruments = self.req.instruments or [self.req.instrument]
        all_trades: list[dict] = []
        all_equity: list[dict] = []
        all_events: list[dict] = []
        all_visuals: list[dict] = []
        all_ignored: list[dict] = []
        all_logs: list[dict] = []
        per_instrument: dict[str, dict] = {}
        indicator_versions: dict[str, str] = {}
        total_bars = 0
        fingerprint_parts: list[str] = []
        started = int(_time.time())
        cancelled = False
        duration = 0.0

        for i_inst, symbol in enumerate(instruments):
            if self.cancel():
                cancelled = True
                break
            req_one = BacktestRequest(**{**self.req.__dict__, "instruments": None,
                                         "instrument": symbol})
            single = _SingleInstrumentRun(
                req_one,
                progress=lambda pct, i=i_inst, n=len(instruments):
                    self.progress((i + pct / 100.0) / n * 100.0),
                cancel=self.cancel,
                collect_visuals=self.collect_visuals,
            )
            res = single.run()
            all_trades.extend(res["trades"])
            all_equity.extend(res["equity"])
            all_events.extend(res["events"])
            all_visuals.extend(res["visuals"])
            all_ignored.extend(res["ignored"])
            all_logs.extend(res["logs"])
            indicator_versions.update(res["indicator_versions"])
            fingerprint_parts.append(res["fingerprint"])
            total_bars += res["bars"]
            duration += res["duration"]
            per_instrument[symbol] = {
                "trades": len(res["trades"]),
                "bars": res["bars"],
                "statistics": res["statistics"],
            }
            cancelled = cancelled or res.get("cancelled", False)

        from ..results.statistics import compute_statistics
        from ..results.manager import data_fingerprint

        # re-index trades so ids are unique across instruments
        for idx, t in enumerate(all_trades, start=1):
            t["id"] = idx

        stats = compute_statistics(all_trades, all_equity,
                                   initial_balance=self.req.execution.initial_balance)

        return BacktestResult(
            config=self.req.to_dict(),
            trades=all_trades,
            equity_curve=all_equity,
            statistics=stats,
            events=all_events,
            visuals=all_visuals,
            ignored=all_ignored,
            logs=all_logs,
            data_fingerprint=data_fingerprint("|".join(fingerprint_parts)),
            indicator_versions=indicator_versions,
            strategy_version=strategy_registry.get(self.req.strategy_id).version,
            bars=total_bars,
            duration_seconds=round(duration, 3),
            started_at=started,
            finished_at=int(_time.time()),
            cancelled=cancelled,
            per_instrument=per_instrument,
        )


class _SingleInstrumentRun:
    """One instrument, one strategy, one chronological pass."""

    def __init__(self, req: BacktestRequest, progress: Callable[[float], None],
                 cancel: Callable[[], bool], collect_visuals: bool = True):
        self.req = req
        self.progress = progress
        self.cancel = cancel
        self.collect_visuals = collect_visuals

    def run(self) -> dict:
        req = self.req
        t0 = _time.time()
        spec = get_spec(req.instrument)
        series = load_series(req.instrument, req.timeframe, req.start, req.end)

        strategy_cls = strategy_registry.get(req.strategy_id)
        strategy: BaseStrategy = strategy_cls(**req.strategy_params)
        strategy.initialize  # noqa: B018  (documentation hook)

        engine = ExecutionEngine(spec, req.execution)
        indicator_versions: dict[str, str] = {}

        # ── build indicators from the strategy declaration ────────────────
        base_tf = tf_mod.normalize(req.timeframe)
        base_indicators: list[Any] = []
        mtf_indicators: dict[str, list[Any]] = {}
        indicator_map: dict[str, Any] = {}
        aggregators: dict[str, TimeframeAggregator] = {}

        for key, decl in strategy_cls.INDICATORS.items():
            iid = decl["id"]
            params = dict(decl.get("params") or {})
            params.update((req.indicator_params or {}).get(key, {}))
            ind = indicator_registry.create(iid, **params)
            tf = tf_mod.normalize(decl.get("timeframe", base_tf))
            ctx = IndicatorContext(req.instrument, tf)
            if tf == base_tf:
                ind.initialize(ctx)
                base_indicators.append(ind)
            else:
                ind.initialize(ctx)
                mtf_indicators.setdefault(tf, []).append(ind)
                aggregators.setdefault(tf, TimeframeAggregator(tf))
            indicator_map[key] = ind
            indicator_versions[f"{key}:{iid}"] = ind.version

        # ── context ──────────────────────────────────────────────────────
        sctx = StrategyContext(instrument=req.instrument, timeframe=base_tf,
                               engine=engine, indicators=indicator_map,
                               params=strategy.params)
        strategy.initialize(sctx)

        # A strategy may push its own optimisable parameters into the indicators
        # it declared (``ctx.indicator("structure").params[...] = ...``).  The
        # indicators have already been initialised at that point, so they are
        # reset once more here — before the first bar — for the new values to
        # take effect.
        for ind in indicator_map.values():
            ind.initialize(ind.ctx)

        tf_seconds = tf_mod.seconds(base_tf)
        n = len(series)
        warm = min(max(0, req.warmup_bars), n)
        last_report = 0.0
        cancelled = False
        seen_trades = 0
        seen_events = 0
        processed = 0
        collected_events: list[dict] = []

        for i in range(n):
            if i % 200 == 0:
                if self.cancel():
                    cancelled = True
                    break
                now = _time.time()
                if now - last_report > 0.15:
                    last_report = now
                    self.progress(min(99.9, i / max(1, n) * 100.0))

            processed = i + 1
            bar = series.bar(i)
            sctx.bar = bar
            sctx.now = bar.t
            sctx.index = i

            # 1. indicators on the base timeframe
            for ind in base_indicators:
                ind.on_bar(bar, ind.ctx)

            # 2. higher timeframe bars (only published when closed)
            for tf, aggs in aggregators.items():
                closed = aggs.add(bar)
                if closed is not None:
                    for ind in mtf_indicators[tf]:
                        ind.on_bar(closed, ind.ctx)

            # 3. execution (fills at the open of this bar, then SL/TP)
            engine.process_bar(bar, tf_seconds)

            # 4. strategy, only after the warm-up
            if i >= warm:
                strategy.on_bar(bar, sctx)

            # 5. indicator events produced on this bar
            for key, ind in indicator_map.items():
                for ev in ind.pop_new_events():
                    ev.indicator = key if not ev.indicator else ev.indicator
                    collected_events.append(ev.to_dict())
                    if i >= warm:
                        strategy.on_indicator_event(_as_event(ev, key), sctx)

            # 6. execution events (fills / closed trades)
            while seen_events < len(engine.events):
                e = engine.events[seen_events]
                seen_events += 1
                if e["type"] == "fill" and i >= warm:
                    strategy.on_order_filled(e, sctx)
                elif e["type"] == "trade_closed" and i >= warm:
                    strategy.on_trade_closed(e, sctx)
            while seen_trades < len(engine.trades):
                seen_trades += 1

        if not cancelled:
            for tf, aggs in aggregators.items():
                closed = aggs.flush()
                if closed is not None:
                    for ind in mtf_indicators[tf]:
                        ind.on_bar(closed, ind.ctx)
            engine.finalize(series.bar(n - 1) if n else None)
        strategy.finalize(sctx)
        self.progress(100.0)

        # ── collect ──────────────────────────────────────────────────────
        trades = [t.to_dict() for t in engine.trades]
        visuals: list[dict] = []
        if self.collect_visuals:
            # the strategy's own annotations come first: when the result is
            # capped on disk, the entries / stops / targets must survive
            visuals.extend(sctx.annotations)
            for ind in indicator_map.values():
                visuals.extend(ind.get_visuals())
        events = collected_events

        from ..results.statistics import compute_statistics
        from ..results.manager import data_fingerprint

        stats = compute_statistics(trades, [p.to_dict() for p in engine.equity_curve],
                                   initial_balance=self.req.execution.initial_balance)

        return {
            "trades": trades,
            "equity": [p.to_dict() for p in engine.equity_curve],
            "events": events,
            "visuals": visuals,
            "ignored": sctx.ignores,
            "logs": sctx.logs,
            "indicator_versions": indicator_versions,
            "fingerprint": data_fingerprint(f"{req.instrument}:{base_tf}:{n}:{int(series.ts[0]) if n else 0}:{int(series.ts[-1]) if n else 0}"),
            "bars": processed,
            "duration": _time.time() - t0,
            "statistics": stats,
            "cancelled": cancelled,
        }


@dataclass
class Event:
    """Wrapper handed to ``on_indicator_event``."""
    type: str
    time: int
    direction: str
    level: float | None
    indicator: str
    meta: dict[str, Any] = field(default_factory=dict)
    price: float | None = None

    def get(self, key: str, default: Any = None) -> Any:
        return self.meta.get(key, default)


def _as_event(ev: Any, key: str) -> Event:
    return Event(type=ev.type, time=ev.time, direction=ev.direction, level=ev.level,
                 indicator=key, meta=dict(ev.meta), price=ev.price)
