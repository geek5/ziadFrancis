"""Strategy SDK.

A strategy is a Python class deriving from :class:`BaseStrategy`.  It declares
the indicators it needs (in one or several timeframes), reacts to bars and to
indicator events, and sends orders through the context.  Everything it reads is
*already closed* data: the engine never exposes a candle's high/low/close before
its close.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..core.types import Bar
from ..execution.models import Order

BULL = "bullish"
BEAR = "bearish"

#: classes created while the registry module was still importing
_PENDING: list[type] = []


@dataclass
class StrategyContext:
    """What a strategy may do at any point in time."""

    instrument: str
    timeframe: str
    engine: Any = None
    indicators: dict[str, Any] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)
    annotations: list[dict] = field(default_factory=list)
    logs: list[dict] = field(default_factory=list)
    ignores: list[dict] = field(default_factory=list)
    bar: Bar | None = None
    now: int = 0
    index: int = -1

    # ── indicator access ─────────────────────────────────────────────────
    def indicator(self, key: str):
        if key not in self.indicators:
            raise KeyError(f"indicator {key!r} was not declared by the strategy")
        return self.indicators[key]

    def param(self, key: str, default: Any = None) -> Any:
        return self.params.get(key, default)

    # ── state persistence (identical between backtest and replay) ─────────
    def get(self, key: str, default: Any = None) -> Any:
        return self.state.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.state[key] = value

    # ── orders ───────────────────────────────────────────────────────────
    def buy(self, qty: float = 1.0, *, order_type: str = "market",
            price: float | None = None, stop_loss: float | None = None,
            take_profit: float | None = None, reason: str = "",
            tag: str = "", meta: dict | None = None) -> Order:
        return self.engine.submit("buy", qty, order_type, price, stop_loss,
                                  take_profit, tag, reason, meta)

    def sell(self, qty: float = 1.0, *, order_type: str = "market",
             price: float | None = None, stop_loss: float | None = None,
             take_profit: float | None = None, reason: str = "",
             tag: str = "", meta: dict | None = None) -> Order:
        return self.engine.submit("sell", qty, order_type, price, stop_loss,
                                  take_profit, tag, reason, meta)

    def buy_limit(self, price: float, qty: float = 1.0, **kw: Any) -> Order:
        return self.buy(qty, order_type="limit", price=price, **kw)

    def sell_limit(self, price: float, qty: float = 1.0, **kw: Any) -> Order:
        return self.sell(qty, order_type="limit", price=price, **kw)

    def buy_stop(self, price: float, qty: float = 1.0, **kw: Any) -> Order:
        return self.buy(qty, order_type="stop", price=price, **kw)

    def sell_stop(self, price: float, qty: float = 1.0, **kw: Any) -> Order:
        return self.sell(qty, order_type="stop", price=price, **kw)

    def close_position(self, reason: str = "signal") -> None:
        self.engine.flatten(reason)

    def cancel_all(self) -> None:
        self.engine.cancel_all()

    def modify_stops(self, stop_loss: float | None = None,
                     take_profit: float | None = None) -> None:
        # only the levels actually given are changed: ``None`` must never
        # erase the other side of the bracket
        changes: dict[str, float] = {}
        if stop_loss is not None:
            changes["stop_loss"] = stop_loss
        if take_profit is not None:
            changes["take_profit"] = take_profit
        if changes:
            self.engine.modify(-1, **changes)

    @property
    def position(self):
        return self.engine.position

    @property
    def in_position(self) -> bool:
        return self.engine.position is not None

    # ── reporting helpers ────────────────────────────────────────────────
    def note(self, message: str, level: str = "info", **data: Any) -> None:
        self.logs.append({"time": self.now, "message": message, "level": level, **data})

    def ignore(self, reason: str, **data: Any) -> None:
        """Record why a candidate signal was *not* traded."""
        self.ignores.append({"time": self.now, "reason": reason, **data})

    def annotate(self, vtype: str, wid: str, **kw: Any) -> dict:
        el = {"id": wid, "type": vtype, "indicatorId": "strategy",
              "instrument": self.instrument, "timeframe": self.timeframe,
              "availableAt": self.now, **kw}
        self.annotations.append(el)
        return el


class BaseStrategy:
    """Class-based strategy interface."""

    id: str = "base"
    name: str = "Base Strategy"
    version: str = "1.0.0"
    description: str = ""
    #: indicator declarations, e.g.
    #: {"structure": {"id": "market_structure", "params": {"swing_length": 5}}}
    INDICATORS: dict[str, dict] = {}
    #: optimisable parameters -> schema (same shape as indicator params)
    PARAMS: dict[str, dict] = {}
    #: parameter supplied to the execution engine for a run
    def __init_subclass__(cls, **kwargs: Any) -> None:  # noqa: D105
        super().__init_subclass__(**kwargs)
        if getattr(cls, "id", "base") in ("", "base"):
            return
        try:
            from . import registry as _registry
            _registry.register(cls)
        except (ImportError, AttributeError):
            _PENDING.append(cls)

    def __init__(self, **params: Any):
        merged = {k: v.get("default") for k, v in self.PARAMS.items()}
        merged.update({k: v for k, v in params.items() if k in self.PARAMS})
        self.params = merged
        self.ctx: StrategyContext | None = None

    # ── lifecycle ────────────────────────────────────────────────────────
    def initialize(self, context: StrategyContext) -> None:
        self.ctx = context

    def on_bar(self, bar: Bar, context: StrategyContext) -> None:
        pass

    def on_indicator_event(self, event: Any, context: StrategyContext) -> None:
        pass

    def on_order_filled(self, order: Any, context: StrategyContext) -> None:
        pass

    def on_trade_closed(self, trade: Any, context: StrategyContext) -> None:
        pass

    def finalize(self, context: StrategyContext) -> None:
        pass

    # ── introspection ────────────────────────────────────────────────────
    @classmethod
    def describe(cls) -> dict:
        return {
            "id": cls.id, "name": cls.name, "version": cls.version,
            "description": cls.description,
            "params": cls.PARAMS,
            "indicators": cls.INDICATORS,
        }
