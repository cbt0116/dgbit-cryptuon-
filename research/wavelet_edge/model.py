"""Batch form of PricePredictor and the long-only, zero-slippage slice of #62."""

import numpy as np
import pywt
from numpy.lib.stride_tricks import sliding_window_view


def predict(close, family, level, window=60):
    """Return scores only for complete trailing windows, without looking ahead."""
    if len(close) < window:
        raise ValueError("Insufficient candles in test fold")
    windows = sliding_window_view(np.asarray(close, dtype=np.float64), window)
    result = np.zeros(len(windows))
    for start in range(0, len(windows), 8192):
        batch = windows[start : start + 8192]
        centered = batch - batch.mean(axis=1, keepdims=True)
        scale = batch.std(axis=1, keepdims=True)
        x = np.divide(centered, scale, out=np.zeros_like(centered), where=scale > 0)
        approximation, *details = pywt.wavedec(x, family, level=level, axis=1)
        # The shipped predictor requires ten approximation coefficients.
        if approximation.shape[1] < 10:
            return result
        falling = np.diff(approximation[:, -5:], axis=1).mean(axis=1) < 0
        # Match the implementation: first detail array, not the last.
        energy = [np.abs(detail[:, -5:]).mean(axis=1) for detail in details]
        total = sum(energy)
        ratio = np.divide(energy[0], total, out=np.zeros_like(total), where=total > 0)
        result[start : start + len(batch)] = np.where(
            falling & (ratio > 0.5), np.minimum(1, 1.5 * ratio), 0
        )
    return result


def replay(candles, scores, target, stop, fee, threshold, initial):
    """Single long. Scores start on the first eligible close. Mark open PnL at the end."""
    highs, lows, closes = candles
    cash = peak = float(initial)
    quantity = drawdown = 0.0
    entry = entry_fee = tp = sl = 0.0
    trades = wins = 0
    equity = cash
    for high, low, close, score in zip(highs, lows, closes, scores, strict=True):
        if quantity and (low <= sl or high >= tp):
            price = sl if low <= sl else tp
            gross = (price - entry) * quantity
            exit_fee = quantity * price * fee
            cash += gross - exit_fee
            wins += int(gross - exit_fee - entry_fee > 0)
            trades += 1
            quantity = 0.0
        if not quantity and score > threshold and cash > 0:
            entry = close
            tp, sl = entry * (1 + target), entry * (1 - stop)
            budget = cash * score
            quantity = budget / entry
            entry_fee = budget * fee
            cash -= entry_fee
        equity = cash + (close - entry) * quantity if quantity else cash
        if equity > peak:
            peak = equity
        elif (peak - equity) / peak > drawdown:
            drawdown = (peak - equity) / peak
    return {
        "net_return": (equity - initial) / initial,
        "win_rate": wins / trades if trades else None,
        "drawdown": drawdown,
        "closed": trades,
        "open": int(quantity > 0),
    }


def schedules(folds, seeds):
    """Draw each fold from earlier quarters only. Reuse schedules across exit rules."""
    rngs = {s: np.random.Generator(np.random.PCG64(s)) for s in seeds}
    for i in range(1, len(folds)):
        historic = np.concatenate(folds[:i])
        yield i, "signal", folds[i]
        for seed, rng in rngs.items():
            yield i, str(seed), rng.choice(historic, size=len(folds[i]), replace=True)
