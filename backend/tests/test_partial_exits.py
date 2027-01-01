"""Partial exits, break-even and multi-exit accounting — the engine contract.

Deterministic bar sequences: 2 MNQ contracts, entry 20000, stop 19960 (40 pts
= $160 of risk), TP1 20040 (1R, 50%), TP2 20080 (2R).
"""
from __future__ import annotations

import pytest

from backend.core.config import InstrumentSpec
from backend.core.types import Bar
from backend.execution.config import ExecutionConfig
from backend.execution.engine import ExecutionEngine

SPEC = InstrumentSpec("MNQ", "Micro Nasdaq", tick_size=0.25, tick_value=0.5,
                      point_value=2.0, fee_per_contract=1.2)
T0 = 1_750_000_000
STEP = 60
ENTRY, STOP, TP1, TP2 = 20_000.0, 19_960.0, 20_040.0, 20_080.0


def engine(commission: float = 0.0, slippage: float = 0.0, spread: float = 0.0) -> ExecutionEngine:
    cfg = ExecutionConfig(commission_per_contract=commission, slippage_ticks=slippage,
                          spread_ticks=spread, initial_balance=10_000.0,
                          partial_targets=[(1.0, 0.5)], breakeven_at_r=1.0)
    return ExecutionEngine(SPEC, cfg)


def bar(i: int, o: float, h: float, l: float, c: float) -> Bar:
    return Bar(T0 + i * STEP, o, h, l, c, 1.0, i)


def open_long(eng: ExecutionEngine, idx: int = 0) -> None:
    """Signal on bar 0, filled at the open of bar 1 at exactly ENTRY."""
    eng.process_bar(bar(idx, ENTRY, ENTRY + 3, ENTRY - 1, ENTRY), STEP)
    eng.submit("buy", 2.0, "market", stop_loss=STOP, take_profit=TP2)
    eng.process_bar(bar(idx + 1, ENTRY, ENTRY + 1, ENTRY - 0.5, ENTRY), STEP)
    assert eng.position is not None
    assert eng.position.entry_price == ENTRY


SHORT_STOP = ENTRY + (ENTRY - STOP)      # 20040 above the entry
SHORT_TP1 = ENTRY - (ENTRY - STOP)       # 19960
SHORT_TP2 = ENTRY - 2 * (ENTRY - STOP)   # 19920


def open_short(eng: ExecutionEngine) -> None:
    eng.process_bar(bar(0, ENTRY, ENTRY + 1, ENTRY - 3, ENTRY), STEP)
    eng.submit("sell", 2.0, "market", stop_loss=SHORT_STOP, take_profit=SHORT_TP2)
    eng.process_bar(bar(1, ENTRY, ENTRY + 1, ENTRY - 0.5, ENTRY), STEP)
    assert eng.position is not None
    assert eng.position.entry_price == ENTRY


# ── 1. stop loss before TP1 ───────────────────────────────────────────────
def test_full_stop_loss_before_tp1_closes_both_contracts():
    eng = engine()
    open_long(eng)
    eng.process_bar(bar(2, ENTRY, ENTRY + 1, STOP - 1, STOP - 0.5), STEP)
    assert not eng.positions
    t = eng.trades[-1]
    assert t.exit_reason == "stop_loss"
    assert round(t.gross_dollars, 2) == -160.0
    assert t.r_multiple == pytest.approx(-1.0, abs=1e-3)
    assert t.qty == 2.0


# ── 2. TP1 then TP2 ──────────────────────────────────────────────────────
def test_tp1_then_tp2_gives_plus_one_and_a_half_r():
    eng = engine()
    open_long(eng)
    eng.process_bar(bar(2, ENTRY, TP1 + 1, ENTRY - 1, TP1), STEP)      # TP1
    pos = eng.positions[0]
    assert pos.qty == 1.0, "one contract closed, one left"
    assert pos.break_even_done is True
    assert pos.stop_loss == pytest.approx(ENTRY + SPEC.tick_size)
    assert pos.take_profit == TP2
    eng.process_bar(bar(3, TP1, TP2 + 2, TP1 - 1, TP2), STEP)          # TP2
    assert not eng.positions
    t = eng.trades[-1]
    assert round(t.gross_dollars, 2) == 240.0
    assert t.r_multiple == pytest.approx(1.5, abs=1e-3)
    assert [e["reason"] for e in t.exits] == ["partial_1.0R", "take_profit"]
    assert [e["qty"] for e in t.exits] == [1.0, 1.0]


