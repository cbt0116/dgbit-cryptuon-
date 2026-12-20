"""Exercise the checkout examples without exchange access or running services."""

import json
import runpy
from functools import partial
from pathlib import Path
from unittest.mock import Mock

import httpx
import pandas as pd
import pytest
from pybit.unified_trading import HTTP

from dgbit_core import trading
from dgbit_core.trading.strategy import StrategyRegistry

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
SAMPLE = EXAMPLES / "data" / "btcusdt_1h_sample.csv"


def test_hourly_sample():
    assert SAMPLE.stat().st_size < 200_000
    candles = pd.read_csv(SAMPLE, parse_dates=["timestamp"])
    assert list(candles) == ["timestamp", "open", "high", "low", "close", "volume"]
    assert pd.DatetimeIndex(candles.timestamp).equals(
        pd.date_range("2023-01-01", periods=336, freq="h", tz="UTC")
    )
    assert (candles.low <= candles[["open", "close"]].min(axis=1)).all()
    assert (candles.high >= candles[["open", "close"]].max(axis=1)).all()
    assert (candles.volume > 0).all()


def test_backtest_from_csv(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    runpy.run_path(str(EXAMPLES / "01_backtest_from_csv.py"), run_name="__main__")
    output = capsys.readouterr().out
    assert "ma_crossover" in output
    assert "Total return:" in output
    for prefix in ("backtest_results", "performance_metrics"):
        (report,) = (tmp_path / "reports").glob(f"{prefix}_*.html")
        assert "Plotly.newPlot" in report.read_text(encoding="utf-8")


def test_custom_strategy(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(trading, "strategy_registry", StrategyRegistry())
    runpy.run_path(str(EXAMPLES / "02_custom_strategy.py"), run_name="__main__")
    output = capsys.readouterr().out
    assert "hourly_breakout" in output
    assert "Closed trades:" in output

    strategy = trading.strategy_registry.create("hourly_breakout")
    candles = pd.DataFrame({"high": [10] * 12 + [12], "close": [9] * 12 + [11]})
    assert strategy.generate_signal(candles.iloc[:12]) == 0.0
    assert strategy.generate_signal(candles) == 1.0


def test_public_fetch_writes_only_closed_candles(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    session = Mock(spec=HTTP)
    # Bybit returns newest first, including an unfinished candle.
    session.get_kline.return_value = {
        "result": {
            "list": [
                ["4102444800000", "20", "21", "19", "20", "3", "60"],
                ["1672534800000", "12", "13", "10", "11", "2", "22"],
                ["1672531200000", "10", "13", "9", "12", "1", "12"],
            ]
        }
    }
    http = Mock(return_value=session)
    monkeypatch.setattr("pybit.unified_trading.HTTP", http)
    runpy.run_path(str(EXAMPLES / "03_fetch_bybit_klines.py"), run_name="__main__")
    http.assert_called_once_with(testnet=True, api_key="", api_secret="")
    session.get_kline.assert_called_once_with(
        category="spot",
        symbol="BTCUSDT",
        interval="60",
        limit=337,
    )
    candles = pd.read_csv(tmp_path / "reports" / "btcusdt_1h.csv")
    assert list(candles) == list(pd.read_csv(SAMPLE, nrows=0))
    assert list(candles.timestamp) == ["2023-01-01T00:00:00Z", "2023-01-01T01:00:00Z"]
    assert list(candles.close) == [12, 11]


def test_api_example_polls_for_metrics(monkeypatch, capsys):
    methods = []
    jobs = iter(
        [
            {"status": "pending"},
            {"status": "running"},
            {
                "status": "completed",
                "result": {"metrics": {"total_trades": 3, "total_return": 0.01}},
            },
        ]
    )

    def respond(request):
        methods.append(request.method)
        if request.method == "POST":
            assert request.url.path == "/api/backtests"
            assert json.loads(request.content)["strategy"] == "ma_crossover"
            return httpx.Response(200, json={"job_id": "example", "status": "pending"})
        assert request.method == "GET"
        assert request.url.path == "/api/jobs/example"
        return httpx.Response(200, json=next(jobs))

    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(
        httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(respond))
    )
    runpy.run_path(str(EXAMPLES / "04_drive_the_api.py"), run_name="__main__")
    assert methods == ["POST", "GET", "GET", "GET"]
    assert "Closed trades: 3" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("job", "message"),
    [
        ({"status": "failed", "error": "No candles"}, "No candles"),
        ({"status": "cancelled"}, "cancelled"),
        ({"status": "pending"}, "Check dgbit-worker"),
        ({"status": "running"}, "Stopped polling"),
    ],
)
def test_api_example_stops_on_job_errors_or_timeout(job, message, monkeypatch):
    def respond(request):
        if request.method == "POST":
            submitted = {"job_id": "example"}
            if job["status"] == "pending":
                submitted["warning"] = "Dispatch failed"
            return httpx.Response(200, json=submitted)
        return httpx.Response(200, json=job)

    monkeypatch.setattr("time.sleep", lambda _: None)
    example = runpy.run_path(str(EXAMPLES / "04_drive_the_api.py"))
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(SystemExit, match=message):
            example["run_backtest"](client)
