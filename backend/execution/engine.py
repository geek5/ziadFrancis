"""Independent execution simulator.

The engine knows nothing about strategies: it receives orders and bars and
returns fills, trades and an equity curve.  Every cost is configurable and the
same-bar Stop-Loss / Take-Profit conflict uses a configurable policy
(``sl_first`` by default — the conservative assumption).

It never assumes knowledge of the intrabar path: when both a stop and a target
are inside the same candle's range the policy decides, and gaps are filled at
the gap price rather than at the stop price.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..core.config import InstrumentSpec
from ..core.tz import NY
from ..core.types import Bar
from .config import ExecutionConfig
from .models import Order, Position, TradeRecord


@dataclass
class EquityPoint:
    time: int
    equity: float
    balance: float
    position: float = 0.0

    def to_dict(self) -> dict:
        return {"time": self.time, "equity": round(self.equity, 2),
                "balance": round(self.balance, 2), "position": self.position}


class ExecutionEngine:
    def __init__(self, spec: InstrumentSpec, config: ExecutionConfig | None = None):
        self.spec = spec
        self.cfg = config or ExecutionConfig()
        self.tick = self.cfg.tick_size or spec.tick_size
        self.point_value = self.cfg.point_value or spec.point_value
        self.commission = (self.cfg.commission_per_contract
                           if self.cfg.commission_per_contract is not None
                           else spec.fee_per_contract)
        self.slippage_ticks = (self.cfg.slippage_ticks
                               if self.cfg.slippage_ticks is not None else spec.slippage_ticks)
        self.spread_ticks = (self.cfg.spread_ticks
                             if self.cfg.spread_ticks is not None else spec.spread_ticks)

        self.balance = float(self.cfg.initial_balance)
        self.equity = self.balance
        # several legs may be open at once (see ``max_open_positions``); the
        # ``position`` property keeps the single-position API working.
        self.positions: list[Position] = []
        self.pending: list[Order] = []
        self.orders: list[Order] = []
        self.trades: list[TradeRecord] = []
        self.equity_curve: list[EquityPoint] = []
        self.rejected: list[dict] = []
        self._order_seq = 0
        self._trade_seq = 0
        self.now = 0
        self.now_index = 0
        self.cur_bar: Bar | None = None
        self.tf_seconds = 0
        self.day: int | None = None
        self.day_start_equity = self.balance
        self.day_high_equity = self.balance
        self.day_trades = 0
        self.high_water = self.balance
        self.max_drawdown_seen = 0.0
        self.stopped = False
        self.stop_reason = ""
        self.events: list[dict] = []

    # ── helpers ──────────────────────────────────────────────────────────
    @property
    def position(self) -> Position | None:
        """First open position (compatibility with the single-leg API)."""
        return self.positions[0] if self.positions else None

    def _tick(self, n: float) -> float:
        return n * self.tick

    def _slip(self, price: float, direction: int, extra_ticks: float = 0.0) -> float:
        """Apply half-spread + slippage adversely to the trader."""
        cost = self._tick(self.spread_ticks / 2 + self.slippage_ticks + extra_ticks)
        return price + direction * cost

    @property
    def ny_day(self) -> int:
        return (self.now + NY.offset(self.now)) // 86400

    # ── order API ────────────────────────────────────────────────────────
    def submit(self, side: str, qty: float = 1.0, order_type: str = "market",
               price: float | None = None, stop_loss: float | None = None,
               take_profit: float | None = None, tag: str = "",
               reason: str = "", meta: dict | None = None) -> Order:
        self._order_seq += 1
        order = Order(
            id=self._order_seq, symbol=self.spec.symbol, side=side, qty=float(qty),
            type=order_type, price=price, stop_loss=stop_loss, take_profit=take_profit,
            created_at=self.now, created_index=self.now_index, tag=tag,
            reason=reason, meta=meta or {},
        )
        problem = self._validate(order)
        if problem:
            order.status = "rejected"
            self.rejected.append({"order": order.to_dict(), "reason": problem, "time": self.now})
            self.orders.append(order)
            return order
        if order.type == "market":
            # market orders are queued and filled at the *next* bar open
            order.status = "pending"
        self.pending.append(order)
        self.orders.append(order)
        return order

    def _validate(self, order: Order) -> str | None:
        if self.stopped:
            return f"trading stopped: {self.stop_reason}"
        rules = self.cfg.prop_firm
        if rules.enabled and rules.max_position_size is not None:
            if order.qty > rules.max_position_size:
                return f"position size {order.qty} > max {rules.max_position_size}"
        slots = int(self.cfg.max_open_positions or 1)
        if not self.cfg.allow_pyramiding and len(self.positions) >= max(1, slots):
            return "position already open (pyramiding disabled)"
        if self.cfg.max_trades_per_day is not None and self.day_trades >= self.cfg.max_trades_per_day:
            return "max trades per day reached"
        if order.side in ("buy", "sell") and order.qty <= 0:
            return "qty must be positive"
        # SL/TP sanity
        if order.type == "limit" and order.price is None:
            return "limit order without price"
        if order.type == "stop" and order.price is None:
            return "stop order without trigger price"
        return None

    def modify(self, order_id: int, **changes: Any) -> bool:
        for o in self.pending:
            if o.id == order_id and o.status == "pending":
                for k, v in changes.items():
                    if hasattr(o, k):
                        setattr(o, k, v)
                return True
        if self.positions and order_id == -1:
            for pos in self.positions:
                if "stop_loss" in changes:
                    pos.stop_loss = changes["stop_loss"]
                if "take_profit" in changes:
                    pos.take_profit = changes["take_profit"]
            return True
        return False

    def cancel(self, order_id: int) -> bool:
        for o in list(self.pending):
            if o.id == order_id:
                o.status = "cancelled"
                self.pending.remove(o)
                return True
        return False

    def cancel_all(self) -> None:
        for o in list(self.pending):
            o.status = "cancelled"
        self.pending.clear()

    def flatten(self, reason: str = "flatten") -> None:
        self.cancel_all()
        if self.cur_bar is None:
            return
        for pos in list(self.positions):
            price = self._slip(self.cur_bar.c, -pos.sign)
            self._exit(pos, price, self.cur_bar.t, reason, self.cur_bar.index)

    # ── main loop entry point ────────────────────────────────────────────
    def process_bar(self, bar: Bar, tf_seconds: int = 0) -> None:
        self.now = bar.t
        self.now_index = bar.index
        self.cur_bar = bar
        self.tf_seconds = tf_seconds or self.tf_seconds

        day = self.ny_day
        if self.day != day:
            self.day = day
            self.day_start_equity = self.equity
            self.day_high_equity = self.equity
            self.day_trades = 0
        if self.stopped:
            return

        self._fill_pending(bar)
        for pos in list(self.positions):
            self._manage_position(pos, bar, tf_seconds)
        if (self.cfg.force_close_time and self.positions
                and bar.t + self.tf_seconds >= self._force_close_ts(bar.t)):
            self.flatten("force_close")
        self._mark_equity(bar)
        self._check_prop_rules(bar)

    # ── order filling ────────────────────────────────────────────────────
    def _fill_pending(self, bar: Bar) -> None:
        for order in list(self.pending):
            if order.status != "pending" or order.created_index >= bar.index:
                continue
            price = self._fill_price(order, bar)
            if price is None:
                continue
            self.pending.remove(order)
            order.status = "filled"
            order.filled_at = bar.t
            order.filled_price = price
            self._open_position(order, price, bar)

    def _fill_price(self, order: Order, bar: Bar) -> float | None:
        direction = 1 if order.side == "buy" else -1
        if order.type == "market":
            # the order was submitted at the previous close → filled at this open
            return self._slip(bar.o, direction)
        if order.type == "limit":
            if order.side == "buy" and bar.l <= order.price:
                return self._slip(bar.o if bar.o < order.price else order.price, 0)
            if order.side == "sell" and bar.h >= order.price:
                return self._slip(bar.o if bar.o > order.price else order.price, 0)
            return None
        if order.type == "stop":
            if order.side == "buy" and bar.h >= order.price:
                return self._slip(max(bar.o, order.price), direction)
            if order.side == "sell" and bar.l <= order.price:
                return self._slip(min(bar.o, order.price), direction)
            return None
        return None

    def _open_position(self, order: Order, price: float, bar: Bar) -> None:
        direction = "long" if order.side == "buy" else "short"
        sign = 1 if direction == "long" else -1
        # The take profit may be expressed relative to the *actual* fill: an order
        # carrying ``meta.rr`` (or ``meta.fixedTpPoints``) gets its target computed
        # from the real entry price, so the risk/reward ratio is exact.
        take_profit = order.take_profit
        if take_profit is None and order.stop_loss is not None:
            rr = order.meta.get("rr")
            fixed = order.meta.get("fixedTpPoints")
            if fixed:
                take_profit = price + sign * float(fixed)
            elif rr:
                take_profit = price + sign * float(rr) * abs(price - order.stop_loss)
        pos = Position(
            symbol=self.spec.symbol, direction=direction, qty=order.qty,
            entry_price=price, entry_time=bar.t, entry_index=bar.index,
            stop_loss=order.stop_loss, take_profit=take_profit,
            initial_stop=order.stop_loss, initial_qty=order.qty, meta=dict(order.meta),
        )
        self.positions.append(pos)
        self.day_trades += 1
        commission = self.commission * order.qty / 2
        self.balance -= commission
        pos.meta["commission"] = pos.meta.get("commission", 0.0) + commission
        self.events.append({"type": "fill", "time": bar.t, "price": price,
                            "side": order.side, "qty": order.qty, "orderId": order.id,
                            "tag": order.tag})

    # ── position management ──────────────────────────────────────────────
    def _manage_position(self, pos: Position, bar: Bar, tf_seconds: int) -> None:
        sign = pos.sign

        # 1. excursions (measured on the raw bar, before exits)
        high_exc = (bar.h - pos.entry_price) * sign
        low_exc = (bar.l - pos.entry_price) * sign
        pos.mfe_points = max(pos.mfe_points, high_exc)
        pos.mae_points = min(pos.mae_points, low_exc)

        # 2. protective orders
        sl, tp = pos.stop_loss, pos.take_profit
        sl_hit = sl is not None and (bar.l <= sl if sign > 0 else bar.h >= sl)
        tp_hit = tp is not None and (bar.h >= tp if sign > 0 else bar.l <= tp)

        # gap through the stop
        if sl is not None:
            if (sign > 0 and bar.o <= sl) or (sign < 0 and bar.o >= sl):
                self._exit(pos, self._slip(bar.o, sign), bar.t, "stop_loss_gap", bar.index)
                return

        if sl_hit and tp_hit:
            policy = self.cfg.sl_tp_policy
            if policy == "sl_first":
                self._exit(pos, self._slip(sl, sign), bar.t, "stop_loss", bar.index)
                return
            if policy == "tp_first":
                self._exit(pos, self._slip(tp, -sign), bar.t, "take_profit", bar.index)
                return
            # optimistic: whichever is closer to the open is assumed first
            d_sl = abs(bar.o - sl)
            d_tp = abs(bar.o - tp)
            if d_sl <= d_tp:
                self._exit(pos, self._slip(sl, sign), bar.t, "stop_loss", bar.index)
            else:
                self._exit(pos, self._slip(tp, -sign), bar.t, "take_profit", bar.index)
            return
        if sl_hit:
            self._exit(pos, self._slip(sl, sign), bar.t, "stop_loss", bar.index)
            return

        # 3. partial exits — executed BEFORE the final target: a candle that
        # spans TP1 and TP2 books the partial at TP1 then the remainder at TP2.
        if self.cfg.partial_targets and pos.initial_stop:
            risk = abs(pos.entry_price - pos.initial_stop)
            if risk > 0:
                best = (bar.h if sign > 0 else bar.l)
                for r_target, fraction in self.cfg.partial_targets:
                    level = pos.entry_price + sign * r_target * risk
                    reached = best >= level if sign > 0 else best <= level
                    key = f"partial_{r_target}"
                    if reached and not pos.meta.get(key) and pos.qty > 0:
                        pos.meta[key] = True
                        qty = round(pos.initial_qty * fraction, 8)
                        qty = min(qty, pos.qty)
                        if qty > 0:
                            self._exit(pos, self._slip(level, -sign), bar.t,
                                       f"partial_{r_target}R", bar.index, qty=qty,
                                       keep_open=True)
                            if pos.qty <= 1e-9:
                                return

        if tp_hit and pos.qty > 0:
            self._exit(pos, self._slip(tp, -sign), bar.t, "take_profit", bar.index)
            return

        # 4. break-even / trailing
        if pos.initial_stop:
            risk = abs(pos.entry_price - pos.initial_stop)
            if risk > 0:
                r_now = (pos.mfe_points / risk)
                if (self.cfg.breakeven_at_r is not None and not pos.break_even_done
                        and r_now >= self.cfg.breakeven_at_r):
                    be = pos.entry_price + sign * self.tick
                    if pos.stop_loss is None or (be > pos.stop_loss if sign > 0 else be < pos.stop_loss):
                        pos.stop_loss = be
                        pos.break_even_done = True
                        pos.break_even_time = bar.t
                        pos.break_even_price = be
                        self.events.append({"type": "breakeven", "time": bar.t, "price": be})
                if (self.cfg.trailing_start_r is not None
                        and self.cfg.trailing_distance_points is not None
                        and r_now >= self.cfg.trailing_start_r):
                    pos.trailing_active = True
                    trail = (bar.h if sign > 0 else bar.l) - sign * self.cfg.trailing_distance_points
                    if pos.stop_loss is None or (trail > pos.stop_loss if sign > 0 else trail < pos.stop_loss):
                        pos.stop_loss = trail

    # ── exits ────────────────────────────────────────────────────────────
    def _exit(self, pos: Position, price: float, time: int, reason: str,
              index: int, qty: float | None = None, keep_open: bool = False) -> None:
        qty = pos.qty if qty is None else qty
        if qty <= 0:
            return
        sign = pos.sign
        points = (price - pos.entry_price) * sign
        gross = points * self.point_value * qty
        commission = self.commission * qty / 2
        self.balance += gross - commission
        pos.meta["commission"] = pos.meta.get("commission", 0.0) + commission
        pos.exits.append({"time": time, "price": price, "qty": qty, "reason": reason,
                          "points": points, "gross": gross, "commission": commission})
        pos.qty = round(pos.qty - qty, 8)
        self.events.append({"type": "exit", "time": time, "price": price, "qty": qty,
                            "reason": reason, "points": points})
        if pos.qty > 1e-9:
            return
        if pos in self.positions:
            self.positions.remove(pos)
        self._record_trade(pos, price, time, reason)

    def _record_trade(self, pos: Position, price: float, time: int, reason: str) -> None:
        self._trade_seq += 1
        total_qty = sum(e["qty"] for e in pos.exits)
        gross = sum(e["gross"] for e in pos.exits)
        commission = pos.meta.get("commission", 0.0)
        vwap_exit = (sum(e["price"] * e["qty"] for e in pos.exits) / total_qty) if total_qty else price
        points = gross / (self.point_value * total_qty) if total_qty else 0.0
        net = gross - commission
        initial_risk = (abs(pos.entry_price - pos.initial_stop) * self.point_value * pos.initial_qty
                        if pos.initial_stop else None)
        r_mult = (net / initial_risk) if initial_risk else 0.0
        reasons = sorted({e["reason"] for e in pos.exits})
        trade = TradeRecord(
            id=self._trade_seq, instrument=self.spec.symbol, direction=pos.direction,
            qty=total_qty, entry_time=pos.entry_time, entry_price=pos.entry_price,
            stop_loss=pos.initial_stop, take_profit=pos.take_profit,
            exit_time=time, exit_price=vwap_exit,
            exit_reason=reasons[-1] if reasons else reason,
            points=points, dollars=net, gross_dollars=gross, r_multiple=r_mult,
            commission=commission, mae_points=pos.mae_points, mfe_points=pos.mfe_points,
            duration_seconds=max(0, time - pos.entry_time),
            session=pos.meta.get("session"),
            liquidity_levels=pos.meta.get("liquidityLevels", []),
            sweep_time=pos.meta.get("sweepTime"), choch_time=pos.meta.get("chochTime"),
            entry_reason=pos.meta.get("entryReason", ""),
            exit_detail=",".join(reasons),
            exits=[{"time": e["time"], "price": round(e["price"], 4), "qty": e["qty"],
                    "reason": e["reason"], "points": round(e["points"], 4),
                    "gross": round(e["gross"], 2), "commission": round(e["commission"], 2),
                    "net": round(e["gross"] - e["commission"], 2)} for e in pos.exits],
            break_even_time=pos.break_even_time, break_even_price=pos.break_even_price,
            initial_qty=pos.initial_qty, initial_stop=pos.initial_stop,
            meta={k: v for k, v in pos.meta.items()
                  if k not in ("commission", "liquidityLevels")},
        )
        self.trades.append(trade)
        self.events.append({"type": "trade_closed", "time": time, "tradeId": trade.id,
                            "dollars": net, "rMultiple": r_mult})

    def _force_close_ts(self, ts: int) -> int:
        hh, mm = self.cfg.force_close_time.split(":")
        minutes = int(hh) * 60 + int(mm)
        off = NY.offset(ts)
        local = ts + off
        return (local - (local % 86400) + minutes * 60) - off

    # ── equity / prop rules ──────────────────────────────────────────────
    def _mark_equity(self, bar: Bar) -> None:
        unrealized = 0.0
        qty_open = 0.0
        for pos in self.positions:
            unrealized += ((bar.c - pos.entry_price) * pos.sign * self.point_value * pos.qty)
            qty_open += pos.qty
        self.equity = self.balance + unrealized
        self.high_water = max(self.high_water, self.equity)
        self.max_drawdown_seen = max(self.max_drawdown_seen, self.high_water - self.equity)
        self.equity_curve.append(EquityPoint(bar.t, self.equity, self.balance, qty_open))

    def _check_prop_rules(self, bar: Bar) -> None:
        rules = self.cfg.prop_firm
        limit = self.cfg.daily_loss_limit
        if limit is not None and self.day_start_equity - self.equity >= limit:
            self._breach("daily_loss_limit", bar)
            return
        dd = self.cfg.max_drawdown
        if dd is not None and self.cfg.initial_balance - self.equity >= dd:
            self._breach("max_drawdown", bar)
            return
        if rules.enabled:
            if rules.daily_loss_limit is not None and self.day_start_equity - self.equity >= rules.daily_loss_limit:
                self._breach("prop_daily_loss_limit", bar)
                return
            if rules.max_drawdown is not None and self.cfg.initial_balance - self.equity >= rules.max_drawdown:
                self._breach("prop_max_drawdown", bar)
                return
            if rules.trailing_drawdown is not None and self.high_water - self.equity >= rules.trailing_drawdown:
                self._breach("prop_trailing_drawdown", bar)
                return
            if rules.profit_target is not None and self.equity - self.cfg.initial_balance >= rules.profit_target:
                self.stopped = True
                self.stop_reason = "profit_target"
                self.events.append({"type": "target_reached", "time": bar.t})
                self.flatten("profit_target")

    def _breach(self, reason: str, bar: Bar) -> None:
        self.stopped = True
        self.stop_reason = reason
        self.events.append({"type": "risk_breach", "time": bar.t, "reason": reason})
        self.flatten(reason)

    # ── reporting ────────────────────────────────────────────────────────
    def open_position_snapshot(self) -> dict | None:
        p = self.position
        if p is None:
            return None
        return {"direction": p.direction, "qty": p.qty, "entryPrice": p.entry_price,
                "entryTime": p.entry_time, "stopLoss": p.stop_loss,
                "takeProfit": p.take_profit}

    def finalize(self, last_bar: Bar | None = None, reason: str = "end_of_data") -> None:
        if self.positions and last_bar is not None:
            self.cur_bar = last_bar
            self.flatten(reason)