# ── 3. TP1 then break even ───────────────────────────────────────────────
def test_tp1_then_break_even_gives_half_r():
    eng = engine()
    open_long(eng)
    eng.process_bar(bar(2, ENTRY, TP1 + 1, ENTRY - 1, TP1), STEP)
    eng.process_bar(bar(3, TP1, TP1 - 1, ENTRY - 2, ENTRY - 1), STEP)   # back through BE
    assert not eng.positions
    t = eng.trades[-1]
    # the remaining contract exits one tick above the entry (break even + tick)
    assert t.gross_dollars == pytest.approx(80.5, abs=0.5)
    assert t.r_multiple == pytest.approx(0.5, abs=0.01)
    assert t.exits[0]["reason"] == "partial_1.0R"
    assert t.exits[-1]["reason"] == "stop_loss"


# ── 4. TP1 reached, nothing else yet ─────────────────────────────────────
def test_position_stays_open_after_the_partial_exit():
    eng = engine()
    open_long(eng)
    eng.process_bar(bar(2, ENTRY, TP1 + 0.5, ENTRY - 0.5, TP1), STEP)
    eng.process_bar(bar(3, TP1, TP1 + 5, TP1 - 2, TP1 + 2), STEP)
    assert eng.positions, "a partially closed position is still open"
    assert eng.position.qty == 1.0
    assert not eng.trades, "nothing is booked as a finished trade yet"
    assert eng.equity > 10_000.0, "the partial PnL is already in the equity"


# ── 5. TP1 and TP2 in the same candle ────────────────────────────────────
def test_tp1_and_tp2_in_the_same_candle_exit_at_tp2():
    eng = engine()
    open_long(eng)
    eng.process_bar(bar(2, ENTRY, TP2 + 1, ENTRY - 1, TP2), STEP)
    assert not eng.positions
    t = eng.trades[-1]
    assert t.exit_reason == "take_profit"
    assert round(t.gross_dollars, 2) == 240.0
    assert len(t.exits) == 2, "TP1 then TP2 inside the same candle"
    assert [e["qty"] for e in t.exits] == [1.0, 1.0]


# ── 6. TP1 and the stop in the same candle ───────────────────────────────
def test_tp1_and_stop_in_the_same_candle_is_conservative():
    eng = engine()
    open_long(eng)
    eng.process_bar(bar(2, ENTRY, TP1 + 5, STOP - 1, ENTRY), STEP)
    assert not eng.positions
    t = eng.trades[-1]
    assert t.exit_reason == "stop_loss"
    assert round(t.gross_dollars, 2) == -160.0


# ── 7. TP1 and break-even in the same candle ─────────────────────────────
def test_tp1_then_break_even_in_the_same_candle():
    eng = engine()
    open_long(eng)
    # the high touches TP1, the close comes back below the entry
    eng.process_bar(bar(2, ENTRY, TP1 + 1, ENTRY - 3, ENTRY - 2), STEP)
    assert eng.position is not None
    assert eng.position.qty == 1.0
    assert eng.position.break_even_done is True
    assert eng.position.stop_loss == pytest.approx(ENTRY + SPEC.tick_size)


# ── 8. gap through the stop ──────────────────────────────────────────────
def test_gap_through_the_stop_fills_at_the_gap_price():
    eng = engine()
    open_long(eng)
    eng.process_bar(bar(2, STOP - 20, STOP - 19, STOP - 25, STOP - 22), STEP)
    t = eng.trades[-1]
    assert t.exit_reason == "stop_loss_gap"
    assert t.exit_price == pytest.approx(STOP - 20)
    assert t.gross_dollars < -160.0, "a gap makes the loss worse than 1R"


