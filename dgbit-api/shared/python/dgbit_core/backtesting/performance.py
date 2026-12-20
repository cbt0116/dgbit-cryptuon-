"""Statistics for the out-of-sample, marked equity series."""

from typing import Any

import numpy as np


def equity_metrics(initial: float, curve: list[dict[str, Any]]) -> dict[str, float]:
    """Compute per-candle, zero-hurdle ratios including the first fill's cost."""
    equity = np.array([initial, *(row["capital"] for row in curve)], dtype=float)
    peaks = np.maximum.accumulate(equity)
    returns = np.divide(
        np.diff(equity), equity[:-1], out=np.zeros(len(curve)), where=equity[:-1] > 0
    )
    mean = returns.mean() if len(returns) else 0.0
    volatility = returns.std(ddof=1) if len(returns) > 1 else 0.0
    downside = np.sqrt(np.mean(np.minimum(returns, 0) ** 2)) if len(returns) else 0.0
    return {
        "final_capital": float(equity[-1]),
        "total_return": float((equity[-1] - initial) / initial),
        "max_drawdown": float(np.max((peaks - equity) / peaks)),
        "sharpe_ratio": float(mean / volatility) if volatility else 0.0,
        "sortino_ratio": float(mean / downside) if downside else 0.0,
        "exposure": sum(row.get("exposed", False) for row in curve) / len(curve) if curve else 0.0,
    }
