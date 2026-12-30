"""Volatility and trend filters: ATR, EMA, VWAP."""
from __future__ import annotations

from ..core.types import Bar
from .base import BaseIndicator, IndicatorContext


class _SeriesSink:
    """Accumulates an indicator line and publishes it as an ``indicatorSeries``."""

    def __init__(self, ind: BaseIndicator, wid: str, color: str, *, pane: str = "main",
                 line_width: int = 1, label: str = ""):
        self.ind = ind
        self.wid = wid
        self.color = color
        self.pane = pane
        self.line_width = line_width
        self.label = label
        self.points: list[list[float]] = []

    def push(self, t: int, value: float | None) -> None:
        if value is None:
            return
        self.points.append([int(t), float(value)])

    def publish(self, available_at: int) -> None:
        if not self.points:
            return
        self.ind.put_visual(self.ind.make_visual(
            "indicatorSeries", self.wid, start=self.points[0][0],
            end=self.points[-1][0], available_at=available_at, status="active",
            points=self.points[-5000:],
            style={"color": self.color, "lineWidth": self.line_width},
            pane=self.pane, label=self.label,
        ))


class ATR(BaseIndicator):
    id = "atr"
    name = "ATR"
    version = "1.0.0"
    description = "Average True Range (Wilder)."
    category = "volatility"
    PARAMS = {
        "period": {"default": 14, "type": "number", "label": "Period", "min": 1, "max": 200, "step": 1},
        "pane": {"default": "separate", "type": "select", "label": "Pane", "options": [["main", "Main"], ["separate", "Separate"]]},
        "color": {"default": "#f0b90b", "type": "color", "label": "Colour"},
    }

    def _reset(self) -> None:
        self.period = int(self.params["period"])
        self._prev_close: float | None = None
        self.atr: float | None = None
        self._seed: list[float] = []
        self.value: float | None = None
        self.sink = _SeriesSink(self, "atr:line", self.params["color"],
                                pane=self.params["pane"], label=f"ATR({self.period})")

    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        tr = None
        if self._prev_close is not None:
            tr = max(bar.h - bar.l, abs(bar.h - self._prev_close), abs(bar.l - self._prev_close))
        self._prev_close = bar.c
        if tr is None:
            return
        if self.atr is None:
            self._seed.append(tr)
            if len(self._seed) >= self.period:
                self.atr = sum(self._seed) / len(self._seed)
        else:
            self.atr = (self.atr * (self.period - 1) + tr) / self.period
        self.value = self.atr
        if self.atr is not None:
            self.sink.push(bar.t, self.atr)
            if self.bars_seen % 50 == 0:
                self.sink.publish(bar.t)

    def get_state(self) -> dict:
        return {"atr": self.value, "period": self.period}


class EMA(BaseIndicator):
    id = "ema"
    name = "EMA"
    version = "1.0.0"
    description = "Exponential Moving Average."
    category = "trend"
    PARAMS = {
        "period": {"default": 20, "type": "number", "label": "Period", "min": 1, "max": 500, "step": 1},
        "source": {"default": "close", "type": "select", "label": "Source",
                   "options": [["close", "Close"], ["open", "Open"], ["high", "High"], ["low", "Low"], ["hl2", "HL2"]]},
        "color": {"default": "#2196f3", "type": "color", "label": "Colour"},
    }

    def _reset(self) -> None:
        self.period = int(self.params["period"])
        self.k = 2.0 / (self.period + 1)
        self.ema: float | None = None
        self.sink = _SeriesSink(self, "ema:line", self.params["color"], label=f"EMA({self.period})")

    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        src = self.params["source"]
        px = {"close": bar.c, "open": bar.o, "high": bar.h, "low": bar.l, "hl2": (bar.h + bar.l) / 2}[src]
        self.ema = px if self.ema is None else self.ema + self.k * (px - self.ema)
        self.sink.push(bar.t, self.ema)

    def get_state(self) -> dict:
        return {"ema": self.ema, "period": self.period}

    def get_visuals(self) -> list[dict]:
        if self.sink.points:
            self.sink.publish(self.sink.points[-1][0])
        return super().get_visuals()


class VWAP(BaseIndicator):
    id = "vwap"
    name = "VWAP"
    version = "1.0.0"
    description = "Session VWAP, reset at each New York midnight (or at 18:00 ET for futures)."
    category = "volume"
    PARAMS = {
        "reset_hour": {"default": 0, "type": "number", "label": "Reset hour (New York)", "min": 0, "max": 23, "step": 1},
        "band_1": {"default": False, "type": "bool", "label": "Show ±1σ band"},
        "color": {"default": "#d4e157", "type": "color", "label": "Colour"},
    }

    def _reset(self) -> None:
        from ..core.tz import NY
        self._ny_offset = NY.offset
        self.day: int | None = None
        self.pv = 0.0
        self.vol = 0.0
        self.pv2 = 0.0
        self.value: float | None = None
        self.sink = _SeriesSink(self, "vwap:line", self.params["color"], label="VWAP")
        self.band_up = _SeriesSink(self, "vwap:up", self.params["color"], label="VWAP +1σ")
        self.band_dn = _SeriesSink(self, "vwap:dn", self.params["color"], label="VWAP -1σ")

    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        off = self._ny_offset(bar.t)
        reset_hour = int(self.params["reset_hour"])
        day = (bar.t + off - reset_hour * 3600) // 86400
        if self.day is not None and day != self.day:
            self.pv = self.vol = self.pv2 = 0.0
        self.day = day
        tp = (bar.h + bar.l + bar.c) / 3
        v = bar.v if bar.v > 0 else 1.0
        self.pv += tp * v
        self.pv2 += tp * tp * v
        self.vol += v
        self.value = self.pv / self.vol if self.vol else None
        if self.value is None:
            return
        self.sink.push(bar.t, self.value)
        if self.params["band_1"]:
            var = max(self.pv2 / self.vol - self.value ** 2, 0.0)
            sd = var ** 0.5
            self.band_up.push(bar.t, self.value + sd)
            self.band_dn.push(bar.t, self.value - sd)

    def get_state(self) -> dict:
        return {"vwap": self.value}

    def get_visuals(self) -> list[dict]:
        for s in (self.sink, self.band_up, self.band_dn):
            if s.points:
                s.publish(s.points[-1][0])
        return super().get_visuals()
