"""
README quick start and console scripts (#21).

The README code blocks run as written, with the Bybit fetcher patched, so these run offline.
"""

import re
import sys
from importlib.metadata import entry_points
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

README = Path(__file__).resolve().parents[2] / "README.md"


def _python_block(marker: str) -> str:
    blocks = re.findall(r"```python\n(.*?)```", README.read_text(encoding="utf-8"), re.S)
    matches = [b for b in blocks if marker in b]
    assert len(matches) == 1, f"expected one README python block containing {marker!r}"
    return matches[0]


def _candles(n: int = 1000) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.004, n)))
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2024-01-01", periods=n, freq="15min"),
            "open": close,
            "high": close * 1.003,
            "low": close * 0.997,
            "close": close,
            "volume": rng.uniform(1.0, 2.0, n),
        }
    )


def test_backtesting_package_exports_backtester():
    from dgbit_core.backtesting import BacktestConfig, Backtester, BacktestResult, Trade
    from dgbit_core.backtesting import backtester as module

    assert Backtester is module.Backtester
    assert BacktestConfig is module.BacktestConfig
    assert BacktestResult is module.BacktestResult
    assert Trade is module.Trade


def test_console_scripts_resolve():
    scripts = {ep.name: ep for ep in entry_points(group="console_scripts")}
    names = {"dgbit", "dgbit-api", "dgbit-worker", "dgbit-service-bus"}
    assert names <= scripts.keys()
    for name in sorted(names):
        assert callable(scripts[name].load()), name


def test_dgbit_api_run_binds_localhost_by_default():
    from dgbit_api.main import app, run

    with patch("uvicorn.run") as serve:
        run([])
        serve.assert_called_once_with(app, host="127.0.0.1", port=8000)
        run(["--host", "0.0.0.0", "--port", "9000"])
        serve.assert_called_with(app, host="0.0.0.0", port=9000)


def test_readme_quick_start_runs(capsys):
    code = _python_block("backtester.run(data)")
    with patch(
        "dgbit_core.data.data_fetcher.BybitDataFetcher.get_kline_data", return_value=_candles()
    ) as fetch:
        exec(compile(code, "README.md", "exec"), {})
    fetch.assert_called_once()
    out = capsys.readouterr().out
    assert "Total Return:" in out
    assert "Max Drawdown:" in out


def test_readme_custom_strategy_runs():
    from dgbit_core.trading.strategy import strategy_registry

    namespace: dict = {}
    try:
        exec(compile(_python_block("class MyMomentumStrategy"), "README.md", "exec"), namespace)
        strategy = strategy_registry.create("my_momentum", lookback_period=5)
        assert strategy.lookback_period == 5
        assert strategy.volume_threshold == 1.5
        assert strategy.generate_signal(_candles(100)) in (0.2, 0.5, 0.8)
    finally:
        strategy_registry._registry.pop("my_momentum", None)
        strategy_registry._metadata.pop("my_momentum", None)


def test_json_logging_writes_one_json_object_per_line(capsys):
    """setup_logging's JSON format used a handler python-json-logger does not have."""
    import json

    from loguru import logger

    from dgbit_api.core.logging import setup_logging

    setup_logging(log_level="INFO", format="json")
    try:
        logger.info("worker ready")
        line = capsys.readouterr().out.strip().splitlines()[-1]
        record = json.loads(line)
        assert record["record"]["message"] == "worker ready"
        assert record["record"]["level"]["name"] == "INFO"
    finally:
        logger.remove()
        logger.add(sys.stderr)
