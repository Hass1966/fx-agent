"""Metrics — Sharpe, Sortino, max DD, hit rate, profit factor, etc."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

ANNUALISATION = 252  # daily bars


@dataclass(slots=True)
class BacktestMetrics:
    n_bars: int
    n_trades: int
    total_return: float
    cagr: float
    annualised_vol: float
    sharpe: float
    sortino: float
    max_drawdown: float
    calmar: float
    hit_rate: float
    profit_factor: float
    avg_win: float
    avg_loss: float
    ev_per_bar: float
    turnover_per_bar: float
    gross_return: float
    spread_drag: float
    swap_contribution: float

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


def _sharpe(rets: pd.Series) -> float:
    rets = rets.dropna()
    if rets.empty:
        return 0.0
    std = float(rets.std())
    if std == 0:
        return 0.0
    return float(rets.mean() / std * np.sqrt(ANNUALISATION))


def _sortino(rets: pd.Series) -> float:
    rets = rets.dropna()
    if rets.empty:
        return 0.0
    downside = rets[rets < 0]
    if downside.empty:
        return 0.0
    dd_std = float(downside.std())
    if dd_std == 0:
        return 0.0
    return float(rets.mean() / dd_std * np.sqrt(ANNUALISATION))


def _max_drawdown(equity: pd.Series) -> float:
    if equity.empty:
        return 0.0
    running_max = equity.cummax()
    dd = (equity / running_max) - 1.0
    return float(dd.min())


def summarise(df: pd.DataFrame) -> BacktestMetrics:
    """Compute headline metrics from a walk-forward simulation frame."""
    if df.empty:
        return BacktestMetrics(
            n_bars=0, n_trades=0, total_return=0, cagr=0, annualised_vol=0,
            sharpe=0, sortino=0, max_drawdown=0, calmar=0, hit_rate=0,
            profit_factor=0, avg_win=0, avg_loss=0, ev_per_bar=0,
            turnover_per_bar=0, gross_return=0, spread_drag=0,
            swap_contribution=0,
        )

    net = df["net_ret"].astype(float)
    equity = (1.0 + net).cumprod()
    n_bars = len(net)
    total_return = float(equity.iloc[-1] - 1.0)
    years = max(n_bars / ANNUALISATION, 1e-9)
    cagr = float((1.0 + total_return) ** (1.0 / years) - 1.0) if total_return > -1 else -1.0
    ann_vol = float(net.std() * np.sqrt(ANNUALISATION))
    sharpe = _sharpe(net)
    sortino = _sortino(net)
    max_dd = _max_drawdown(equity)
    calmar = float(cagr / abs(max_dd)) if max_dd < -1e-9 else 0.0

    # Per-trade stats: a "trade" is a non-zero turnover event
    trades = df[df["turnover"] > 0]
    n_trades = int(len(trades))
    wins = net[net > 0]
    losses = net[net < 0]
    hit_rate = float(len(wins) / max(len(net[net != 0]), 1))
    avg_win = float(wins.mean()) if not wins.empty else 0.0
    avg_loss = float(losses.mean()) if not losses.empty else 0.0
    pf_num = float(wins.sum())
    pf_den = float(-losses.sum())
    profit_factor = float(pf_num / pf_den) if pf_den > 1e-12 else 0.0

    return BacktestMetrics(
        n_bars=n_bars,
        n_trades=n_trades,
        total_return=total_return,
        cagr=cagr,
        annualised_vol=ann_vol,
        sharpe=sharpe,
        sortino=sortino,
        max_drawdown=max_dd,
        calmar=calmar,
        hit_rate=hit_rate,
        profit_factor=profit_factor,
        avg_win=avg_win,
        avg_loss=avg_loss,
        ev_per_bar=float(net.mean()),
        turnover_per_bar=float(df["turnover"].mean()),
        gross_return=float(df["gross_ret"].sum()),
        spread_drag=float(-df["spread_cost"].sum()),
        swap_contribution=float(df["swap_ret"].sum()),
    )
