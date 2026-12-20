"""Optional offline cross-check using the dgbit version from PR #62."""

from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from model import predict, replay, schedules
from prepare import DATA

from dgbit_core.backtesting import BacktestConfig, Backtester, BacktestResult
from dgbit_core.models.predictor import PricePredictor
from dgbit_core.trading import BaseStrategy, WaveletReversalStrategy


class Scheduled(BaseStrategy):
    def __init__(self, scores, **kwargs):
        super().__init__(**kwargs)
        self.scores = scores

    def generate_signal(self, data):
        return self.scores[len(data) - 1]


def verify():
    if not hasattr(BacktestResult, "open_position"):
        raise SystemExit("Use the accounting revision from #62 for this check.")
    cfg = yaml.safe_load(Path(__file__).with_name("config.yaml").read_text())
    n = cfg["window"]
    tested = 0
    for symbol, minutes in product(cfg["symbols"], cfg["minutes"]):
        data = pd.read_parquet(DATA / f"{symbol}-{minutes}m.parquet")
        q1, q2 = (data[data.timestamp.dt.quarter == q].reset_index(drop=True) for q in (1, 2))
        for family, level in product(cfg["families"], cfg["levels"]):
            source = PricePredictor()
            source.wavelet, source.level = family, level
            sample = q2.iloc[:300]
            expected = [source.predict(sample.iloc[:i]) for i in range(n, len(sample) + 1)]
            np.testing.assert_allclose(
                predict(sample.close, family, level, n), expected, atol=1e-12, rtol=0
            )
            tested += len(expected)
            if (symbol, minutes) != ("BTCUSDT", 60):
                continue
            folds = [predict(q.close, family, level, n) for q in (q1, q2)]
            for _, seed, scores in schedules(folds, [0]):
                prices = tuple(q2[k].iloc[n - 1 :].tolist() for k in ("high", "low", "close"))
                for target, stop in cfg["exits"]:
                    run = Backtester(
                        BacktestConfig(
                            initial_capital=cfg["initial_capital"],
                            transaction_fee=cfg["fee"],
                            train_split=0,
                        )
                    )
                    params = {
                        "take_profit_pct": target,
                        "stop_loss_pct": stop,
                        "min_signal_threshold": cfg["threshold"],
                    }
                    if (family, level, seed) == ("db1", 3, "signal"):
                        run.strategy = WaveletReversalStrategy(**params)
                    else:
                        run.strategy = Scheduled(np.pad(scores, (n - 1, 0)), **params)
                    actual = run.run(q2).metrics
                    measured = replay(
                        prices,
                        scores.tolist(),
                        target,
                        stop,
                        cfg["fee"],
                        cfg["threshold"],
                        cfg["initial_capital"],
                    )
                    np.testing.assert_allclose(
                        [
                            actual[k]
                            for k in (
                                "total_return",
                                "max_drawdown",
                                "total_trades",
                                "open_positions",
                                "win_rate",
                            )
                        ],
                        [
                            measured["net_return"],
                            measured["drawdown"],
                            measured["closed"],
                            measured["open"],
                            measured["win_rate"] or 0,
                        ],
                        atol=1e-10,
                        rtol=0,
                    )
    print(f"Checked {tested} scores and the signal and seed 0 for every BTCUSDT hourly Q2 variant.")


if __name__ == "__main__":
    verify()
