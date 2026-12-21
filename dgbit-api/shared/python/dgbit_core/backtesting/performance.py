"""Statistics for the out-of-sample, marked equity series."""

from math import e, erfc, isfinite, sqrt
from statistics import NormalDist
from typing import Any

import numpy as np
from numpy.typing import ArrayLike

_EULER_GAMMA = 0.5772156649015329


def probabilistic_sharpe_ratio(returns: ArrayLike, benchmark_sr: float = 0.0) -> float:
    """Estimate confidence that a per-period Sharpe exceeds a specified benchmark."""
    values = np.asarray(returns, dtype=float)
    if values.ndim != 1 or not np.isfinite(values).all() or not isfinite(benchmark_sr):
        raise ValueError("returns must be a finite series and benchmark_sr must be finite")
    if values.size < 2:
        return 0.0

    mean = float(values.mean())
    volatility = float(values.std())
    sharpe, skew, kurtosis = 0.0, 0.0, 3.0
    if volatility:
        scaled = (values - mean) / volatility
        sharpe = mean / volatility
        skew = float(np.mean(scaled**3))
        kurtosis = float(np.mean(scaled**4))

    variance = max(1 - skew * sharpe + (kurtosis - 1) * sharpe**2 / 4, 1e-12)
    z = (sharpe - benchmark_sr) * sqrt((values.size - 1) / variance)
    return 0.5 * erfc(-z / sqrt(2))


def deflated_sharpe_ratio(returns: ArrayLike, n_trials: int, sr_variance: float) -> float:
    """Use the expected maximum Sharpe across trials as the PSR benchmark."""
    if type(n_trials) is not int or n_trials < 1:
        raise ValueError("n_trials must be a positive integer")
    if not isfinite(sr_variance) or sr_variance < 0:
        raise ValueError("sr_variance must be finite and nonnegative")
    if n_trials == 1 or sr_variance == 0:
        return probabilistic_sharpe_ratio(returns)

    # Use lower tails and symmetry to avoid rounding upper probabilities to 1.
    inverse_cdf = NormalDist().inv_cdf
    tail = 1 / n_trials
    benchmark = -sqrt(sr_variance) * (
        (1 - _EULER_GAMMA) * inverse_cdf(tail) + _EULER_GAMMA * inverse_cdf(tail / e)
    )
    return probabilistic_sharpe_ratio(returns, benchmark)


def equity_metrics(
    initial: float,
    curve: list[dict[str, Any]],
    *,
    n_trials: int = 1,
    sr_variance: float = 0.0,
) -> dict[str, float]:
    """Compute per-candle, zero-hurdle ratios including the first fill's cost."""
    equity = np.array([initial, *(row["capital"] for row in curve)], dtype=float)
    peaks = np.maximum.accumulate(equity)
    returns = np.divide(
        np.diff(equity), equity[:-1], out=np.zeros(len(curve)), where=equity[:-1] > 0
    )
    mean = returns.mean() if len(returns) else 0.0
    volatility = returns.std(ddof=1) if len(returns) > 1 else 0.0
    downside = np.sqrt(np.mean(np.minimum(returns, 0) ** 2)) if len(returns) else 0.0
    psr = probabilistic_sharpe_ratio(returns)
    dsr = psr if n_trials == 1 else deflated_sharpe_ratio(returns, n_trials, sr_variance)
    return {
        "final_capital": float(equity[-1]),
        "total_return": float((equity[-1] - initial) / initial),
        "max_drawdown": float(np.max((peaks - equity) / peaks)),
        "sharpe_ratio": float(mean / volatility) if volatility else 0.0,
        "probabilistic_sharpe_ratio": psr,
        "deflated_sharpe_ratio": dsr,
        "sortino_ratio": float(mean / downside) if downside else 0.0,
        "exposure": sum(row.get("exposed", False) for row in curve) / len(curve) if curve else 0.0,
    }
