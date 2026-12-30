"""Strategy registry with automatic discovery (used to build dashboard forms)."""
from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path
from typing import Any, Type

from .base import _PENDING, BaseStrategy

_REGISTRY: dict[str, Type[BaseStrategy]] = {}
_DISCOVERED = False


def register(cls: Type[BaseStrategy]) -> Type[BaseStrategy]:
    if getattr(cls, "id", "base") in ("", "base"):
        return cls
    _REGISTRY[cls.id] = cls
    return cls


def _flush_pending() -> None:
    while _PENDING:
        register(_PENDING.pop())


_flush_pending()


def _discover() -> None:
    global _DISCOVERED
    if _DISCOVERED:
        return
    pkg_dir = Path(__file__).parent
    for mod in pkgutil.iter_modules([str(pkg_dir)]):
        if mod.name in {"base", "registry"}:
            continue
        importlib.import_module(f"{__package__}.{mod.name}")
    _DISCOVERED = True


def all_strategies() -> dict[str, Type[BaseStrategy]]:
    _discover()
    return dict(_REGISTRY)


def get(strategy_id: str) -> Type[BaseStrategy]:
    regs = all_strategies()
    if strategy_id not in regs:
        raise KeyError(f"unknown strategy: {strategy_id} (available: {sorted(regs)})")
    return regs[strategy_id]


def create(strategy_id: str, **params: Any) -> BaseStrategy:
    return get(strategy_id)(**params)


def describe_all() -> list[dict]:
    return [cls.describe() for cls in all_strategies().values()]
