"""Execution engine: fills, SL/TP policy, costs, gaps, break-even, prop rules."""
from __future__ import annotations

import numpy as np
import pytest

from backend.core.config import InstrumentSpec
from backend.core.types import Bar, BarSeries
from backend.execution.config import ExecutionConfig, PropFirmRules
from backend.execution.engine import ExecutionEngine

SPEC = InstrumentSpec("MNQ", "Micro Nasdaq", tick_size=0.25, tick_value=0.5,
                      point_value=2.0, fee_per_contract=1.2)
T0 = 1_750_000_000
STEP = 15


def make(cfg: ExecutionConfig | None = None) -> ExecutionEngine:
    if cfg is None:
        cfg = ExecutionConfig(commission_per_contract=0.0, slippage_ticks=0.0,
                              spread_ticks=0.0, initial_balance=10_000)
    return ExecutionEngine(SPEC, cfg)


def bars(bars_list) -> list[Bar]:
    out = []
    for i, (o, h, l, c) in enumerate(bars_list):
        out.append(Bar(T0 + i * STEP, o, h, l, c, 1.0, i))
    return out


def feed(engine: ExecutionEngine, bars_list) -> None:
    for b in bars(bars_list):
        engine.process_bar(b, STEP)


# ── fills ────────────────────────────────────────────────────────────────
def test_market_order_fills_at_the_next_bar_open():
    eng = make()
    series = bars([(100, 101, 99, 100), (103, 104, 102, 103.5), (104, 105, 103, 104)])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market")          # decided at the close of bar 0
    assert eng.position is None, "must not fill on the signal bar"
    eng.process_bar(series[1], STEP)
    assert eng.position is not None
    assert eng.position.entry_price == 103    # the open of bar 1
    assert eng.position.entry_time == T0 + STEP


def test_limit_order_fills_only_when_touched_and_at_the_limit_price():
    eng = make()
    series = bars([(100, 101, 99, 100), (100, 100.5, 98.5, 99), (99, 105, 97.9, 104)])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "limit", price=98.0, stop_loss=97.0)
    eng.process_bar(series[1], STEP)
    assert eng.position is None, "low 98.5 never reaches the 98 limit"
    eng.process_bar(series[2], STEP)
    assert eng.position is not None
    assert eng.position.entry_price == 98.0


def test_stop_order_triggers_on_breakout():
    eng = make()
    series = bars([(100, 101, 99, 100), (100, 100.5, 99.5, 100), (100, 103, 99.8, 102)])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "stop", price=102.0)
    eng.process_bar(series[1], STEP)
    assert eng.position is None
    eng.process_bar(series[2], STEP)
    assert eng.position is not None
    assert eng.position.entry_price == 102.0


# ── stop loss / take profit ──────────────────────────────────────────────
def test_same_bar_sl_and_tp_uses_the_conservative_policy():
    cfg = ExecutionConfig(commission_per_contract=0.0, slippage_ticks=0.0,
                          spread_ticks=0.0, sl_tp_policy="sl_first")
    eng = make(cfg)
    series = bars([
        (100, 100.5, 99.5, 100),
        (100, 100.4, 99.6, 100),            # entry bar (open 100)
        (100, 106, 94, 100),                # hits both SL 95 and TP 105
    ])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market", stop_loss=95.0, take_profit=105.0)
    eng.process_bar(series[1], STEP)
    eng.process_bar(series[2], STEP)
    assert len(eng.trades) == 1
    assert eng.trades[0].exit_reason == "stop_loss"
    assert eng.trades[0].exit_price == 95.0
    assert eng.trades[0].dollars == pytest.approx(-10.0)


def test_tp_first_policy_can_be_selected():
    cfg = ExecutionConfig(commission_per_contract=0.0, slippage_ticks=0.0,
                          spread_ticks=0.0, sl_tp_policy="tp_first")
    eng = make(cfg)
    series = bars([(100, 100.5, 99.5, 100), (100, 100.4, 99.6, 100), (100, 106, 94, 100)])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market", stop_loss=95.0, take_profit=105.0)
    eng.process_bar(series[1], STEP)
    eng.process_bar(series[2], STEP)
    assert eng.trades[0].exit_reason == "take_profit"
    assert eng.trades[0].dollars == pytest.approx(10.0)


