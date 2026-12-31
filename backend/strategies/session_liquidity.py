"""Session Liquidity Sweep + CHoCH — the reference strategy.

State machine
-------------
::

    WAITING_FOR_SWEEP → LIQUIDITY_SWEPT → WAITING_FOR_CHOCH → CHOCH_CONFIRMED
                      → ENTRY_PENDING → POSITION_OPEN → POSITION_CLOSED

Definitions used
----------------
**Sweep** — *after* a session has closed, a bar trades strictly beyond its
final High (sell side of the upper level) or its final Low (buy side):
``low < session_low`` for a long setup, ``high > session_high`` for a short
setup.  The sweep timestamp is the open time of the bar that did it.  A bar that
merely *touches* the level is not a sweep.

**CHoCH** — the first candle *close* beyond the **protected level** of the
current leg (see ``market_structure``, same rules as the reference *Structure
BOS / CHoCH* script): ``close < prot`` while the structure is bullish,
``close > prot`` while it is bearish.  A BOS never flips the trend, so it never
confirms.  A bullish CHoCH confirms a long, a bearish CHoCH confirms a short.

**Stop Loss** — the protected level the CHoCH created: the origin of the new
leg (the lowest low reached since the bar the broken level was born on for a
long, the highest high for a short), plus an optional buffer in ticks.

**Entry** — market order placed when the CHoCH is confirmed; the execution
engine fills it at the **open of the next candle**.
"""
from __future__ import annotations

from ..core.tz import NY, parse_hhmm
from ..core.types import Bar
from ..core.visuals import rgba
from ..execution.models import Order
from .base import BULL, BEAR, BaseStrategy, StrategyContext

WAITING = "WAITING_FOR_SWEEP"
SWEPT = "LIQUIDITY_SWEPT"
WAITING_CHOCH = "WAITING_FOR_CHOCH"
CHOCH_CONFIRMED = "CHOCH_CONFIRMED"
ENTRY_PENDING = "ENTRY_PENDING"
POSITION_OPEN = "POSITION_OPEN"
POSITION_CLOSED = "POSITION_CLOSED"

SESSION_KEYS = ["pre_market", "or_15", "or_30", "asia", "london", "ny_am"]


