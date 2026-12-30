"""Market Structure: swings, BOS, CHoCH and CISD.

Definitions used everywhere in this platform
--------------------------------------------
**Swing (pivot)** — bar ``i`` is a swing high when ``high[i]`` is the maximum of
``high[i-L .. i+L]`` (``L = swing_length``).  It is only *confirmed* at bar
``i+L`` and therefore only published from that bar onwards: no look-ahead.

**BOS (Break Of Structure)** — a candle *closes* beyond the most recent
confirmed swing point **in the direction of the prevailing trend**.  The trend
continues.

**CHoCH (Change Of Character)** — a candle *closes* beyond the most recent
confirmed swing point **against the prevailing trend**.  The trend flips.

**CISD (Change In State of Delivery)** — *not* a structure break.  It is the
close through the open of the origin candle of the last impulse leg: bullish
CISD = close above the open of the bearish leg that produced the lowest low of
the current leg; bearish CISD is symmetric.  CISD can therefore occur without
any swing being broken.  It is reported as its own event (``cisd``) and is
never mixed with CHoCH.

**Liquidity sweep** — a candle trades beyond a confirmed swing point but closes
back inside (``high > swing_high`` and ``close < swing_high``).  The swing is
then considered swept, which is the signal used by the Session Liquidity
strategy.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BaseIndicator, IndicatorContext

BULL = "bullish"
BEAR = "bearish"


@dataclass
class Swing:
    index: int
    price: float
    time: int
    kind: str               # "high" | "low"
    confirmed_at: int = 0
    broken: bool = False
    swept: bool = False

    def to_dict(self) -> dict:
        return {"index": self.index, "price": self.price, "time": self.time,
                "kind": self.kind, "confirmedAt": self.confirmed_at,
                "broken": self.broken, "swept": self.swept}


class MarketStructure(BaseIndicator):
    id = "market_structure"
    name = "Market Structure"
    version = "1.0.0"
    description = "Swings, BOS, CHoCH, CISD and liquidity sweeps with causal publish times."
    category = "structure"
    candle_priority = 60
    PARAMS = {
        "swing_length": {"default": 5, "type": "number", "label": "Swing length", "min": 1, "max": 50, "step": 1},
        "confirmation": {
            "default": "choch", "type": "select", "label": "Confirmation mode",
            "options": [["choch", "CHoCH"], ["cisd", "CISD"], ["either", "CHoCH or CISD"]],
        },
        "show_swings": {"default": True, "type": "bool", "label": "Show swings"},
        "show_structure": {"default": True, "type": "bool", "label": "Show BOS / CHoCH"},
        "show_cisd": {"default": True, "type": "bool", "label": "Show CISD"},
        "show_sweeps": {"default": True, "type": "bool", "label": "Show sweeps"},
        "color_bull": {"default": "#089981", "type": "color", "label": "Bullish colour"},
        "color_bear": {"default": "#f23645", "type": "color", "label": "Bearish colour"},
        "max_labels": {"default": 300, "type": "number", "label": "Max drawn structures", "min": 10, "max": 5000, "step": 10},
    }

    # ── state ────────────────────────────────────────────────────────────
    def _reset(self) -> None:
        self.highs: list[float] = []
        self.lows: list[float] = []
        self.closes: list[float] = []
        self.opens: list[float] = []
        self.ts: list[int] = []
        self.L = int(self.params["swing_length"])
        self.swings: list[Swing] = []
        self.last_swing_high: Swing | None = None
        self.last_swing_low: Swing | None = None
        self.trend: int = 0                       # 1 bullish, -1 bearish, 0 unknown
        self.last_bos: dict | None = None
        self.last_choch: dict | None = None
        self.last_cisd: dict | None = None
        self.bars_since_choch: int | None = None
        self.bars_since_bos: int | None = None
        self.bars_since_cisd: int | None = None
        # origin open of the current impulse leg (for CISD)
        self._leg_open_high: float | None = None   # highest open since the leg started
        self._leg_open_low: float | None = None    # lowest open since the leg started
        self._leg_extreme_low: float | None = None
        self._leg_extreme_high: float | None = None
        self._drawable = 0
        self.i = -1

    # ── main loop ────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        self.i += 1
        self.highs.append(bar.h)
        self.lows.append(bar.l)
        self.closes.append(bar.c)
        self.opens.append(bar.o)
        self.ts.append(bar.t)
        self.bars_seen += 1
        if self.bars_since_choch is not None:
            self.bars_since_choch += 1
        if self.bars_since_bos is not None:
            self.bars_since_bos += 1
        if self.bars_since_cisd is not None:
            self.bars_since_cisd += 1

        self._detect_pivots(bar)
        self._sweep_check(bar)
        self._structure_check(bar)
        self._cisd_check(bar)
        self._update_leg(bar)

    # ── pivots ───────────────────────────────────────────────────────────
    def _detect_pivots(self, bar: Bar) -> None:
        i = self.i - self.L          # candidate index, confirmed on the current bar
        if i < self.L:
            return
        highs, lows = self.highs, self.lows
        left_h = max(highs[i - self.L:i])
        right_h = max(highs[i + 1:i + self.L + 1])
        left_l = min(lows[i - self.L:i])
        right_l = min(lows[i + 1:i + self.L + 1])
        if highs[i] >= left_h and highs[i] > right_h:
            sw = Swing(i, highs[i], self.ts[i], "high", confirmed_at=bar.t)
            self.swings.append(sw)
            self.last_swing_high = sw
            self.emit("swing_high", bar, direction=BEAR, price=sw.price, level=sw.price,
                      swingTime=sw.time, swingIndex=i)
            if self.params["show_swings"]:
                self._draw_swing(sw)
        if lows[i] <= left_l and lows[i] < right_l:
            sw = Swing(i, lows[i], self.ts[i], "low", confirmed_at=bar.t)
            self.swings.append(sw)
            self.last_swing_low = sw
            self.emit("swing_low", bar, direction=BULL, price=sw.price, level=sw.price,
                      swingTime=sw.time, swingIndex=i)
            if self.params["show_swings"]:
                self._draw_swing(sw)

    def _draw_swing(self, sw: Swing) -> None:
        col = self.params["color_bear"] if sw.kind == "high" else self.params["color_bull"]
        self.put_visual(self.make_visual(
            "marker", f"ms:swing:{sw.index}", start=sw.time, end=sw.time,
            available_at=sw.confirmed_at, status="active",
            price=sw.price, position="aboveBar" if sw.kind == "high" else "belowBar",
            shape="circle", text="", size=0.6,
            style={"color": col, "opacity": 0.9},
        ))
        self._drawable += 1

    # ── liquidity sweeps of swing points ─────────────────────────────────
    def _sweep_check(self, bar: Bar) -> None:
        sh = self.last_swing_high
        if sh and not sh.broken and not sh.swept and bar.h > sh.price and bar.c < sh.price:
            sh.swept = True
            self.emit("sweep_high", bar, direction=BEAR, level=sh.price,
                      swingTime=sh.time, swingIndex=sh.index)
            if self.params["show_sweeps"]:
                self.put_visual(self.make_visual(
                    "marker", f"ms:sweepH:{sh.index}", start=bar.t, end=bar.t,
                    available_at=bar.t, status="active", price=bar.h, position="aboveBar",
                    shape="arrowDown", text="x",
                    style={"color": self.params["color_bear"]},
                ))
        sl = self.last_swing_low
        if sl and not sl.broken and not sl.swept and bar.l < sl.price and bar.c > sl.price:
            sl.swept = True
            self.emit("sweep_low", bar, direction=BULL, level=sl.price,
                      swingTime=sl.time, swingIndex=sl.index)
            if self.params["show_sweeps"]:
                self.put_visual(self.make_visual(
                    "marker", f"ms:sweepL:{sl.index}", start=bar.t, end=bar.t,
                    available_at=bar.t, status="active", price=bar.l, position="belowBar",
                    shape="arrowUp", text="x",
                    style={"color": self.params["color_bull"]},
                ))

    # ── BOS / CHoCH ──────────────────────────────────────────────────────
    def _structure_check(self, bar: Bar) -> None:
        sh, sl = self.last_swing_high, self.last_swing_low
        broke_up = sh is not None and not sh.broken and bar.c > sh.price
        broke_down = sl is not None and not sl.broken and bar.c < sl.price
        if broke_up:
            sh.broken = True
            kind = "bos" if self.trend == 1 else "choch"
            self._publish_structure(kind, BULL, bar, sh, stop_ref=sl.price if sl else bar.l)
        elif broke_down:
            sl.broken = True
            kind = "bos" if self.trend == -1 else "choch"
            self._publish_structure(kind, BEAR, bar, sl, stop_ref=sh.price if sh else bar.h)

    def _publish_structure(self, kind: str, direction: str, bar: Bar, swing: Swing,
                           stop_ref: float) -> None:
        rec = {
            "type": kind, "direction": direction, "time": bar.t, "level": swing.price,
            "swingTime": swing.time, "stopReference": stop_ref,
        }
        if kind == "bos":
            self.last_bos = rec
            self.bars_since_bos = 0
        else:
            self.last_choch = rec
            self.bars_since_choch = 0
            self.trend = 1 if direction == BULL else -1
            # a new leg starts: reset the CISD origin trackers
            self._leg_open_high = bar.o
            self._leg_open_low = bar.o
            self._leg_extreme_high = bar.h
            self._leg_extreme_low = bar.l
        self.emit(kind, bar, direction=direction, level=swing.price,
                  swingTime=swing.time, stopReference=stop_ref)
        if self.params["show_structure"]:
            col = self.params["color_bull"] if direction == BULL else self.params["color_bear"]
            self.put_visual(self.make_visual(
                "trendLine", f"ms:{kind}:{bar.t}:{direction}", start=swing.time, end=bar.t,
                available_at=bar.t, status="active",
                startPrice=swing.price, endPrice=swing.price,
                text=kind.upper(),
                style={"color": col, "lineWidth": 1, "lineStyle": 2},
                label=f"{kind.upper()}",
            ))

    # ── CISD ─────────────────────────────────────────────────────────────
    def _update_leg(self, bar: Bar) -> None:
        # keep the origin open of the current leg and its extreme
        if self._leg_open_low is None or bar.o < self._leg_open_low:
            self._leg_open_low = bar.o
        if self._leg_open_high is None or bar.o > self._leg_open_high:
            self._leg_open_high = bar.o
        if self._leg_extreme_low is None or bar.l < self._leg_extreme_low:
            self._leg_extreme_low = bar.l
        if self._leg_extreme_high is None or bar.h > self._leg_extreme_high:
            self._leg_extreme_high = bar.h

    def _cisd_check(self, bar: Bar) -> None:
        # Bullish CISD: after a new leg low the close goes back above the open of
        # the origin candle of the down leg (the highest open of the leg).
        if (self._leg_open_high is not None and self.i > 0
                and self.closes[self.i - 1] <= self._leg_open_high < bar.c
                and self.trend != 1):
            rec = {"type": "cisd", "direction": BULL, "time": bar.t, "level": self._leg_open_high}
            self.last_cisd = rec
            self.bars_since_cisd = 0
            self.emit("cisd", bar, direction=BULL, level=self._leg_open_high)
            if self.params["show_cisd"]:
                self._draw_cisd(bar, self._leg_open_high, BULL)
            self._leg_open_high = None
            self._leg_open_low = bar.o
        elif (self._leg_open_low is not None and self.i > 0
              and self.closes[self.i - 1] >= self._leg_open_low > bar.c
              and self.trend != -1):
            rec = {"type": "cisd", "direction": BEAR, "time": bar.t, "level": self._leg_open_low}
            self.last_cisd = rec
            self.bars_since_cisd = 0
            self.emit("cisd", bar, direction=BEAR, level=self._leg_open_low)
            if self.params["show_cisd"]:
                self._draw_cisd(bar, self._leg_open_low, BEAR)
            self._leg_open_low = None
            self._leg_open_high = bar.o

    def _draw_cisd(self, bar: Bar, level: float, direction: str) -> None:
        """Draw the CISD level.  Only the most recent lines are kept and each
        one stops where the next one starts, so the chart stays readable."""
        col = self.params["color_bull"] if direction == BULL else self.params["color_bear"]
        wid = f"ms:cisd:{bar.t}:{direction}"
        prev = getattr(self, "_last_cisd_wid", None)
        if prev and prev in self.visuals:
            self.visuals[prev]["endTime"] = bar.t
            self.visuals[prev]["extendRight"] = False
        self.put_visual(self.make_visual(
            "horizontalLine", wid, start=bar.t, end=None,
            available_at=bar.t, status="active", price=level, extendRight=True,
            style={"color": rgba(col, 0.45), "lineWidth": 1, "lineStyle": 1},
            label="CISD", kind="cisd",
        ))
        self._last_cisd_wid = wid
        queue = getattr(self, "_cisd_queue", None)
        if queue is None:
            queue = self._cisd_queue = []
        queue.append(wid)
        while len(queue) > 3:
            self.visuals.pop(queue.pop(0), None)

    # ── strategy facing API ──────────────────────────────────────────────
    def has_bullish_choch(self, within: int | None = None) -> bool:
        c = self.last_choch
        if not c or c["direction"] != BULL:
            return False
        return within is None or (self.bars_since_choch or 0) <= within

    def has_bearish_choch(self, within: int | None = None) -> bool:
        c = self.last_choch
        if not c or c["direction"] != BEAR:
            return False
        return within is None or (self.bars_since_choch or 0) <= within

    def has_bullish_cisd(self, within: int | None = None) -> bool:
        c = self.last_cisd
        if not c or c["direction"] != BULL:
            return False
        return within is None or (self.bars_since_cisd or 0) <= within

    def has_bearish_cisd(self, within: int | None = None) -> bool:
        c = self.last_cisd
        if not c or c["direction"] != BEAR:
            return False
        return within is None or (self.bars_since_cisd or 0) <= within

    def confirmation(self, direction: str) -> bool:
        """True when the configured confirmation mode fires for that direction."""
        mode = self.params["confirmation"]
        if mode == "choch":
            return self.has_bullish_choch() if direction == BULL else self.has_bearish_choch()
        if mode == "cisd":
            return self.has_bullish_cisd() if direction == BULL else self.has_bearish_cisd()
        if direction == BULL:
            return self.has_bullish_choch() or self.has_bullish_cisd()
        return self.has_bearish_choch() or self.has_bearish_cisd()

    def get_state(self) -> dict:
        return {
            "trend": "bullish" if self.trend == 1 else "bearish" if self.trend == -1 else "neutral",
            "lastSwingHigh": self.last_swing_high.to_dict() if self.last_swing_high else None,
            "lastSwingLow": self.last_swing_low.to_dict() if self.last_swing_low else None,
            "lastBos": self.last_bos,
            "lastChoch": self.last_choch,
            "lastCisd": self.last_cisd,
            "barsSinceChoch": self.bars_since_choch,
            "barsSinceBos": self.bars_since_bos,
            "barsSinceCisd": self.bars_since_cisd,
        }