def test_gap_through_the_stop_fills_at_the_gap_price():
    eng = make()
    series = bars([
        (100, 100.5, 99.5, 100),
        (100, 100.4, 99.6, 100),
        (90, 91, 89, 90),        # opens far below the 95 stop
    ])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market", stop_loss=95.0, take_profit=105.0)
    eng.process_bar(series[1], STEP)
    eng.process_bar(series[2], STEP)
    trade = eng.trades[0]
    assert trade.exit_reason == "stop_loss_gap"
    assert trade.exit_price == 90.0            # not 95: the gap is worse
    assert trade.dollars == pytest.approx(-20.0)


# ── PnL / costs ──────────────────────────────────────────────────────────
def test_pnl_points_and_dollars_for_a_long():
    eng = make()
    series = bars([(100, 100.5, 99.5, 100), (100, 102, 99.5, 101), (101, 105, 100.5, 104)])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market", stop_loss=95.0, take_profit=104.0)
    eng.process_bar(series[1], STEP)
    eng.process_bar(series[2], STEP)
    trade = eng.trades[0]
    assert trade.entry_price == 100
    assert trade.exit_price == 104
    assert trade.points == pytest.approx(4.0)
    assert trade.dollars == pytest.approx(8.0)      # 4 points × $2 per point
    assert trade.r_multiple == pytest.approx(0.8)   # risk = 5 points → 4/5


def test_short_trade_pnl():
    eng = make()
    series = bars([(100, 100.5, 99.5, 100), (100, 100.2, 95.5, 96), (96, 96.5, 95, 95.5)])
    eng.process_bar(series[0], STEP)
    eng.submit("sell", 1.0, "market", take_profit=95.0, stop_loss=105.0)
    eng.process_bar(series[1], STEP)
    eng.process_bar(series[2], STEP)
    trade = eng.trades[0]
    assert trade.direction == "short"
    assert trade.exit_reason == "take_profit"
    assert trade.points == pytest.approx(5.0)
    assert trade.dollars == pytest.approx(10.0)


def test_commission_is_charged_round_turn():
    cfg = ExecutionConfig(commission_per_contract=2.0, slippage_ticks=0.0,
                          spread_ticks=0.0)
    eng = make(cfg)
    series = bars([(100, 100.5, 99.5, 100), (100, 100.4, 99.6, 100), (100, 104, 99.9, 103)])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market", take_profit=103.0)
    eng.process_bar(series[1], STEP)
    eng.process_bar(series[2], STEP)
    trade = eng.trades[0]
    assert trade.gross_dollars == pytest.approx(6.0)   # 3 points × $2
    assert trade.commission == pytest.approx(2.0)      # round turn
    assert trade.dollars == pytest.approx(4.0)         # net


def test_slippage_and_spread_are_applied_on_both_sides():
    cfg = ExecutionConfig(commission_per_contract=0.0, slippage_ticks=1.0, spread_ticks=2.0)
    eng = make(cfg)
    series = bars([(100, 100.5, 99.5, 100), (100, 100.4, 99.6, 100), (100, 104, 99.9, 103)])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market", take_profit=103.0)
    eng.process_bar(series[1], STEP)
    # entry = open + (spread/2 + slippage) ticks = 100 + (1 + 1) * 0.25
    assert eng.position.entry_price == pytest.approx(100.5)
    eng.process_bar(series[2], STEP)
    trade = eng.trades[0]
    assert trade.entry_price == pytest.approx(100.5)
    assert trade.exit_price == pytest.approx(103.0 - 0.5)  # spread+slippage on exit
    assert trade.dollars == pytest.approx((102.5 - 100.5) * 2.0)


