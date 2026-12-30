"""Execution engine configuration: costs, fill policy and prop-firm rules."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

SlTpPolicy = Literal["sl_first", "tp_first", "optimistic"]


@dataclass
class PropFirmRules:
    """Generic prop-firm risk rules (nothing is hard-coded for a vendor)."""

    enabled: bool = False
    daily_loss_limit: float | None = None          # $ lost in a day -> stop trading
    max_drawdown: float | None = None               # $ from the initial balance
    trailing_drawdown: float | None = None          # $ from the equity high-water mark
    profit_target: float | None = None
    max_position_size: float | None = None          # contracts
    consistency_rule: float | None = None           # max share of profit from the best day
    scaling_rules: dict | None = None               # {"max_contracts_after_target": 2, ...}

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ExecutionConfig:
    initial_balance: float = 10_000.0
    commission_per_contract: float | None = None     # None -> instrument spec
    slippage_ticks: float | None = None              # None -> instrument spec
    spread_ticks: float | None = None                # None -> instrument spec
    sl_tp_policy: SlTpPolicy = "sl_first"            # conservative default
    allow_pyramiding: bool = False
    max_open_positions: int = 1
    max_trades_per_day: int | None = None
    tick_size: float | None = None
    point_value: float | None = None
    contract_size: float = 1.0
    breakeven_at_r: float | None = None
    trailing_start_r: float | None = None
    trailing_distance_points: float | None = None
    partial_targets: list[tuple[float, float]] = field(default_factory=list)
    force_close_time: str | None = None              # "HH:MM" New York
    daily_loss_limit: float | None = None
    max_drawdown: float | None = None
    prop_firm: PropFirmRules = field(default_factory=PropFirmRules)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["prop_firm"] = self.prop_firm.to_dict()
        return d
