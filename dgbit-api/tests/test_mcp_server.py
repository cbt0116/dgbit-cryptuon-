"""Exercise the optional server in process without a service bus or exchange."""

import json
from pathlib import Path

import pandas as pd
import pytest
from click.testing import CliRunner
from loguru import logger

from dgbit_cli import cli
from dgbit_core.mcp_server import create_server
from dgbit_data.cache import CacheManager
from dgbit_data.models import Interval, KlineData

ToolError = pytest.importorskip("mcp.server.mcpserver.exceptions").ToolError
REQUEST = {
    "strategy": "ma_crossover",
    "symbol": "BTCUSDT",
    "interval": "1h",
    "start": "2025-01-01T00:00:00Z",
    "end": "2025-01-04T07:00:00Z",
}


@pytest.fixture
def server(tmp_path):
    return create_server(str(tmp_path / "cache"))


def test_mcp_cli_keeps_logs_out_of_stdio_protocol(monkeypatch):
    def run_server(cache_dir):
        assert cache_dir == "cache"
        logger.debug("MCP diagnostic")

    monkeypatch.setattr("dgbit_core.mcp_server.run_server", run_server)
    result = CliRunner().invoke(cli, ["--verbose", "mcp", "--cache-dir", "cache"])
    assert result.exit_code == 0
    assert not result.stdout
    assert "MCP diagnostic" in result.stderr


def seed_cache(tmp_path, *, gap=False):
    candles = pd.read_csv(Path(__file__).parent / "data" / "ma.csv", parse_dates=["timestamp"])
    if gap:
        candles = candles.drop(index=10)
    data = KlineData.from_dataframe(
        candles.assign(turnover=0), symbol="BTCUSDT", interval=Interval.H1
    )
    CacheManager(str(tmp_path / "cache")).save(data)


async def call(server, tool_name, **kwargs):
    reply = await server.call_tool(tool_name, kwargs)
    assert not reply.is_error
    return json.loads(json.dumps(reply.structured_content, allow_nan=False))


async def test_registry_and_read_only_annotations(server):
    tools = await server.list_tools()
    assert {t.name for t in tools} == {
        "list_strategies",
        "describe_strategy",
        "cache_status",
        "run_backtest",
    }
    for tool in tools:
        assert tool.annotations.read_only_hint
        assert not tool.annotations.destructive_hint
        assert tool.annotations.idempotent_hint
        assert not tool.annotations.open_world_hint
    names = await call(server, "list_strategies")
    assert {"ma_crossover", "bollinger_bands", "wavelet_reversal", "rsi"} <= names.keys()
    description = await call(server, "describe_strategy", name="ma_crossover")
    assert description["metadata"]["description"] == names["ma_crossover"]
    assert description["defaults"]["fast_period"] == 10
    with pytest.raises(ToolError, match="list_strategies"):
        await call(server, "describe_strategy", name="unknown")


async def test_missing_cache_has_no_side_effects(server, tmp_path):
    assert (await call(server, "cache_status"))["total_files"] == 0
    with pytest.raises(ToolError, match="backfill"):
        await call(server, "run_backtest", **REQUEST)
    assert not (tmp_path / "cache").exists()


async def test_cached_backtest_is_read_only(server, tmp_path, capsys):
    seed_cache(tmp_path)
    paths = list((tmp_path / "cache").iterdir())
    before = {p: p.read_bytes() for p in paths}
    status = await call(server, "cache_status")
    assert status["total_files"] == 1
    assert status["symbol_details"][0]["record_count"] == 80
    assert str(tmp_path) not in str(status)
    result = await call(server, "run_backtest", **REQUEST, fee=0, initial_capital=2000)
    assert result["candles"] == 80
    assert result["trades"]["exits"] == result["metrics"]["total_trades"] > 0
    assert result["metrics"]["final_capital"] > 2000
    assert result["metrics"]["profit_factor"] is None
    assert {p: p.read_bytes() for p in (tmp_path / "cache").iterdir()} == before
    assert capsys.readouterr().out == ""


async def test_partial_cache_rejected(server, tmp_path):
    seed_cache(tmp_path, gap=True)
    with pytest.raises(ToolError, match="backfill"):
        await call(server, "run_backtest", **REQUEST)
    # A complete subrange works with native interval codes and UTC offsets.
    request = {**REQUEST, "interval": "60", "start": "2025-01-02T08:00:00+08:00"}
    assert (await call(server, "run_backtest", **request))["candles"] == 56


async def test_backtest_sharpe_trial_inputs(server, tmp_path):
    seed_cache(tmp_path)
    with pytest.raises(ToolError, match="sr_variance is required"):
        await call(server, "run_backtest", **REQUEST, n_trials=2)
    result = await call(server, "run_backtest", **REQUEST, n_trials=10, sr_variance=0.1)
    metrics = result["metrics"]
    assert 0 <= metrics["deflated_sharpe_ratio"] < metrics["probabilistic_sharpe_ratio"] <= 1


@pytest.mark.parametrize(
    "invalid",
    [
        {"strategy": "missing"},
        {"start": REQUEST["end"]},
        {"end": "2025-01-01"},
        {"symbol": "../unsafe"},
        {"interval": "unknown"},
        {"initial_capital": 0},
        {"fee": -0.1},
    ],
)
async def test_invalid_inputs(server, invalid):
    with pytest.raises(ToolError):
        await call(server, "run_backtest", **{**REQUEST, **invalid})
