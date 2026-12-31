"""Market Structure: swings, BOS, CHoCH, protected level, sweeps and CISD.

The rules follow the reference Pine indicator *Structure BOS / CHoCH* one for
one, so a chart drawn here and the TradingView chart agree.

State kept per leg
------------------
``sh`` / ``sl``      last confirmed swing high / low, with the bar it sits on.
``shUsed`` / ``slUsed``  the level already produced its break (or price closed
                     beyond it) and can no longer give a signal.
``shSwept`` / ``slSwept``  the level was wicked through and price closed back
                     inside — the liquidity print, drawn as ``x``.
``trend``            +1 bullish, -1 bearish, 0 unknown.
``prot`` / ``protBar``   the **protected level** of the current leg: the
                     origin of the leg (low when bullish, high when bearish).
                     It is what a CHoCH has to break.
``protSwept``        the protected level was wicked through and closed back.

Rules (evaluated on closed candles only)
---------------------------------------
* a swing high/low is a pivot confirmed ``swing_length`` bars later — the
  levels are only published from that confirmation bar, never earlier;
* **CHoCH** — ``close < prot`` while the trend is bullish, ``close > prot``
  while it is bearish.  The leg flips and the new protected level is the
  extreme (low for a bullish flip, high for a bearish flip) reached since the
  bar the broken level was born on.  That extreme is also the stop reference;
* **BOS** — the trend does not flip: ``close > sh`` (bullish, ``trend >= 0``)
  or ``close < sl`` (bearish, ``trend <= 0``) on a level that was not used
  yet.  The new protected level is the opposite extreme since the swing bar;
* a **sweep** is a wick beyond a live level whose close comes back inside;
* a level closed through is marked used and never signals again.

**CISD (Change In State of Delivery)** is *not* a structure break and is
reported as its own event (``cisd``), never as a CHoCH: bullish CISD is the
close above the open of the origin candle of the last down leg, bearish CISD
is symmetric.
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
    version = "2.1.0"
    description = ("Swings, protected level, BOS, CHoCH, sweeps and CISD — same "
                   "rules as the reference Structure BOS / CHoCH script.")
    category = "structure"
    candle_priority = 60
    PARAMS = {
        "swing_length": {"default": 5, "type": "number", "label": "Swing length", "min": 1, "max": 50, "step": 1},
        "atr_filter": {"default": 0.0, "type": "number", "label": "ATR filter (0 = off)",
                       "min": 0.0, "max": 10.0, "step": 0.25},
        "confirmation": {
            "default": "choch", "type": "select", "label": "Confirmation mode",
            "options": [["choch", "CHoCH"], ["cisd", "CISD"], ["either", "CHoCH or CISD"]],
        },
        "show_swings": {"default": False, "type": "bool", "label": "Show swings"},
        "show_structure": {"default": True, "type": "bool", "label": "Show BOS / CHoCH"},
        "show_protected": {"default": True, "type": "bool", "label": "Show the protected level"},
        "show_sweeps": {"default": True, "type": "bool", "label": "Show sweeps"},
        "show_cisd": {"default": True, "type": "bool", "label": "Show CISD"},
        "color_bull": {"default": "#089981", "type": "color", "label": "Bullish colour"},
        "color_bear": {"default": "#f23645", "type": "color", "label": "Bearish colour"},
        # barcolor(): the candles take the colour of the structure trend
        "color_candles": {"default": True, "type": "bool", "label": "Colour the candles"},
        "candle_up": {"default": "#089981", "type": "color", "label": "Bullish structure"},
        "candle_dn": {"default": "#f23645", "type": "color", "label": "Bearish structure"},
        "candle_neutral": {"default": "#787b86", "type": "color", "label": "Neutral structure"},
        "max_labels": {"default": 300, "type": "number", "label": "Max drawn structures",
                       "min": 10, "max": 5000, "step": 10},
    }

    # ── state ────────────────────────────────────────────────────────────
    def _reset(self) -> None:
        self.highs: list[float] = []
        self.lows: list[float] = []
        self.closes: list[float] = []
        self.opens: list[float] = []
        self.ts: list[int] = []
        self.L = int(self.params["swing_length"])

        # live levels (Pine: sh/shBar/shUsed/shSwept, sl/…, prot/…)
        self.sh: float | None = None
        self.sh_bar: int | None = None
        self.sh_used: bool = True
        self.sh_swept: bool = False
        self.sl: float | None = None
        self.sl_bar: int | None = None
        self.sl_used: bool = True
        self.sl_swept: bool = False
        self.trend: int = 0
        self.prot: float | None = None
        self.prot_bar: int | None = None
        self.prot_swept: bool = False

        self.swings: list[Swing] = []
        self.last_swing_high: Swing | None = None
        self.last_swing_low: Swing | None = None
        self.last_bos: dict | None = None
        self.last_choch: dict | None = None
        self.last_cisd: dict | None = None
        self.bars_since_choch: int | None = None
        self.bars_since_bos: int | None = None
        self.bars_since_cisd: int | None = None

        # ATR (Wilder) for the optional filter
        self.atr: float | None = None
        self._atr_prev_close: float | None = None
        self._tr: list[float] = []

        # origin of the current impulse leg (CISD)
        self._leg_open_high: float | None = None
        self._leg_open_low: float | None = None
        self._leg_extreme_high: float | None = None
        self._leg_extreme_low: float | None = None

        # bookkeeping of the drawn levels (ids of the visuals still on the chart)
        self._last_prot_wid: str | None = None
        self._prot_queue: list[str] = []
        self._last_cisd_wid: str | None = None
        self._cisd_queue: list[str] = []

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

        self._update_atr(bar)
        self._detect_pivots(bar)
        self._structure_check(bar)
        self._cisd_check(bar)
        self._update_leg(bar)
        self._colour_candle(bar)

    # ── barcolor() ───────────────────────────────────────────────────────
    def _colour_candle(self, bar: Bar) -> None:
        """Paint the candle with the colour of the structure trend."""
        if not self.params.get("color_candles"):
            return
        if self.trend == 1:
            colour = self.params["candle_up"]
        elif self.trend == -1:
            colour = self.params["candle_dn"]
        else:
            colour = self.params["candle_neutral"]
        self.set_candle_color(bar, colour)

    # ── ATR ──────────────────────────────────────────────────────────────
    def _update_atr(self, bar: Bar) -> None:
        if self._atr_prev_close is None:
            tr = bar.h - bar.l
        else:
            pc = self._atr_prev_close
            tr = max(bar.h - bar.l, abs(bar.h - pc), abs(bar.l - pc))
        self._atr_prev_close = bar.c
        self._tr.append(tr)
        if len(self._tr) >= 14:
            if self.atr is None:
                self.atr = sum(self._tr[-14:]) / 14
            else:
                self.atr = (self.atr * 13 + tr) / 14

    # ── pivots ───────────────────────────────────────────────────────────
    def _detect_pivots(self, bar: Bar) -> None:
        """A pivot on bar ``i = self.i - L`` is only known on the current bar."""
        # the length may have been changed by a strategy after initialize()
        self.L = max(1, int(self.params["swing_length"]))
        i = self.i - self.L
        if i < self.L:
            return
        highs, lows = self.highs, self.lows
        left_h = max(highs[i - self.L:i])
        right_h = max(highs[i + 1:i + self.L + 1])
        left_l = min(lows[i - self.L:i])
        right_l = min(lows[i + 1:i + self.L + 1])
        mult = float(self.params["atr_filter"] or 0.0)
        atr = self.atr if (mult and self.atr is not None) else None

        if highs[i] >= left_h and highs[i] > right_h:
            if mult == 0 or atr is None or self.sl is None or highs[i] - self.sl >= mult * atr:
                sh = highs[i]
                sw = Swing(i, sh, self.ts[i], "high", confirmed_at=bar.t)
                self.swings.append(sw)
                self.last_swing_high = sw
                self.sh, self.sh_bar = sh, i
                self.sh_used = False
                self.sh_swept = False
                self.emit("swing_high", bar, direction=BEAR, price=sh, level=sh,
                          swingTime=sw.time, swingIndex=i)
                if self.params["show_swings"]:
                    self._draw_swing(sw)

        if lows[i] <= left_l and lows[i] < right_l:
            if mult == 0 or atr is None or self.sh is None or self.sh - lows[i] >= mult * atr:
                sl = lows[i]
                sw = Swing(i, sl, self.ts[i], "low", confirmed_at=bar.t)
                self.swings.append(sw)
                self.last_swing_low = sw
                self.sl, self.sl_bar = sl, i
                self.sl_used = False
                self.sl_swept = False
                self.emit("swing_low", bar, direction=BULL, price=sl, level=sl,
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

    # ── extreme since a bar (Pine f_extreme) ─────────────────────────────
    def _extreme(self, from_bar: int | None, is_high: bool) -> tuple[float, int]:
        """Most recent extreme high/low between ``from_bar`` and the current
        bar.  The loop runs from the current bar backwards and only a strictly
        better price replaces it, exactly like the reference script."""
        prices = self.highs if is_high else self.lows
        start = self.i if from_bar is None else min(from_bar, self.i)
        best = prices[self.i]
        best_bar = self.i
        for k in range(self.i, start - 1, -1):
            better = prices[k] > best if is_high else prices[k] < best
            if better:
                best = prices[k]
                best_bar = k
        return best, best_bar

    # ── BOS / CHoCH / sweeps ─────────────────────────────────────────────
    def _structure_check(self, bar: Bar) -> None:
        prot = self.prot
        choch_dn = self.trend == 1 and prot is not None and bar.c < prot
        choch_up = self.trend == -1 and prot is not None and bar.c > prot
        bos_up = (not choch_dn and not choch_up and self.trend >= 0
                  and self.sh is not None and not self.sh_used and bar.c > self.sh)
        bos_dn = (not choch_dn and not choch_up and self.trend <= 0
                  and self.sl is not None and not self.sl_used and bar.c < self.sl)

        if choch_dn or choch_up or bos_up or bos_dn:
            if choch_dn:
                direction, kind = BEAR, "choch"
                level, origin = prot, self.prot_bar
                new_prot, new_bar = self._extreme(origin, True)
                self.trend = -1
            elif choch_up:
                direction, kind = BULL, "choch"
                level, origin = prot, self.prot_bar
                new_prot, new_bar = self._extreme(origin, False)
                self.trend = 1
            elif bos_up:
                direction, kind = BULL, "bos"
                level, origin = self.sh, self.sh_bar
                new_prot, new_bar = self._extreme(origin, False)
                self.trend = 1
            else:
                direction, kind = BEAR, "bos"
                level, origin = self.sl, self.sl_bar
                new_prot, new_bar = self._extreme(origin, True)
                self.trend = -1

            # the level that was just broken can never signal again
            if kind == "bos":
                if direction == BULL:
                    self.sh_used = True
                    self._mark_swing_broken("high", level)
                else:
                    self.sl_used = True
                    self._mark_swing_broken("low", level)
            elif direction == BULL:
                self._mark_swing_broken("low", level)
            else:
                self._mark_swing_broken("high", level)

            self.prot, self.prot_bar = new_prot, new_bar
            self.prot_swept = False
            self._publish_structure(kind, direction, bar, level, origin, stop_ref=new_prot)
        else:
            self._sweep_check(bar)

        # "un niveau déjà dépassé en clôture ne peut plus donner de signal"
        if self.sh is not None and bar.c > self.sh:
            self.sh_used = True
        if self.sl is not None and bar.c < self.sl:
            self.sl_used = True

    def _mark_swing_broken(self, kind: str, price: float) -> None:
        sw = self.last_swing_high if kind == "high" else self.last_swing_low
        if sw is not None and sw.price == price:
            sw.broken = True

    def _sweep_check(self, bar: Bar) -> None:
        if (self.sh is not None and not self.sh_used and not self.sh_swept
                and bar.h > self.sh and bar.c <= self.sh):
            self.sh_swept = True
            if self.last_swing_high is not None and self.last_swing_high.price == self.sh:
                self.last_swing_high.swept = True
            self.emit("sweep_high", bar, direction=BEAR, level=self.sh,
                      swingIndex=self.sh_bar)
            self._draw_sweep(bar, bar.h, self.sh, BEAR, "high")

        if (self.sl is not None and not self.sl_used and not self.sl_swept
                and bar.l < self.sl and bar.c >= self.sl):
            self.sl_swept = True
            if self.last_swing_low is not None and self.last_swing_low.price == self.sl:
                self.last_swing_low.swept = True
            self.emit("sweep_low", bar, direction=BULL, level=self.sl,
                      swingIndex=self.sl_bar)
            self._draw_sweep(bar, bar.l, self.sl, BULL, "low")

        # protected level of the current leg
        if not self.prot_swept and self.prot is not None and self.prot != self.sl:
            if self.trend == 1 and bar.l < self.prot and bar.c >= self.prot:
                self.prot_swept = True
                self.emit("sweep_protected", bar, direction=BULL, level=self.prot)
                self._draw_sweep(bar, bar.l, self.prot, BULL, "low")
        if not self.prot_swept and self.prot is not None and self.prot != self.sh:
            if self.trend == -1 and bar.h > self.prot and bar.c <= self.prot:
                self.prot_swept = True
                self.emit("sweep_protected", bar, direction=BEAR, level=self.prot)
                self._draw_sweep(bar, bar.h, self.prot, BEAR, "high")

    def _draw_sweep(self, bar: Bar, price: float, level: float, direction: str,
                    side: str) -> None:
        if not self.params["show_sweeps"]:
            return
        col = self.params["color_bull"] if direction == BULL else self.params["color_bear"]
        self.put_visual(self.make_visual(
            "marker", f"ms:sweep:{bar.t}:{side}", start=bar.t, end=bar.t,
            available_at=bar.t, status="active", price=price,
            position="aboveBar" if side == "high" else "belowBar",
            shape="x", text="x", size=0.7,
            style={"color": col},
        ))
        self._drawable += 1

    def _publish_structure(self, kind: str, direction: str, bar: Bar, level: float | None,
                           origin: int | None, stop_ref: float) -> None:
        start_ts = self.ts[origin] if origin is not None and 0 <= origin < len(self.ts) else bar.t
        rec = {
            "type": kind, "direction": direction, "time": bar.t, "level": level,
            "swingTime": start_ts, "stopReference": stop_ref,
        }
        if kind == "bos":
            self.last_bos = rec
            self.bars_since_bos = 0
        else:
            self.last_choch = rec
            self.bars_since_choch = 0
            # a new leg starts: reset the CISD origin trackers
            self._leg_open_high = bar.o
            self._leg_open_low = bar.o
            self._leg_extreme_high = bar.h
            self._leg_extreme_low = bar.l

        self.emit(kind, bar, direction=direction, level=level,
                  swingTime=start_ts, stopReference=stop_ref,
                  protected=stop_ref)

        if self.params["show_structure"] and level is not None:
            col = self.params["color_bull"] if direction == BULL else self.params["color_bear"]
            self.put_visual(self.make_visual(
                "trendLine", f"ms:{kind}:{bar.t}:{direction}", start=start_ts, end=bar.t,
                available_at=bar.t, status="active",
                startPrice=level, endPrice=level,
                text=kind.upper(),
                style={"color": col, "lineWidth": 1, "lineStyle": 2},
                label=kind.upper(),
            ))
            self._drawable += 1
        if self.params["show_protected"]:
            self._draw_protected(bar)

    def _draw_protected(self, bar: Bar) -> None:
        """Draw the protected level of the current leg; each leg gets its own
        segment and only the last few are kept so the chart stays readable."""
        if self.prot is None or self.trend == 0:
            return
        col = self.params["color_bull"] if self.trend == 1 else self.params["color_bear"]
        start_ts = self.ts[self.prot_bar] if self.prot_bar is not None else bar.t
        wid = f"ms:prot:{start_ts}:{self.trend}"
        prev = self._last_prot_wid
        if prev and prev != wid and prev in self.visuals:
            self.visuals[prev]["endTime"] = bar.t
            self.visuals[prev]["extendRight"] = False
        self.put_visual(self.make_visual(
            "horizontalLine", wid, start=start_ts, end=None,
            available_at=bar.t, status="active", price=self.prot, extendRight=True,
            style={"color": rgba(col, 0.55), "lineWidth": 1, "lineStyle": 0},
            label="", kind="protected",
        ))
        self._last_prot_wid = wid
        queue = self._prot_queue
        if wid not in queue:
            queue.append(wid)
        while len(queue) > 3:
            self.visuals.pop(queue.pop(0), None)

    # ── CISD ─────────────────────────────────────────────────────────────
    def _update_leg(self, bar: Bar) -> None:
        if self._leg_open_low is None or bar.o < self._leg_open_low:
            self._leg_open_low = bar.o
        if self._leg_open_high is None or bar.o > self._leg_open_high:
            self._leg_open_high = bar.o
        if self._leg_extreme_low is None or bar.l < self._leg_extreme_low:
            self._leg_extreme_low = bar.l
        if self._leg_extreme_high is None or bar.h > self._leg_extreme_high:
            self._leg_extreme_high = bar.h

    def _cisd_check(self, bar: Bar) -> None:
        """CISD is its own event: a close through the open of the origin candle
        of the last impulse leg.  It never changes the trend."""
        if (self._leg_open_high is not None and self.i > 0
                and self.closes[self.i - 1] <= self._leg_open_high < bar.c
                and self.trend != 1):
            rec = {"type": "cisd", "direction": BULL, "time": bar.t,
                   "level": self._leg_open_high}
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
            rec = {"type": "cisd", "direction": BEAR, "time": bar.t,
                   "level": self._leg_open_low}
            self.last_cisd = rec
            self.bars_since_cisd = 0
            self.emit("cisd", bar, direction=BEAR, level=self._leg_open_low)
            if self.params["show_cisd"]:
                self._draw_cisd(bar, self._leg_open_low, BEAR)
            self._leg_open_low = None
            self._leg_open_high = bar.o

    def _draw_cisd(self, bar: Bar, level: float, direction: str) -> None:
        col = self.params["color_bull"] if direction == BULL else self.params["color_bear"]
        wid = f"ms:cisd:{bar.t}:{direction}"
        prev = self._last_cisd_wid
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
        queue = self._cisd_queue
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

    def has_bullish_bos(self, within: int | None = None) -> bool:
        b = self.last_bos
        if not b or b["direction"] != BULL:
            return False
        return within is None or (self.bars_since_bos or 0) <= within

    def has_bearish_bos(self, within: int | None = None) -> bool:
        b = self.last_bos
        if not b or b["direction"] != BEAR:
            return False
        return within is None or (self.bars_since_bos or 0) <= within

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
            "protectedLevel": self.prot,
            "protectedSince": (self.ts[self.prot_bar]
                               if self.prot_bar is not None and self.prot_bar < len(self.ts) else None),
            "protectedSwept": self.prot_swept,
            "swingHigh": self.sh,
            "swingLow": self.sl,
            "lastSwingHigh": self.last_swing_high.to_dict() if self.last_swing_high else None,
            "lastSwingLow": self.last_swing_low.to_dict() if self.last_swing_low else None,
            "lastBos": self.last_bos,
            "lastChoch": self.last_choch,
            "lastCisd": self.last_cisd,
            "barsSinceChoch": self.bars_since_choch,
            "barsSinceBos": self.bars_since_bos,
            "barsSinceCisd": self.bars_since_cisd,
        }
