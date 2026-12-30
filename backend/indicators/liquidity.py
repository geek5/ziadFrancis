"""Liquidity Sweeps and Equal Highs / Equal Lows.

**Liquidity sweep** — a candle trades beyond a reference level (a confirmed
swing point, an equal-high/low pool or a session extreme) and closes back on
the original side.  The level is then marked *swept*; the first sweep is
timestamped and never replaced (a second sweep is a new event but the
"first sweep" of the level stays the original one).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BaseIndicator, IndicatorContext


@dataclass
class Pool:
    pid: int
    kind: str               # "high" | "low"
    price: float
    first_time: int
    last_time: int
    touches: int = 1
    swept_at: int | None = None
    confirmed_at: int = 0
    members: list[int] = field(default_factory=list)
    status: str = "active"

    def to_dict(self) -> dict:
        return {"id": self.pid, "kind": self.kind, "price": self.price,
                "firstTime": self.first_time, "lastTime": self.last_time,
                "touches": self.touches, "sweptAt": self.swept_at,
                "status": self.status}


class _PivotScanner(BaseIndicator):
    """Shared pivot detection for the liquidity indicators."""

    def _scan_init(self) -> None:
        self.highs: list[float] = []
        self.lows: list[float] = []
        self.ts: list[int] = []
        self.i = -1
        self.L = int(self.params["swing_length"])

    def _scan(self, bar: Bar):
        self.i += 1
        self.highs.append(bar.h)
        self.lows.append(bar.l)
        self.ts.append(bar.t)
        i = self.i - self.L
        if i < self.L:
            return None, None
        sh = sl = None
        if (self.highs[i] >= max(self.highs[i - self.L:i])
                and self.highs[i] > max(self.highs[i + 1:i + self.L + 1])):
            sh = (i, self.highs[i], self.ts[i])
        if (self.lows[i] <= min(self.lows[i - self.L:i])
                and self.lows[i] < min(self.lows[i + 1:i + self.L + 1])):
            sl = (i, self.lows[i], self.ts[i])
        return sh, sl


class LiquiditySweeps(_PivotScanner):
    id = "liquidity_sweeps"
    name = "Liquidity Sweeps"
    version = "1.0.0"
    description = "Sweeps of confirmed swing highs / swing lows (wick beyond, close back inside)."
    category = "liquidity"
    candle_priority = 45
    PARAMS = {
        "swing_length": {"default": 5, "type": "number", "label": "Swing length", "min": 1, "max": 50, "step": 1},
        "require_close_back": {"default": True, "type": "bool", "label": "Require close back inside"},
        "max_levels": {"default": 40, "type": "number", "label": "Max drawn levels", "min": 5, "max": 500, "step": 5},
        "bull_color": {"default": "#089981", "type": "color", "label": "Bullish colour"},
        "bear_color": {"default": "#f23645", "type": "color", "label": "Bearish colour"},
    }

    def _reset(self) -> None:
        self._scan_init()
        self.levels: list[Pool] = []
        self._seq = 0

    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        sh, sl = self._scan(bar)
        if sh:
            self._add("high", sh[1], sh[2], bar)
        if sl:
            self._add("low", sl[1], sl[2], bar)
        self._check(bar)

    def _add(self, kind: str, price: float, time: int, bar: Bar) -> None:
        self._seq += 1
        p = Pool(self._seq, kind, price, time, time, confirmed_at=bar.t)
        self.levels.append(p)
        cap = int(self.params["max_levels"])
        if len(self.levels) > cap:
            for old in self.levels[:-cap]:
                self.visuals.pop(f"liq:{old.pid}", None)
            del self.levels[:-cap]

    def _check(self, bar: Bar) -> None:
        need_close = bool(self.params["require_close_back"])
        for p in self.levels:
            if p.swept_at is not None or p.confirmed_at >= bar.t:
                continue
            if p.kind == "high" and bar.h > p.price:
                if need_close and bar.c >= p.price:
                    continue
                p.swept_at = bar.t
                p.status = "swept"
                self.emit("sweep_high", bar, direction="bearish", level=p.price,
                          poolId=p.pid, sweptLevelTime=p.first_time)
                self._draw(p)
            elif p.kind == "low" and bar.l < p.price:
                if need_close and bar.c <= p.price:
                    continue
                p.swept_at = bar.t
                p.status = "swept"
                self.emit("sweep_low", bar, direction="bullish", level=p.price,
                          poolId=p.pid, sweptLevelTime=p.first_time)
                self._draw(p)

    def _draw(self, p: Pool) -> None:
        col = self.params["bear_color"] if p.kind == "high" else self.params["bull_color"]
        self.put_visual(self.make_visual(
            "horizontalLine", f"liq:{p.pid}", start=p.first_time,
            end=p.swept_at, available_at=p.first_time,
            status="active" if p.status == "active" else "mitigated",
            price=p.price, extendRight=p.swept_at is None,
            style={"color": rgba(col, 0.7), "lineWidth": 1, "lineStyle": 2},
            label=("BSL" if p.kind == "high" else "SSL"),
        ))

    def swept(self, kind: str) -> Pool | None:
        for p in reversed(self.levels):
            if p.kind == kind and p.swept_at is not None:
                return p
        return None

    def get_state(self) -> dict:
        return {"levels": [p.to_dict() for p in self.levels[-10:]],
                "sweptHighs": len([p for p in self.levels if p.kind == "high" and p.swept_at]),
                "sweptLows": len([p for p in self.levels if p.kind == "low" and p.swept_at])}


class EqualHighsLows(_PivotScanner):
    id = "equal_highs_lows"
    name = "Equal Highs / Equal Lows"
    version = "1.0.0"
    description = "Pools of equal highs / lows (liquidity magnet) and their sweep."
    category = "liquidity"
    candle_priority = 44
    PARAMS = {
        "swing_length": {"default": 5, "type": "number", "label": "Swing length", "min": 1, "max": 50, "step": 1},
        "tolerance_ticks": {"default": 4, "type": "number", "label": "Equality tolerance (ticks)", "min": 0, "max": 100, "step": 1},
        "tick_size": {"default": 0.25, "type": "number", "label": "Tick size", "min": 0.0001, "step": 0.25},
        "max_pools": {"default": 25, "type": "number", "label": "Max pools", "min": 3, "max": 200, "step": 1},
    }

    def _reset(self) -> None:
        self._scan_init()
        self.pools: list[Pool] = []
        self._seq = 0
        self.tol = float(self.params["tolerance_ticks"]) * float(self.params["tick_size"])

    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        sh, sl = self._scan(bar)
        if sh:
            self._add("high", sh[1], sh[2], sh[0], bar)
        if sl:
            self._add("low", sl[1], sl[2], sl[0], bar)
        self._sweep(bar)

    def _add(self, kind: str, price: float, time: int, index: int, bar: Bar) -> None:
        for p in self.pools:
            if p.kind == kind and p.swept_at is None and abs(p.price - price) <= self.tol:
                p.price = (p.price * p.touches + price) / (p.touches + 1)
                p.touches += 1
                p.last_time = time
                p.members.append(index)
                self._draw(p)
                if p.touches == 2:
                    self.emit("equal_" + kind + "s", bar, direction="bearish" if kind == "high" else "bullish",
                              level=p.price, touches=p.touches, poolId=p.pid)
                return
        self._seq += 1
        p = Pool(self._seq, kind, price, time, time, confirmed_at=bar.t, members=[index])
        self.pools.append(p)
        cap = int(self.params["max_pools"])
        if len(self.pools) > cap:
            for old in self.pools[:-cap]:
                self.visuals.pop(f"eq:{old.pid}", None)
            del self.pools[:-cap]

    def _sweep(self, bar: Bar) -> None:
        for p in self.pools:
            if p.swept_at is not None or p.touches < 2 or p.confirmed_at >= bar.t:
                continue
            if p.kind == "high" and bar.h > p.price and bar.c < p.price:
                p.swept_at = bar.t
                p.status = "swept"
                self.emit("sweep_high", bar, direction="bearish", level=p.price,
                          touches=p.touches, poolId=p.pid, equal=True)
                self._draw(p)
            elif p.kind == "low" and bar.l < p.price and bar.c > p.price:
                p.swept_at = bar.t
                p.status = "swept"
                self.emit("sweep_low", bar, direction="bullish", level=p.price,
                          touches=p.touches, poolId=p.pid, equal=True)
                self._draw(p)

    def _draw(self, p: Pool) -> None:
        col = "#f23645" if p.kind == "high" else "#089981"
        self.put_visual(self.make_visual(
            "horizontalLine", f"eq:{p.pid}", start=p.first_time, end=p.swept_at,
            available_at=p.first_time,
            status="active" if p.swept_at is None else "mitigated",
            price=p.price, extendRight=p.swept_at is None,
            style={"color": rgba(col, 0.55), "lineWidth": 1, "lineStyle": 3},
            label=("EQH" if p.kind == "high" else "EQL"), touches=p.touches,
        ))

    def get_state(self) -> dict:
        return {"pools": [p.to_dict() for p in self.pools[-10:]],
                "unswept": len([p for p in self.pools if p.swept_at is None and p.touches >= 2])}
