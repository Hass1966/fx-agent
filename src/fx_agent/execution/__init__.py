"""Execution layer: paper orders against OANDA, reconcile, GBP P&L, equity curve."""

from __future__ import annotations

from .broker import Broker
from .equity import EquityWriter
from .orders import OrderRequest, submit_order
from .pnl import compute_open_pnl_gbp, compute_position_pnl_gbp
from .reconcile import reconcile_positions

__all__ = [
    "Broker",
    "EquityWriter",
    "OrderRequest",
    "compute_open_pnl_gbp",
    "compute_position_pnl_gbp",
    "reconcile_positions",
    "submit_order",
]
