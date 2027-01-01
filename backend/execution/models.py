"""Order, position and trade models used by the execution engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Side = Literal["buy", "sell"]
OrderType = Literal["market", "limit", "stop"]
Direction = Literal["long", "short"]


@dataclass
class Order:
    id: int
    symbol: str
    side: Side
    qty: float
    type: OrderType = "market"
    price: float | None = None           # limit / stop trigger
    stop_loss: float | None = None
    take_profit: float | None = None
    time_in_force: str = "GTC"
    created_at: int = 0
    created_index: int = 0
    status: str = "pending"              # pending | filled | cancelled | rejected
    filled_at: int | None = None
    filled_price: float | None = None
    tag: str = ""
    reason: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "symbol": self.symbol, "side": self.side, "qty": self.qty,
            "type": self.type, "price": self.price, "stopLoss": self.stop_loss,
            "takeProfit": self.take_profit, "createdAt": self.created_at,
            "status": self.status, "filledAt": self.filled_at,
            "filledPrice": self.filled_price, "tag": self.tag, "reason": self.reason,
            "meta": self.meta,
        }


@dataclass
class Position:
    symbol: str
    direction: Direction
    qty: float
    entry_price: float
    entry_time: int
    entry_index: int
    stop_loss: float | None = None
    take_profit: float | None = None
    initial_stop: float | None = None
    initial_qty: float = 0.0
    break_even_done: bool = False
    break_even_time: int | None = None
    break_even_price: float | None = None
    trailing_active: bool = False
    mae_points: float = 0.0
    mfe_points: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)
    exits: list[dict] = field(default_factory=list)

    @property
    def sign(self) -> int:
        return 1 if self.direction == "long" else -1


@dataclass
class TradeRecord:
    id: int
    instrument: str
    direction: Direction
    qty: float
    entry_time: int
    entry_price: float
    stop_loss: float | None
    take_profit: float | None
    exit_time: int
    exit_price: float
    exit_reason: str
    points: float
    dollars: float
    gross_dollars: float
    r_multiple: float
    commission: float
    mae_points: float
    mfe_points: float
    duration_seconds: int
    session: str | None = None
    liquidity_levels: list[dict] = field(default_factory=list)
    sweep_time: int | None = None
    choch_time: int | None = None
    entry_reason: str = ""
    exit_detail: str = ""
    exits: list[dict] = field(default_factory=list)
    break_even_time: int | None = None
    break_even_price: float | None = None
    initial_qty: float = 0.0
    initial_stop: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "instrument": self.instrument, "direction": self.direction,
            "qty": self.qty, "entryTime": self.entry_time, "entryPrice": self.entry_price,
            "stopLoss": self.stop_loss, "takeProfit": self.take_profit,
            "exitTime": self.exit_time, "exitPrice": self.exit_price,
            "exitReason": self.exit_reason, "points": self.points,
            "dollars": self.dollars, "grossDollars": self.gross_dollars,
            "rMultiple": self.r_multiple, "commission": self.commission,
            "maePoints": round(self.mae_points, 4), "mfePoints": round(self.mfe_points, 4),
            "durationSeconds": self.duration_seconds, "session": self.session,
            "liquidityLevels": self.liquidity_levels, "sweepTime": self.sweep_time,
            "chochTime": self.choch_time, "entryReason": self.entry_reason,
            "exitDetail": self.exit_detail, "meta": self.meta,
            "exits": self.exits, "breakEvenTime": self.break_even_time,
            "breakEvenPrice": self.break_even_price,
            "initialQty": self.initial_qty, "initialStop": self.initial_stop,
        }
