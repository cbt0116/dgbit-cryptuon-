"""Replay synthetic dgbit strategy proposals through shadowdesk in sim mode."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from shadowdesk.config import load_config
from shadowdesk.sim import run_sim

from dgbit_cli.export_shadowdesk import write_proposals
from dgbit_core.trading import create_strategy
from dgbit_data.cache import CacheManager
from dgbit_data.models import Exchange, Interval, KlineData


def run_example(workspace: Path) -> None:
    prices = np.linspace(100, 180, num=40)
    frame = pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01", periods=len(prices), freq="1h", tz="UTC"),
        "open": prices, "high": prices + 1, "low": prices - 1, "close": prices,
        "volume": 100.0, "turnover": prices * 100,
    })
    cache = CacheManager(str(workspace / "cache"))
    cache.save(KlineData.from_dataframe(frame, "BTCUSDT", interval=Interval.H1))
    candles = cache.get("BTCUSDT", Exchange.BYBIT, Interval.H1)
    if candles is None:
        raise RuntimeError("could not reload the example candles")

    pair = "BTC/USDT"
    candles.to_dataframe().assign(symbol=pair, source="synthetic").to_csv(
        workspace / "bars.csv", index=False
    )
    decisions = workspace / "decisions.jsonl"
    with decisions.open("w", encoding="utf-8") as output:
        write_proposals(candles, create_strategy("ma_crossover"), pair, 1.0, output, warmup=20)

    mandate = {
        "risk": {
            "symbol_allowlist": [pair],
            "max_order_notional": 155,
            "max_position_notional": {"default": 8000},
            "max_gross_exposure": 8000,
            "trading_hours": {"crypto": "always"},
        }
    }
    (workspace / "mandate.json").write_text(json.dumps(mandate), encoding="utf-8")
    desk = {
        "desk": {"name": "dgbit-example", "base_currency": "USDT", "starting_cash": 10000},
        "symbols": {pair: {"venue": "crypto", "qty_step": 0.01, "currency": "USDT"}},
        "data": {"source": "csv", "path": "bars.csv"},
        "strategy": {"kind": "recorded", "decisions": "decisions.jsonl"},
        "risk": "mandate.json",
    }
    desk_path = workspace / "desk.json"
    desk_path.write_text(json.dumps(desk), encoding="utf-8")
    result = run_sim(load_config(desk_path), workspace / "run", decisions=decisions)
    with result.journal_path.open(encoding="utf-8") as journal:
        for line in journal:
            event = json.loads(line)
            if event["kind"] == "decision":
                outcome = event["data"]
                print(f"{event['ts']} {outcome['outcome']} {outcome['reason']}")
    if not (result.fills and result.rejections):
        raise RuntimeError("expected at least one simulated fill and one rejected proposal")


def main() -> None:
    with TemporaryDirectory(prefix="dgbit-shadowdesk-") as directory:
        run_example(Path(directory))


if __name__ == "__main__":
    main()