class SessionLiquiditySweep(BaseStrategy):
    id = "session_liquidity"
    name = "Session Liquidity Sweep + CHoCH"
    version = "1.1.0"
    description = ("Takes liquidity below/above a closed session extreme, waits for a "
                   "confirmed CHoCH (or CISD) and enters on the next candle open.")

    INDICATORS = {
        "sessions": {"id": "sessions", "params": {"pre_market_enabled": True,
                                                  "or_15_enabled": True,
                                                  "or_30_enabled": True,
                                                  "ny_am_enabled": True,
                                                  "asia_enabled": False,
                                                  "london_enabled": False}},
        "structure": {"id": "market_structure", "params": {"swing_length": 5}},
        "fvg": {"id": "fvg", "params": {"max_zones": 20}},
        "atr": {"id": "atr", "params": {"period": 14}},
        "trend_htf": {"id": "ema", "timeframe": "5m", "params": {"period": 50}},
    }

    PARAMS = {
        "watch_sessions": {"default": ["pre_market", "or_15", "or_30"], "type": "multiselect",
                           "label": "Sessions to watch", "options": SESSION_KEYS},
        "swing_length": {"default": 5, "type": "number", "label": "Structure length",
                         "min": 2, "max": 50, "step": 1},
        "structure_atr_filter": {"default": 0.0, "type": "number",
                                 "label": "Structure ATR filter (0 = off)",
                                 "min": 0.0, "max": 10.0, "step": 0.25},
        "confirmation": {"default": "choch", "type": "select", "label": "Confirmation",
                         "options": [["choch", "CHoCH"], ["cisd", "CISD"], ["either", "CHoCH or CISD"]]},
        "max_trades_per_session": {"default": 1, "type": "number", "label": "Max trades per session",
                                   "min": 1, "max": 10, "step": 1},
        "max_delay_after_sweep": {"default": 3600, "type": "number",
                                  "label": "Max delay after sweep (seconds)",
                                  "min": 60, "max": 14400, "step": 60},
        "sl_buffer_ticks": {"default": 2, "type": "number", "label": "Stop buffer (ticks)",
                            "min": 0, "max": 200, "step": 1},
        "risk_reward": {"default": 1.0, "type": "number", "label": "Risk / Reward",
                        "min": 0.25, "max": 10, "step": 0.25},
        "fixed_tp_points": {"default": 0.0, "type": "number", "label": "Fixed TP (points, 0 = RR)",
                            "min": 0, "max": 500, "step": 1},
        "min_sl_points": {"default": 0.0, "type": "number", "label": "Minimum SL distance (points)",
                          "min": 0, "max": 500, "step": 1},
        "max_sl_points": {"default": 0.0, "type": "number", "label": "Maximum SL distance (points, 0 = off)",
                          "min": 0, "max": 500, "step": 1},
        "entry_cutoff": {"default": "11:30", "type": "time", "label": "No entry after (NY)"},
        "force_close": {"default": "12:00", "type": "time", "label": "Force close at (NY)"},
        "allow_long": {"default": True, "type": "bool", "label": "Long enabled"},
        "allow_short": {"default": True, "type": "bool", "label": "Short enabled"},
        "fvg_filter": {"default": False, "type": "bool", "label": "Require an FVG in trade direction"},
        "mtf_filter": {"default": False, "type": "bool", "label": "Higher timeframe trend filter"},
        "volatility_filter": {"default": False, "type": "bool", "label": "ATR volatility filter"},
        "min_atr_points": {"default": 0.0, "type": "number", "label": "Min ATR (points)", "min": 0, "step": 1},
        "max_atr_points": {"default": 0.0, "type": "number", "label": "Max ATR (points, 0 = off)", "min": 0, "step": 1},
        "trend_filter": {"default": False, "type": "bool", "label": "Structure trend filter"},
    }

    # ── helpers ──────────────────────────────────────────────────────────
    @property
    def sessions_to_watch(self) -> list[str]:
        return list(self.params["watch_sessions"] or [])

    def _ny_minutes(self, ts: int) -> int:
        return NY.minutes(ts)

    # ── lifecycle ────────────────────────────────────────────────────────
    def initialize(self, context: StrategyContext) -> None:
        self.ctx = context
        ctx = context
        ctx.set("phase", WAITING)
        ctx.set("day", None)
        ctx.set("swept", [])
        ctx.set("entries_today", 0)
        ctx.set("trades_per_session", {})
        ctx.set("pending", None)
        ctx.set("sweeps_by_session", {})
        self._apply_indicator_param()

    def _apply_indicator_param(self) -> None:
        # propagate the optimisable params to the declared indicators
        ctx = self.ctx
        assert ctx is not None
        ctx.indicator("structure").params["swing_length"] = int(self.params["swing_length"])
        ctx.indicator("structure").params["confirmation"] = self.params["confirmation"]
        ctx.indicator("structure").params["atr_filter"] = float(
            self.params.get("structure_atr_filter") or 0.0)

    # ── main loop ────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, ctx: StrategyContext) -> None:
        day = (bar.t + NY.offset(bar.t)) // 86400
        if ctx.get("day") != day:
            ctx.set("day", day)
            ctx.set("entries_today", 0)
            ctx.set("swept", [])
            ctx.set("phase", WAITING)
            ctx.set("pending", None)

        minutes = self._ny_minutes(bar.t)
        cutoff = parse_hhmm(self.params["entry_cutoff"])
        force = parse_hhmm(self.params["force_close"])

        if ctx.in_position and minutes >= force:
            ctx.close_position("session_force_close")
            ctx.set("phase", POSITION_CLOSED)
            return

        if minutes < cutoff:
            self._detect_sweeps(bar, ctx)
            self._check_confirmation(bar, ctx)
        self._expire_stale(bar, ctx)

    # ── sweep detection ──────────────────────────────────────────────────
    def _detect_sweeps(self, bar: Bar, ctx: StrategyContext) -> None:
        sessions = ctx.indicator("sessions")
        swept: list[dict] = ctx.get("swept", [])
        for name in self.sessions_to_watch:
            inst = sessions.last_complete(name)
            if inst is None or not inst.complete:
                continue
            if inst.low_swept_at == bar.t:
                swept.append({"session": name, "side": "low", "level": inst.low,
                              "time": bar.t, "sessionHigh": inst.high,
                              "sessionLow": inst.low, "sessionStart": inst.start_ts})
                ctx.set("phase", WAITING_CHOCH)
                ctx.note("sweep of session low", session=name, level=inst.low)
            if inst.high_swept_at == bar.t:
                swept.append({"session": name, "side": "high", "level": inst.high,
                              "time": bar.t, "sessionHigh": inst.high,
                              "sessionLow": inst.low, "sessionStart": inst.start_ts})
                ctx.set("phase", WAITING_CHOCH)
                ctx.note("sweep of session high", session=name, level=inst.high)
        ctx.set("swept", swept[-8:])

    def _expire_stale(self, bar: Bar, ctx: StrategyContext) -> None:
        swept = ctx.get("swept", [])
        if not swept:
            return
        max_delay = int(self.params["max_delay_after_sweep"])
        recent = [s for s in swept if bar.t - s["time"] <= max_delay]
        if len(recent) != len(swept):
            ctx.set("swept", recent)
            if not recent and ctx.get("phase") in (SWEPT, WAITING_CHOCH):
                ctx.set("phase", WAITING)
                ctx.ignore("sweep expired before confirmation")

    # ── confirmation & entry ─────────────────────────────────────────────
    def _check_confirmation(self, bar: Bar, ctx: StrategyContext) -> None:
        if ctx.in_position or ctx.get("pending") is not None:
            return
        swept = ctx.get("swept", [])
        if not swept:
            return
        structure = ctx.indicator("structure")

        for side in ("low", "high"):
            levels = [s for s in swept if s["side"] == side]
            if not levels:
                continue
            bullish = side == "low"
            if bullish and not self.params["allow_long"]:
                continue
            if not bullish and not self.params["allow_short"]:
                continue
            direction = BULL if bullish else BEAR
            confirmed = self._confirmed(structure, direction)
            if not confirmed:
                continue
            if not self._filters_pass(bar, ctx, direction):
                continue
            self._enter(bar, ctx, direction, levels, structure, swept)
            return

    def _confirmed(self, structure, direction: str) -> bool:
        mode = self.params["confirmation"]
        if mode == "choch":
            ok = structure.has_bullish_choch(within=0) if direction == BULL \
                else structure.has_bearish_choch(within=0)
        elif mode == "cisd":
            ok = structure.has_bullish_cisd(within=0) if direction == BULL \
                else structure.has_bearish_cisd(within=0)
        else:
            ok = structure.confirmation(direction)
        return bool(ok)

    def _filters_pass(self, bar: Bar, ctx: StrategyContext, direction: str) -> bool:
        if self.params["fvg_filter"]:
            fvg = ctx.indicator("fvg")
            want = "bullish" if direction == BULL else "bearish"
            if not fvg.active_zones(want):
                ctx.ignore("fvg filter", direction=direction)
                return False
        if self.params["mtf_filter"]:
            ema = ctx.indicator("trend_htf").get_state().get("ema")
            if ema is None:
                ctx.ignore("mtf filter not ready")
                return False
            if direction == BULL and bar.c < ema:
                ctx.ignore("mtf filter: below HTF EMA")
                return False
            if direction == BEAR and bar.c > ema:
                ctx.ignore("mtf filter: above HTF EMA")
                return False
        if self.params["volatility_filter"]:
            atr = ctx.indicator("atr").get_state().get("atr")
            if atr is None:
                ctx.ignore("atr not ready")
                return False
            lo = float(self.params["min_atr_points"])
            hi = float(self.params["max_atr_points"])
            if lo and atr < lo:
                ctx.ignore("atr below minimum")
                return False
            if hi and atr > hi:
                ctx.ignore("atr above maximum")
                return False
        if self.params["trend_filter"]:
            trend = ctx.indicator("structure").get_state().get("trend")
            if direction == BULL and trend == "bearish":
                ctx.ignore("structure trend filter")
                return False
            if direction == BEAR and trend == "bullish":
                ctx.ignore("structure trend filter")
                return False
        return True

    def _enter(self, bar: Bar, ctx: StrategyContext, direction: str,
               levels: list[dict], structure, all_swept: list[dict]) -> None:
        spec = ctx.engine.spec
        tick = spec.tick_size
        buffer = float(self.params["sl_buffer_ticks"]) * tick
        last_choch = structure.last_choch or {}
        ref = last_choch.get("stopReference")
        if ref is None:
            ctx.ignore("no stop reference", direction=direction)
            return

        if direction == BULL:
            stop = ref - buffer
            risk_points = bar.c - stop
        else:
            stop = ref + buffer
            risk_points = stop - bar.c

        if risk_points <= 0:
            ctx.ignore("invalid stop distance", direction=direction)
            return
        min_sl = float(self.params["min_sl_points"])
        max_sl = float(self.params["max_sl_points"])
        if min_sl and risk_points < min_sl:
            ctx.ignore("stop distance below minimum", points=risk_points)
            return
        if max_sl and risk_points > max_sl:
            ctx.ignore("stop distance above maximum", points=risk_points)
            return

        # The take profit is expressed relative to the *fill* price: the execution
        # engine derives it from ``meta.rr`` (or ``meta.fixedTpPoints``) so the
        # risk/reward ratio is exact even though the fill happens on the next open.
        fixed_tp = float(self.params["fixed_tp_points"])
        rr = float(self.params["risk_reward"])
        if fixed_tp > 0:
            tp = bar.c + fixed_tp if direction == BULL else bar.c - fixed_tp
            tp_meta: dict = {"fixedTpPoints": fixed_tp}
        else:
            tp = bar.c + rr * risk_points if direction == BULL else bar.c - rr * risk_points
            tp_meta = {"rr": rr}

        session_name = levels[-1]["session"]
        counts = ctx.get("trades_per_session", {})
        key = f"{session_name}:{levels[-1]['sessionStart']}"
        limit = int(self.params["max_trades_per_session"])
        if counts.get(key, 0) >= limit:
            ctx.ignore("max trades per session reached", session=session_name)
            return

        meta = {
            "session": session_name,
            "liquidityLevels": [
                {"session": s["session"], "side": s["side"], "level": s["level"],
                 "sweptAt": s["time"]} for s in all_swept
            ],
            "sweepTime": min(s["time"] for s in levels),
            "chochTime": (structure.last_choch or {}).get("time"),
            "entryReason": f"{self.params['confirmation'].upper()} after sweep of {session_name} "
                           f"{levels[-1]['side']} @ {levels[-1]['level']:.2f}",
            "stopReference": ref,
            **tp_meta,
        }

        if direction == BULL:
            order = ctx.buy(1.0, stop_loss=stop, reason="session_liquidity",
                            tag=direction, meta=meta)
        else:
            order = ctx.sell(1.0, stop_loss=stop, reason="session_liquidity",
                             tag=direction, meta=meta)

        counts[key] = counts.get(key, 0) + 1
        ctx.set("trades_per_session", counts)
        ctx.set("pending", {"direction": direction, "stop": stop, "tp": tp,
                            "riskPoints": risk_points, "level": bar.c})
        ctx.set("phase", ENTRY_PENDING)
        ctx.set("swept", [])
        ctx.note("entry submitted", direction=direction, price=bar.c, stop=stop, tp=tp,
                 session=session_name)

        # annotate the chart with the liquidity level that was taken
        for s in levels:
            ctx.annotate("horizontalLine", f"strat:liq:{s['session']}:{s['time']}",
                         startTime=s["time"], endTime=None, availableAt=s["time"],
                         price=s["level"], extendRight=False, status="active",
                         style={"color": rgba("#f0b90b", 0.9), "lineWidth": 2, "lineStyle": 0},
                         label=f"{s['session']} liquidity", session=s["session"])

    # ── execution callbacks ──────────────────────────────────────────────
    def on_order_filled(self, order, ctx: StrategyContext) -> None:
        pending = ctx.get("pending")
        if not pending:
            return
        ctx.set("phase", POSITION_OPEN)
        ctx.set("pending", None)
        pos = ctx.position
        if pos is not None:
            pos.meta.setdefault("phase", "open")

    def on_trade_closed(self, trade, ctx: StrategyContext) -> None:
        ctx.set("phase", POSITION_CLOSED)
        ctx.set("pending", None)

    def finalize(self, ctx: StrategyContext) -> None:
        pass