# ── position management ──────────────────────────────────────────────────
def test_break_even_moves_the_stop_to_entry():
    cfg = ExecutionConfig(commission_per_contract=0.0, slippage_ticks=0.0,
                          spread_ticks=0.0, breakeven_at_r=1.0)
    eng = make(cfg)
    series = bars([
        (100, 100.5, 99.5, 100),
        (100, 100.2, 99.8, 100),        # entry at 100, risk 5
        (100, 106, 99.9, 105),          # MFE 6 points -> 1.2R -> break even
        (105, 105.2, 99.0, 99.5),       # comes back to entry
    ])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market", stop_loss=95.0)
    eng.process_bar(series[1], STEP)
    eng.process_bar(series[2], STEP)
    assert eng.position is not None
    assert eng.position.break_even_done
    assert eng.position.stop_loss >= 100.0
    eng.process_bar(series[3], STEP)
    assert eng.trades and eng.trades[0].exit_reason == "stop_loss"
    assert eng.trades[0].dollars >= 0.0, "the break-even stop must avoid a loss"


def test_partial_exit_closes_part_of_the_position():
    cfg = ExecutionConfig(commission_per_contract=0.0, slippage_ticks=0.0,
                          spread_ticks=0.0, partial_targets=[(1.0, 0.5)])
    eng = make(cfg)
    series = bars([
        (100, 100.5, 99.5, 100),
        (100, 100.2, 99.8, 100),       # entry 100, risk 5
        (100, 105.5, 99.9, 105),       # 1R reached -> half closed
        (105, 106, 104.9, 105.5),
    ])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 2.0, "market", stop_loss=95.0)
    eng.process_bar(series[1], STEP)
    assert eng.position is not None and eng.position.qty == 2.0
    eng.process_bar(series[2], STEP)
    assert eng.position is not None
    assert eng.position.qty == pytest.approx(1.0)
    eng.process_bar(series[3], STEP)
    eng.flatten()
    trade = eng.trades[0]
    assert trade.qty == pytest.approx(2.0)
    assert trade.exit_detail


def test_pyramiding_is_refused_when_disabled():
    eng = make()
    series = bars([(100, 100.5, 99.5, 100), (100, 100.4, 99.6, 100), (100, 100.5, 99.6, 100)])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market")
    eng.process_bar(series[1], STEP)
    eng.submit("buy", 1.0, "market")
    assert eng.rejected and "pyramiding" in eng.rejected[0]["reason"]
    eng.process_bar(series[2], STEP)
    assert len(eng.trades) == 0 and eng.position.qty == 1.0


# ── prop firm rules ──────────────────────────────────────────────────────
def test_daily_loss_limit_stops_trading():
    cfg = ExecutionConfig(commission_per_contract=0.0, slippage_ticks=0.0,
                          spread_ticks=0.0, initial_balance=1000.0,
                          prop_firm=PropFirmRules(enabled=True, daily_loss_limit=50.0))
    eng = make(cfg)
    series = bars([
        (100, 100.5, 99.5, 100),
        (100, 100.2, 99.8, 100),
        (100, 100.5, 89.5, 90),      # stop at 95 -> -$10 (not a breach yet)
        (90, 90.5, 79.5, 80),
    ])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 5.0, "market", stop_loss=95.0)  # risk 5 pts × $2 × 5 = $50
    eng.process_bar(series[1], STEP)
    eng.process_bar(series[2], STEP)
    assert eng.stopped, "the daily loss limit must flatten and stop the engine"
    assert eng.stop_reason == "prop_daily_loss_limit"
    order = eng.submit("buy", 1.0, "market")
    assert order.status == "rejected"


def test_profit_target_stops_further_trading():
    cfg = ExecutionConfig(commission_per_contract=0.0, slippage_ticks=0.0,
                          spread_ticks=0.0, initial_balance=1000.0,
                          prop_firm=PropFirmRules(enabled=True, profit_target=20.0))
    eng = make(cfg)
    series = bars([(100, 100.5, 99.5, 100), (100, 100.2, 99.8, 100), (100, 115, 99.9, 114)])
    eng.process_bar(series[0], STEP)
    eng.submit("buy", 1.0, "market", take_profit=115.0)
    eng.process_bar(series[1], STEP)
    eng.process_bar(series[2], STEP)
    assert eng.stopped and eng.stop_reason == "profit_target"
