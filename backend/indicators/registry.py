"""Indicator registry with automatic discovery of every BaseIndicator subclass.

Adding a new Python indicator file inside ``backend/indicators/`` is enough for
it to appear in the ``/api/indicators`` endpoint **and** in the Viewer.
"""
from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path
from typing import Any, Type

from .base import _PENDING, BaseIndicator

_REGISTRY: dict[str, Type[BaseIndicator]] = {}
_DISCOVERED = False


def _flush_pending() -> None:
    while _PENDING:
        cls = _PENDING.pop()
        register(cls)


def register(cls: Type[BaseIndicator]) -> Type[BaseIndicator]:
    if not cls.id or cls.id == "base":
        return cls
    _REGISTRY[cls.id] = cls
    return cls


_flush_pending()


def _discover_from_package() -> None:
    global _DISCOVERED
    if _DISCOVERED:
        return
    pkg_dir = Path(__file__).parent
    pkg_name = __package__
    for mod in pkgutil.iter_modules([str(pkg_dir)]):
        if mod.name in {"base", "registry"}:
            continue
        importlib.import_module(f"{pkg_name}.{mod.name}")
    _DISCOVERED = True


def all_indicators() -> dict[str, Type[BaseIndicator]]:
    _discover_from_package()
    return dict(_REGISTRY)


def get(indicator_id: str) -> Type[BaseIndicator]:
    regs = all_indicators()
    if indicator_id not in regs:
        raise KeyError(f"unknown indicator: {indicator_id} (available: {sorted(regs)})")
    return regs[indicator_id]


def create(indicator_id: str, **params: Any) -> BaseIndicator:
    return get(indicator_id)(**params)


def describe_all() -> list[dict]:
    return [cls().describe() for cls in all_indicators().values()]


def param_schema(indicator_id: str) -> dict:
    cls = get(indicator_id)
    return {"id": cls.id, "name": cls.name, "version": cls.version, "params": cls.PARAMS}
