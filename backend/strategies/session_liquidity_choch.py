"""Session Liquidity + CHoCH — bias driven (v2).

The strategy reuses the two indicators of the platform: *Trading Sessions*
(grey zones, final High/Low of a closed session, sweeps) and *Market Structure*
(CHoCH / protected level, same rules as the reference "Structure BOS / CHoCH").

Cycle
-----
::

    session closes → bias = NEUTRAL, levels recorded, pending setup cancelled
                   → first liquidity taken (Low or High of that session) sets the bias
                   → a CHoCH in the direction of the bias confirms
                   → entry on the next candle open, stop on the protected level

Rules
-----
* nothing before **09:30 New York** (the cash open) and nothing after
  ``entry_cutoff``;
* the **closing times of the reference sessions are parameters**
  (``session_closes``): 09:30 is the grey pre-market, every other close builds an
  opening-range session from ``session_open`` (09:30 by default) to that time —
  09:55, 11:00, … are just values of the list;
* the **first** level taken decides the bias and it stays locked until the next
  session close — a CHoCH that appeared before the sweep never counts;
* when both levels are taken on the same candle the order cannot be known, so
  the cycle is ignored;
* a **BOS** never triggers an entry, only a CHoCH;
* one position at a time, one entry per session cycle by default;
* the bias keeps updating while a position is open, but the position is left
  alone: it is closed by its stop or its target (``force_close_enabled`` is off
  by default);
* after a **stop**, no re-entry in the same session cycle — a sweep of another
  session and a new CHoCH are needed;
* after a **take profit**, no new entry before the next New York day;
* stop = protected level of the CHoCH + tick buffer, target =
  ``risk_reward`` × the real risk (computed by the engine from the fill price).
"""
from __future__ import annotations

from ..core.tz import NY, parse_hhmm
from ..core.types import Bar
from ..core.visuals import rgba
from .base import BEAR, BULL, BaseStrategy, StrategyContext

NEUTRAL = "NEUTRAL"
BULLISH = "BULLISH"
BEARISH = "BEARISH"

#: closing times offered for the reference sessions
CLOSE_CHOICES = ["09:30", "09:45", "09:55", "10:00", "10:30", "11:00", "11:30"]

#: the NY cash open: no entry is allowed before it
ENTRY_OPEN_MIN = 9 * 60 + 30

BULL_COLOR = "#089981"
BEAR_COLOR = "#f23645"


def _ny_day(ts: int) -> int:
    return (ts + NY.offset(ts)) // 86400


