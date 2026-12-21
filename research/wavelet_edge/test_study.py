"""Offline checks. Run with python -m unittest discover -s research/wavelet_edge."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from model import predict, replay, schedules
from prepare import month
from run import summarize


class StudyTests(unittest.TestCase):
    def test_default_inactive_and_no_future_closes(self):
        values = np.random.default_rng(55).normal(100, 1, 200)
        self.assertFalse(predict(values, "db1", 3).any())
        self.assertFalse(predict(np.ones(90), "db2", 2).any())
        first = predict(values[:150], "db2", 2)
        np.testing.assert_array_equal(first, predict(values, "db2", 2)[: len(first)])
        self.assertTrue(first.any())

    def test_controls_use_only_prior_quarters(self):
        folds = [np.zeros(4), np.ones(24), np.full(24, 3.0)]
        runs = list(schedules(folds, [5]))
        self.assertEqual(
            [(i, seed) for i, seed, _ in runs], [(1, "signal"), (1, "5"), (2, "signal"), (2, "5")]
        )
        self.assertFalse(runs[1][2].any())
        self.assertEqual(set(runs[3][2]), {0.0, 1.0})
        np.testing.assert_array_equal(runs[3][2], list(schedules(folds, [5]))[3][2])

    def test_tie_then_reentry_and_open_mark(self):
        candles = ([101, 111, 102], [99, 89, 98], [100, 100, 99])
        out = replay(candles, [1.0, 0.8, 0], 0.1, 0.1, 0.001, 0.75, 1000)
        # One long stops at 90. A second long spends 80% of remaining cash.
        cash = 1000 - 1 - 100 - 0.9
        equity = cash * (1 - 0.8 * 0.001 - 0.8 * 0.01)
        self.assertAlmostEqual(out["net_return"], equity / 1000 - 1)
        self.assertAlmostEqual(out["drawdown"], 1 - equity / 1000)
        self.assertEqual((out["closed"], out["open"], out["win_rate"]), (1, 1, 0))

    def test_threshold_and_empty_comparison(self):
        out = replay(([100], [100], [100]), [0.75], 0.1, 0.1, 0.001, 0.75, 1000)
        self.assertIsNone(out["win_rate"])
        self.assertEqual(out["open"], 0)
        params = {
            "symbol": "X",
            "minutes": 1,
            "family": "db1",
            "level": 3,
            "target": 0.1,
            "stop": 0.1,
            "quarter": 2,
        }
        rows = [{**params, **out, "seed": seed} for seed in ("signal", "0", "1")]
        frame = summarize(pd.DataFrame(rows))
        self.assertFalse(frame.active.iat[0])
        self.assertEqual(frame.delta.iat[0], 0)

    def test_trade_aggregation_omits_empty_minutes(self):
        times = pd.date_range("2023-01-01", periods=31, tz="UTC")
        stamps = [int(t.timestamp() * 1000) for t in times]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.csv.gz"
            pd.DataFrame(
                {"timestamp": [stamps[0] + 1000, *stamps], "price": [12, *([10] * 31)], "volume": 1}
            ).to_csv(path, index=False)
            bars, n = month(path, times[0])
            self.assertEqual((n, len(bars)), (32, 31))
            self.assertEqual(bars.iloc[0].tolist(), [10, 12, 10, 12, 2])


if __name__ == "__main__":
    unittest.main()