# ── 9. commissions on every execution ────────────────────────────────────
def test_commissions_are_charged_on_every_execution():
    eng = engine(commission=1.2)
    open_long(eng)
    eng.process_bar(bar(2, ENTRY, TP1 + 1, ENTRY - 1, TP1), STEP)
    eng.process_bar(bar(3, TP1, TP2 + 2, TP1 - 1, TP2), STEP)
    t = eng.trades[-1]
    # entry 2 contracts (1.2) + partial 1 (0.6) + final 1 (0.6)
    assert t.commission == pytest.approx(2.4, abs=1e-6)
    assert t.dollars == pytest.approx(240.0 - 2.4, abs=1e-6)
    assert t.r_multiple == pytest.approx((240.0 - 2.4) / 160.0, abs=1e-6)


# ── 10-12. quantities, no duplicate partial ──────────────────────────────
def test_partial_exit_runs_once_and_keeps_the_integer_quantity():
    eng = engine()
    open_long(eng)
    for i in range(3):
        eng.process_bar(bar(2 + i, TP1, TP1 + 1, ENTRY + 1, TP1), STEP)
    pos = eng.position
    assert pos.qty == 1.0
    exits = [e for e in pos.exits if e["reason"].startswith("partial")]
    assert len(exits) == 1, "the partial target must never execute twice"


def test_short_side_is_symmetrical():
    eng = engine()
    open_short(eng)
    eng.process_bar(bar(2, ENTRY, ENTRY + 1, SHORT_TP1 - 1, SHORT_TP1), STEP)
    assert eng.position is not None and eng.position.qty == 1.0
    eng.process_bar(bar(3, SHORT_TP1, SHORT_TP1 + 1, SHORT_TP2 - 1, SHORT_TP2), STEP)
    assert not eng.positions
    t = eng.trades[-1]
    assert round(t.gross_dollars, 2) == 240.0
    assert t.r_multiple == pytest.approx(1.5, abs=1e-3)


# ── 13. equity / drawdown while the position is partly closed ────────────
def test_equity_tracks_the_open_remainder_after_a_partial():
    eng = engine()
    open_long(eng)
    eng.process_bar(bar(2, ENTRY, TP1 + 1, ENTRY - 1, TP1), STEP)
    # +80 realised on the closed contract, +80 unrealised on the open one
    assert eng.equity == pytest.approx(10_000 + 80.0 + 80.0, abs=1e-6)
    # the remaining contract moves 10 points against the entry (still above BE)
    eng.process_bar(bar(3, TP1, TP1, ENTRY + 2, ENTRY + 2), STEP)
    assert eng.equity == pytest.approx(10_000 + 80.0 + 4.0, abs=1e-6)
    assert eng.max_drawdown_seen >= 0.0


# ── 14. slippage on a partial execution ─────────────────────────────────
def test_slippage_is_applied_to_the_partial_execution():
    eng = engine(slippage=1.0)
    eng.process_bar(bar(0, ENTRY, ENTRY + 3, ENTRY - 1, ENTRY), STEP)
    eng.submit("buy", 2.0, "market", stop_loss=STOP, take_profit=TP2)
    eng.process_bar(bar(1, ENTRY, ENTRY + 1, ENTRY - 0.5, ENTRY), STEP)
    assert eng.position is not None
    entry = eng.position.entry_price
    assert entry == pytest.approx(ENTRY + SPEC.tick_size)
    eng.process_bar(bar(2, entry, entry + 41, entry - 1, entry + 40), STEP)
    exits = eng.position.exits
    assert exits and exits[0]["reason"].startswith("partial")
    # the partial is filled one tick below its level (adverse slippage)
    level = entry + (entry - eng.position.initial_stop)
    assert exits[0]["price"] == pytest.approx(level - SPEC.tick_size, abs=1e-6)