class SessionLiquidityChoch(BaseStrategy):
    id = "session_liquidity_choch"
    name = "Session Liquidity + CHoCH (bias)"
    version = "2.0.0"
    description = ("Waits for the close of a session (closing times are parameters), "
                   "lets the first liquidity take of its High/Low set the bias, then "
                   "enters on the CHoCH confirmed after the sweep — structural stop.")

    INDICATORS = {
        "sessions": {"id": "sessions", "params": {"pre_market_enabled": True,
                                                  "or_15_enabled": False,
                                                  "or_30_enabled": False,
                                                  "ny_am_enabled": False,
                                                  "asia_enabled": False,
                                                  "london_enabled": False}},
        "structure": {"id": "market_structure", "params": {"swing_length": 5}},
    }

    PARAMS = {
        "session_closes": {"default": ["09:30", "09:45", "09:55", "10:00", "11:00"],
                           "type": "multiselect", "label": "Session closes (NY)",
                           "options": CLOSE_CHOICES},
        "session_open": {"default": "09:30", "type": "time",
                         "label": "Start of the range sessions (NY)"},
        "entry_open": {"default": "09:30", "type": "time",
                       "label": "No entry before (NY)"},
        "signal": {"default": "choch", "type": "select",
                   "label": "Confirmation signal",
                   "options": [["choch", "CHoCH"], ["bos", "BOS"]]},
        "bias_hold": {"default": False, "type": "bool",
                      "label": "Keep the bias across session closes"},
        "swing_length": {"default": 5, "type": "number", "label": "Structure length",
                         "min": 2, "max": 50, "step": 1},
        "structure_atr_filter": {"default": 0.0, "type": "number",
                                 "label": "Structure ATR filter (0 = off)",
                                 "min": 0.0, "max": 10.0, "step": 0.25},
        "max_entries_per_session": {"default": 1, "type": "number",
                                    "label": "Max entries per session cycle",
                                    "min": 1, "max": 5, "step": 1},
        "max_trades": {"default": 0, "type": "number",
                       "label": "Max trades in the run (0 = all)",
                       "min": 0, "max": 10000, "step": 1},
        "max_trades_per_day": {"default": 0, "type": "number",
                               "label": "Max trades per New York day (0 = all)",
                               "min": 0, "max": 10, "step": 1},
        "reentry_after_sl": {"default": False, "type": "bool",
                             "label": "Allow another trade after a stop loss"},
        "reentry_after_tp": {"default": False, "type": "bool",
                             "label": "Allow another trade after a take profit"},
        "risk_reward": {"default": 2.0, "type": "number", "label": "Risk / Reward",
                        "min": 0.5, "max": 5.0, "step": 0.5},
        "sl_buffer_ticks": {"default": 2, "type": "number", "label": "Stop buffer (ticks)",
                            "min": 0, "max": 200, "step": 1},
        "min_sl_points": {"default": 0.0, "type": "number", "label": "Minimum SL distance (points)",
                          "min": 0, "max": 500, "step": 1},
        "max_sl_points": {"default": 0.0, "type": "number",
                          "label": "Maximum SL distance (points, 0 = off)",
                          "min": 0, "max": 500, "step": 1},
        "entry_cutoff": {"default": "11:30", "type": "time", "label": "No entry after (NY)"},
        "force_close_enabled": {"default": False, "type": "bool",
                                "label": "Close the position at force_close"},
        "force_close": {"default": "12:00", "type": "time", "label": "Force close at (NY)"},
        "allow_long": {"default": True, "type": "bool", "label": "Long enabled"},
        "allow_short": {"default": True, "type": "bool", "label": "Short enabled"},
    }

    # ── helpers ──────────────────────────────────────────────────────────
    @staticmethod
    def session_name(close: str) -> str:
        """Session id for a closing time: 09:30 is the grey pre-market."""
        return "pre_market" if close == "09:30" else f"s{close.replace(':', '')}"

    @property
    def sessions_to_watch(self) -> list[str]:
        return [self.session_name(c) for c in (self.params["session_closes"] or [])]

    # ── lifecycle ────────────────────────────────────────────────────────
    def initialize(self, context: StrategyContext) -> None:
        self.ctx = context
        context.set("phase", "WAITING_FOR_SESSION")
        context.set("seen", {})          # session name -> last complete instance key
        context.set("cycle", None)       # levels of the session that just closed
        context.set("bias", NEUTRAL)
        context.set("sweep", None)
        context.set("invalid", False)
        context.set("entries", 0)
        context.set("blocked_cycle", None)   # cycle that ended with a stop loss
        context.set("no_entry_day", None)    # NY day after a take profit
        context.set("day", None)             # current New York day
        self._apply_indicator_params()

    def _apply_indicator_params(self) -> None:
        ctx = self.ctx
        assert ctx is not None
        st = ctx.indicator("structure")
        st.params["swing_length"] = int(self.params["swing_length"])
        st.params["atr_filter"] = float(self.params.get("structure_atr_filter") or 0.0)

        # one reference session per configured closing time (09:30 = pre-market)
        sessions = ctx.indicator("sessions")
        defs = dict(sessions.params.get("definitions") or {})
        start = str(self.params.get("session_open") or "09:30")
        for close in self.params["session_closes"] or []:
            if close == "09:30":
                sessions.params["pre_market_enabled"] = True
                continue
            name = self.session_name(close)
            defs[name] = {"start": start, "end": close, "color": "#d6b656",
                          "opacity": 0.08, "label": f"{start}-{close}",
                          "showLevels": True, "extend": "sweep"}
        sessions.params["definitions"] = defs

    # ── main loop ────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, ctx: StrategyContext) -> None:
        # optional cap: stop taking setups once the run has N trades
        cap = int(self.params.get("max_trades") or 0)
        if cap and len(ctx.engine.trades) >= cap:
            return
        minutes = NY.minutes(bar.t)

        # 0. the trader is reset on every new New York day: nothing is carried
        #    over from yesterday (bias, cycle, counters, pending orders)
        day = _ny_day(bar.t)
        if ctx.get("day") != day:
            ctx.set("day", day)
            self._reset_day(bar, ctx)

        if ctx.in_position and self.params.get("force_close_enabled"):
            if minutes >= parse_hhmm(self.params["force_close"]):
                ctx.close_position("session_force_close")
                ctx.set("phase", "CLOSED")
                ctx.note("exit", reason="force_close", price=bar.c)

        # nothing may stay armed past the entry cutoff: no entry is allowed
        # after it, so the limits of the day are cancelled there
        if ctx.engine is not None and ctx.engine.pending and minutes >= parse_hhmm(
                self.params["entry_cutoff"]):
            ctx.cancel_all()
            ctx.note("pending orders cancelled at the entry cutoff")

        # 1. a session close always restarts the cycle (pending setups only)
        self._roll_cycle(bar, ctx)
        # 2. the first level taken sets the bias
        self._update_bias(bar, ctx)
        # 3. a CHoCH after the sweep confirms the entry
        self._check_entry(bar, ctx)

    @property
    def signal_label(self) -> str:
        """Name of the confirmation signal in use (CHoCH by default, BOS on demand)."""
        return "BOS" if str(self.params.get("signal") or "choch") == "bos" else "CHoCH"

    # ── daily reset ──────────────────────────────────────────────────────
    def _reset_day(self, bar: Bar, ctx: StrategyContext) -> None:
        """A fresh New York day: the trader forgets everything but the
        positions that are still open (they keep running to their stop/target)."""
        if ctx.engine is not None and ctx.engine.pending:
            ctx.cancel_all()
        ctx.set("bias", NEUTRAL)
        ctx.set("sweep", None)
        ctx.set("invalid", False)
        ctx.set("cycle", None)
        ctx.set("entries", 0)
        ctx.set("pending", None)
        ctx.set("blocked_cycle", None)
        ctx.set("no_entry_day", None)
        ctx.set("phase", "WAITING_FOR_SESSION")
        ctx.note("daily reset", day=ctx.get("day"), time=bar.t)

    # ── session close → reset ────────────────────────────────────────────
    def _roll_cycle(self, bar: Bar, ctx: StrategyContext) -> None:
        sessions = ctx.indicator("sessions")
        seen: dict = dict(ctx.get("seen", {}))
        closed: tuple | None = None
        changed = False
        for name in self.sessions_to_watch:
            inst = sessions.last_complete(name)
            if inst is None:
                continue
            key = f"{name}:{inst.start_ts}"
            if seen.get(name) == key:
                continue
            seen[name] = key
            changed = True
            if closed is None or inst.end_ts >= closed[0].end_ts:
                closed = (inst, name)
        if changed:
            ctx.set("seen", seen)
        if closed is None:
            return

        inst, name = closed
        previous_bias = ctx.get("bias", NEUTRAL)
        ctx.note("session close → bias kept" if self.params.get("bias_hold")
                 else "session close → bias reset", session=name, high=inst.high,
                 low=inst.low, previous_bias=previous_bias, time=inst.end_ts)

        ctx.set("cycle", {
            "key": f"{name}:{inst.start_ts}", "session": name,
            "startTs": inst.start_ts, "endTs": inst.end_ts,
            "high": inst.high, "low": inst.low, "close": inst.close,
        })
        hold = bool(self.params.get("bias_hold"))
        if not hold:
            ctx.set("bias", NEUTRAL)
            ctx.set("sweep", None)
            ctx.set("invalid", False)
        ctx.set("entries", 0)
        ctx.set("phase", "WAITING_FOR_LIQUIDITY" if not hold else ctx.get("phase"))

        kept = ctx.get("bias", NEUTRAL) if hold else NEUTRAL
        colour = "#f0b90b" if kept == NEUTRAL else "#475569"
        ctx.annotate("label", f"slc:close:{name}:{inst.start_ts}", startTime=inst.end_ts,
                     endTime=inst.end_ts, availableAt=inst.end_ts,
                     price=(inst.high + inst.low) / 2,
                     text=f"{name} closed · H {inst.high:.2f} L {inst.low:.2f} · bias {kept}",
                     style={"color": colour, "backgroundColor": "rgba(255,255,255,0.90)", "fontSize": 10},
                     position="top", session=name)
        ctx.annotate("horizontalLine", f"slc:h:{name}:{inst.start_ts}", startTime=inst.end_ts,
                     endTime=None, availableAt=inst.end_ts, price=inst.high, extendRight=True,
                     status="active", label="", session=name,
                     style={"color": rgba("#475569", 0.8), "lineWidth": 1, "lineStyle": 2})
        ctx.annotate("horizontalLine", f"slc:l:{name}:{inst.start_ts}", startTime=inst.end_ts,
                     endTime=None, availableAt=inst.end_ts, price=inst.low, extendRight=True,
                     status="active", label="", session=name,
                     style={"color": rgba("#475569", 0.8), "lineWidth": 1, "lineStyle": 2})

    # ── bias ─────────────────────────────────────────────────────────────
    def _update_bias(self, bar: Bar, ctx: StrategyContext) -> None:
        # a position being open never blocks the bias: it only blocks the entry
        hold = bool(self.params.get("bias_hold"))
        if ctx.get("invalid"):
            return
        # with `bias_hold` the bias is not cleared at the session close: it is
        # replaced only when the high or the low of a session is taken
        if not hold and ctx.get("bias", NEUTRAL) != NEUTRAL:
            return
        cycle = ctx.get("cycle")
        if not cycle:
            return
        sessions = ctx.indicator("sessions")
        inst = sessions.last_complete(cycle["session"])
        if inst is None or f'{cycle["session"]}:{inst.start_ts}' != cycle["key"]:
            return

        lo_ts, hi_ts = inst.low_swept_at, inst.high_swept_at
        if lo_ts and hi_ts and lo_ts == hi_ts:
            # both levels taken on the same candle: the order is unknowable
            ctx.set("invalid", True)
            ctx.ignore("both session levels swept on the same candle",
                       session=cycle["session"], time=bar.t)
            ctx.note("sweep ignored: both levels on the same candle",
                     session=cycle["session"], time=bar.t)
            ctx.annotate("label", f"slc:invalid:{cycle['key']}", startTime=bar.t, endTime=bar.t,
                         availableAt=bar.t, price=bar.h,
                         text="both levels swept · setup ignored",
                         style={"color": "#475569", "backgroundColor": "rgba(255,255,255,0.90)", "fontSize": 10},
                         position="top")
            return

        if lo_ts and (not hi_ts or lo_ts < hi_ts):
            bias, side, ts, level = BULLISH, "low", lo_ts, inst.low
        elif hi_ts:
            bias, side, ts, level = BEARISH, "high", hi_ts, inst.high
        else:
            return

        cur = ctx.get("sweep") or {}
        if (hold and cur.get("session") == cycle["session"]
                and cur.get("side") == side and cur.get("time") == ts):
            return                                   # this sweep is already registered
        ctx.set("bias", bias)
        ctx.set("sweep", {"side": side, "time": ts, "level": level,
                          "session": cycle["session"]})
        ctx.set("phase", "WAITING_FOR_CHOCH")

        colour = BULL_COLOR if bias == BULLISH else BEAR_COLOR
        ctx.note("sweep", session=cycle["session"], side=side, level=level, time=ts)
        ctx.note("bias", bias=bias, session=cycle["session"], time=ts)
        ctx.annotate("marker", f"slc:sweep:{cycle['key']}:{side}", startTime=ts, endTime=ts,
                     availableAt=ts, price=bar.l if side == "low" else bar.h,
                     position="belowBar" if side == "low" else "aboveBar",
                     shape="arrowUp" if side == "low" else "arrowDown", text="sweep",
                     style={"color": colour})
        ctx.annotate("label", f"slc:bias:{cycle['key']}:{side}", startTime=ts, endTime=ts,
                     availableAt=ts, price=level,
                     text=f"bias {bias} · {cycle['session']} {side} {level:.2f}",
                     style={"color": colour, "backgroundColor": rgba(colour, 0.18), "fontSize": 10},
                     position="bottom" if side == "low" else "top")

    # ── entry ────────────────────────────────────────────────────────────
    def _check_entry(self, bar: Bar, ctx: StrategyContext) -> None:
        bias = ctx.get("bias", NEUTRAL)
        sweep = ctx.get("sweep")
        if bias == NEUTRAL or not sweep or ctx.get("invalid"):
            return
        structure = ctx.indicator("structure")
        signal = str(self.params.get("signal") or "choch")
        sig = self.signal_label
        rec = structure.last_bos if signal == "bos" else structure.last_choch
        if not rec or rec.get("time") != bar.t:
            return                                  # no new signal on this candle

        want = BULL if bias == BULLISH else BEAR
        if rec["direction"] != want:
            ctx.ignore(f"{sig} against the bias", bias=bias, direction=rec["direction"])
            ctx.note(f"{sig} rejected: against the bias", direction=rec["direction"], bias=bias)
            return
        if rec["time"] <= sweep["time"]:
            ctx.ignore(f"{sig} printed before the liquidity sweep", bias=bias)
            ctx.note(f"{sig} rejected: before the sweep", time=rec["time"])
            return
        ctx.note(f"{sig} confirmed", direction=rec["direction"], level=rec.get("level"),
                 protected=rec.get("stopReference"), bias=bias)

        minutes = NY.minutes(bar.t)
        open_min = parse_hhmm(str(self.params.get("entry_open") or "09:30"))
        if minutes < open_min:
            ctx.ignore("before the entry open time", bias=bias, minutes=minutes)
            return
        if minutes >= parse_hhmm(self.params["entry_cutoff"]):
            ctx.ignore("after the entry cutoff", bias=bias, minutes=minutes)
            return
        if (ctx.get("no_entry_day") == _ny_day(bar.t)
                and not self.params.get("reentry_after_tp")):
            ctx.ignore("after a take profit: no entry before the next day", bias=bias)
            ctx.note("entry refused: take profit earlier today")
            return
        cycle = ctx.get("cycle") or {}
        if (ctx.get("blocked_cycle") == cycle.get("key")
                and not self.params.get("reentry_after_sl")):
            ctx.ignore("after a stop loss: waiting for a sweep of another session", bias=bias)
            ctx.note("entry refused: stop loss earlier in this session cycle")
            return
        if ctx.in_position:
            ctx.ignore("position already open", bias=bias)
            return
        limit = int(self.params["max_entries_per_session"])
        if ctx.get("entries", 0) >= limit:
            ctx.ignore("max entries per session cycle reached", session=sweep["session"])
            return
        day_cap = int(self.params.get("max_trades_per_day") or 0)
        if day_cap:
            day = ctx.get("day")
            done = sum(1 for tr in ctx.engine.trades if _ny_day(tr.entry_time) == day)
            if done >= day_cap:
                ctx.ignore("max trades per day reached", session=sweep["session"])
                return
        if want == BULL and not self.params["allow_long"]:
            return
        if want == BEAR and not self.params["allow_short"]:
            return

        self._enter(bar, ctx, bias, sweep, rec, want)

    def _enter(self, bar: Bar, ctx: StrategyContext, bias: str, sweep: dict,
               rec: dict, direction: str) -> None:
        spec = ctx.engine.spec
        buffer = float(self.params["sl_buffer_ticks"]) * spec.tick_size
        sig = self.signal_label
        ref = rec.get("stopReference")               # protected level of the signal
        if ref is None:
            ctx.ignore("no protected level", bias=bias)
            return
        if direction == BULL:
            stop = float(ref) - buffer
            risk = bar.c - stop
        else:
            stop = float(ref) + buffer
            risk = stop - bar.c
        if risk <= 0:
            ctx.ignore("invalid stop distance", bias=bias, direction=direction)
            return
        min_sl = float(self.params["min_sl_points"])
        max_sl = float(self.params["max_sl_points"])
        if min_sl and risk < min_sl:
            ctx.ignore("stop distance below minimum", points=risk)
            return
        if max_sl and risk > max_sl:
            ctx.ignore("stop distance above maximum", points=risk)
            return

        rr = float(self.params["risk_reward"])
        meta = {
            "session": sweep["session"],
            "bias": bias,
            "liquidityLevels": [{"session": sweep["session"], "side": sweep["side"],
                                 "level": sweep["level"], "sweptAt": sweep["time"]}],
            "sweepTime": sweep["time"],
            "chochTime": rec["time"],
            "structureLevel": rec.get("level"),
            "protectedLevel": ref,
            "entryReason": (f"{bias} bias — {sweep['session']} {sweep['side']} "
                            f"{sweep['level']:.2f} swept, then {sig} {direction}"),
            "rr": rr,
        }
        # the level that was taken, drawn until the entry
        ctx.annotate("horizontalLine", f"slc:liq:{sweep['session']}:{sweep['time']}",
                     startTime=sweep["time"], endTime=bar.t, availableAt=sweep["time"],
                     price=sweep["level"], extendRight=False, status="active",
                     label=f"{sweep['session']} liquidity", session=sweep["session"],
                     style={"color": rgba("#f0b90b", 0.9), "lineWidth": 2, "lineStyle": 0})

        if direction == BULL:
            ctx.buy(1.0, stop_loss=stop, reason="session_liquidity_choch",
                    tag=direction, meta=meta)
        else:
            ctx.sell(1.0, stop_loss=stop, reason="session_liquidity_choch",
                     tag=direction, meta=meta)

        ctx.set("entries", int(ctx.get("entries", 0)) + 1)
        ctx.set("pending", {"direction": direction, "stop": stop, "ref": ref,
                            "rr": rr, "close": bar.c, "cycle": (ctx.get("cycle") or {}).get("key")})
        ctx.set("phase", "ENTRY_PENDING")
        ctx.note("entry", bias=bias, direction=direction, price=bar.c, stop=stop, rr=rr,
                 chochTime=rec["time"], sweepTime=sweep["time"], session=sweep["session"])

    # ── execution callbacks ──────────────────────────────────────────────
    def on_order_filled(self, order, ctx: StrategyContext) -> None:
        ctx.set("phase", "POSITION_OPEN")
        pos = ctx.position
        if pos is None:
            return
        colour = BULL_COLOR if pos.direction == "long" else BEAR_COLOR
        entry_ts = order.get("time") if isinstance(order, dict) else ctx.now
        entry_price = order.get("price") if isinstance(order, dict) else pos.entry_price
        ctx.note("filled", direction=pos.direction, price=entry_price, stop=pos.stop_loss,
                 take_profit=pos.take_profit, time=entry_ts)
        for wid, price, text, style in (
            ("entry", entry_price, "ENTRY", {"color": "#e6ebf2", "lineWidth": 1, "lineStyle": 0}),
            ("sl", pos.stop_loss, "SL", {"color": BEAR_COLOR, "lineWidth": 1, "lineStyle": 2}),
            ("tp", pos.take_profit, "TP", {"color": BULL_COLOR, "lineWidth": 1, "lineStyle": 2}),
        ):
            if price is None:
                continue
            ctx.annotate("horizontalLine", f"slc:{wid}:{entry_ts}", startTime=entry_ts,
                         endTime=None, availableAt=entry_ts, price=float(price),
                         extendRight=False, status="active", label=text, style=style)
        ctx.annotate("label", f"slc:entry:{entry_ts}", startTime=entry_ts, endTime=entry_ts,
                     availableAt=entry_ts, price=float(entry_price),
                     text=f"{self.signal_label} entry {pos.direction}",
                     style={"color": colour, "backgroundColor": rgba(colour, 0.2), "fontSize": 10},
                     position="bottom" if pos.direction == "long" else "top")

    def on_trade_closed(self, trade, ctx: StrategyContext) -> None:
        ctx.set("phase", "CLOSED")
        pending = ctx.get("pending") or {}
        ctx.set("pending", None)
        # the engine hands us its own event; the full record is the last trade
        record = ctx.engine.trades[-1] if getattr(ctx.engine, "trades", None) else None
        reason = getattr(record, "exit_reason", None) or "unknown"
        dollars = trade.get("dollars") if isinstance(trade, dict) else None
        r_mult = trade.get("rMultiple") if isinstance(trade, dict) else None
        ctx.note("exit", reason=reason, dollars=dollars, rMultiple=r_mult,
                 entry=record.entry_price if record else None,
                 exit=record.exit_price if record else None,
                 time=getattr(record, "exit_time", ctx.now))

        if reason == "stop_loss":
            ctx.set("blocked_cycle", pending.get("cycle"))
        elif reason == "take_profit":
            ctx.set("no_entry_day", _ny_day(ctx.now))

    def finalize(self, ctx: StrategyContext) -> None:
        pass
