"""Verify the RecordedAgent JSONL contract and next-bar timing offline."""

import io
import json

import pandas as pd

from dgbit_cli.export_shadowdesk import write_proposals
from dgbit_core.trading import BaseStrategy, TradeDirection
from dgbit_data.models import Interval, KlineData


class SignalAtSecondClose(BaseStrategy):
    def generate_signal(self, data):
        return 0.0

    def should_enter(self, data):
        assert len(data) <= 2
        return len(data) == 2, 0.8, TradeDirection.LONG


def test_shadowdesk_export_matches_recorded_agent_contract():
    candles = pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01", periods=3, freq="1h", tz="UTC"),
        "open": [100, 101, 102], "high": [101, 102, 103], "low": [99, 100, 101],
        "close": [100, 101, 102], "volume": 1.0, "turnover": [100, 101, 102],
    })
    data = KlineData.from_dataframe(candles, "BTCUSDT", interval=Interval.H1)
    output = io.StringIO()
    strategy = SignalAtSecondClose()
    assert write_proposals(data, strategy, "BTC/USDT", 0.25, output) == 1
    [record] = output.getvalue().splitlines()
    proposal = json.loads(record)
    assert proposal == {
        "ts": "2026-01-01T02:00:00+00:00",
        "agent_id": f"dgbit:{strategy.name}",
        "orders": [
            {"symbol": "BTC/USDT", "side": "buy", "quantity": 0.25, "order_type": "market"},
        ],
        "rationale": f"{strategy.name} entry signal on a closed candle",
        "evidence": {
            "strategy": strategy.name,
            "parameters": strategy.get_config(),
            "signal": 0.8,
            "candle_open": "2026-01-01T01:00:00+00:00",
            "interval": "60",
        },
    }
