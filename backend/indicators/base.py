"""Base indicator interface.

An indicator is computed once, in Python, and consumed by:

* the Backtesting Engine (as a data source for strategies),
* the Chart Viewer (as a list of visual elements),
* the Replay Engine (incremental, bar by bar).

The same instance API is used in all three contexts so results are identical
by construction.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

import numpy as np

from ..core import timeframes as tf_mod
from ..core.types import Bar, BarSeries
from ..core.visuals import rgba, visual as _visual

NEVER = -1

#: classes created while the registry module was still importing
_PENDING: list[type] = []


@dataclass
class IndicatorContext:
    """Everything an indicator may know about its environment."""

    instrument: str
    timeframe: str
    session_tz: str = "America/New_York"

    @property
    def tf_seconds(self) -> int:
        return tf_mod.seconds(self.timeframe)


@dataclass
class IndicatorEvent:
    """An actionable signal produced by an indicator."""

    type: str
    time: int
    direction: str = "neutral"          # bullish | bearish | neutral
    price: float | None = None
    level: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)
    indicator: str = ""

    def to_dict(self) -> dict:
        return {
            "type": self.type, "indicatorId": self.indicator, "time": self.time,
            "direction": self.direction, "price": self.price, "level": self.level,
            "availableAt": self.time, "meta": self.meta,
        }


class BaseIndicator:
    """Common contract for every indicator.

    Subclasses implement :meth:`on_bar` and expose state through
    :meth:`get_state`, :meth:`get_events` and :meth:`get_visuals`.
    """

    id: str = "base"
    name: str = "Base"
    version: str = "1.0.0"
    description: str = ""
    #: parameter name -> dict(default=..., type=..., label=..., min=..., max=..., step=..., options=...)
    PARAMS: dict[str, dict] = {}
    category: str = "structure"
    #: default candle-colour priority when several indicators fight for a candle
    candle_priority: int = 50

    def __init_subclass__(cls, **kwargs: Any) -> None:  # noqa: D105
        super().__init_subclass__(**kwargs)
        # every concrete indicator registers itself automatically; when the
        # registry module is still initialising, the class is queued.
        if getattr(cls, "id", "base") in ("", "base"):
            return
        try:
            from . import registry as _registry
            _registry.register(cls)
        except (ImportError, AttributeError):
            _PENDING.append(cls)

    def __init__(self, **params: Any):
        merged = {k: v.get("default") for k, v in self.PARAMS.items()}
        unknown = set(params) - set(self.PARAMS)
        if unknown:
            raise ValueError(f"{self.id}: unknown parameter(s) {sorted(unknown)}")
        merged.update(params)
        self.params = merged
        self.ctx: IndicatorContext | None = None
        self.events: list[IndicatorEvent] = []
        self.visuals: dict[str, dict] = {}
        self.candle_colors: dict[int, dict] = {}
        self.bars_seen = 0
        self._initialized = False

    # ── lifecycle ────────────────────────────────────────────────────────
    def initialize(self, context: IndicatorContext) -> None:
        self.ctx = context
        self.events.clear()
        self.visuals.clear()
        self.candle_colors.clear()
        self.bars_seen = 0
        self._initialized = True
        self._reset()

    def _reset(self) -> None:
        """Reset internal state (called by initialize)."""

    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        raise NotImplementedError

    # ── read API ─────────────────────────────────────────────────────────
    def get_state(self) -> dict:
        return {}

    def get_events(self) -> list[IndicatorEvent]:
        return self.events

    def pop_new_events(self) -> list[IndicatorEvent]:
        ev, self.events = self.events, []
        return ev

    def get_visuals(self) -> list[dict]:
        return list(self.visuals.values())

    def get_candle_colors(self) -> dict[int, dict]:
        return self.candle_colors

    # ── helpers ──────────────────────────────────────────────────────────
    def emit(self, etype: str, bar: Bar, *, direction: str = "neutral",
             price: float | None = None, level: float | None = None, **meta: Any) -> IndicatorEvent:
        ev = IndicatorEvent(type=etype, time=bar.t, direction=direction, price=price,
                            level=level, meta=meta, indicator=self.id)
        self.events.append(ev)
        return ev

    def put_visual(self, el: dict) -> dict:
        self.visuals[el["id"]] = el
        return el

    def make_visual(self, vtype: str, wid: str, **kw: Any) -> dict:
        assert self.ctx is not None
        return _visual(vtype, self.id, self.ctx.instrument, self.ctx.timeframe, wid, **kw)

    def set_candle_color(self, bar: Bar, color: str, *, wick: str | None = None,
                         border: str | None = None, priority: int | None = None) -> None:
        self.candle_colors[bar.t] = {
            "time": bar.t,
            "indicatorId": self.id,
            "type": "candleColor",
            "color": color,
            "wickColor": wick or color,
            "borderColor": border or color,
            "priority": self.candle_priority if priority is None else priority,
        }

    # ── batch driver (identical code path as the incremental one) ────────
    def run(self, series: BarSeries, context: IndicatorContext | None = None) -> "BaseIndicator":
        ctx = context or IndicatorContext(series.instrument, series.timeframe)
        self.initialize(ctx)
        for i in range(len(series)):
            self.on_bar(series.bar(i), ctx)
        return self

    def describe(self) -> dict:
        return {
            "id": self.id, "name": self.name, "version": self.version,
            "description": self.description, "category": self.category,
            "params": self.PARAMS, "candlePriority": self.candle_priority,
        }


class SeriesIndicator(BaseIndicator):
    """Helper for indicators that need a rolling numeric series."""

    def __init__(self, **params: Any):
        super().__init__(**params)
        self._series: list[float] = []

    def _reset(self) -> None:
        self._series = []

    @property
    def series(self) -> np.ndarray:
        return np.asarray(self._series, dtype=float)
