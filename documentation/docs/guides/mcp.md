# Read-only MCP server

Use `dgbit-mcp` to inspect registered strategies and replay local Bybit candles.
The server runs over standard input and output. It has no order, download or
cache-writing tools. It needs no API keys, REST server or service bus. Logs go
to standard error.

For live market queries alongside a local backtest, see
[Use dgbit and Bybit MCP together](agents-with-bybit-mcp.md).

## MCP Registry release

The root `server.json` describes the alpha server for the official MCP
Registry. Its PyPI runtime launches `dgbit mcp`, which serves the same tools
as `dgbit-mcp`. Before publishing a registry update, align the manifest's
server and package versions with the PyPI release. That release must include
the MCP server and the registry ownership marker in the README. Then run
`mcp-publisher validate server.json` before publishing the listing.

## Install

```sh
python -m pip install "dgbit[mcp]"
```

From a checkout, use `python -m pip install -e ".[dev,mcp]"` instead. The
optional extra installs the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).
Use the absolute path to the installed executable and the same cache directory
used by the data service. The default is `data/cache` relative to the server's
working directory. On Windows the executable is `Scripts\dgbit-mcp.exe` inside
your virtual environment.

## Connect a client

### Claude Code

The dgbit plugin includes `.mcp.json`. Activate the environment before starting
Claude Code so Python and `dgbit-mcp` are on PATH. For a custom cache or a
standalone [Claude Code connection](https://code.claude.com/docs/en/mcp),
register the server directly and avoid enabling it twice.

```sh
claude mcp add --transport stdio dgbit -- /absolute/path/to/dgbit-mcp --cache-dir /absolute/path/to/cache
```

### Claude Desktop and Cursor

In [Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers),
open Settings, Developer, Edit Config and merge the following entry into
`claude_desktop_config.json`. Restart the app. In [Cursor](https://cursor.com/docs/context/mcp)
use the same entry in the project's `.cursor/mcp.json`. Replace both paths.

```json
{
  "mcpServers": {
    "dgbit": {
      "command": "/absolute/path/to/dgbit-mcp",
      "args": ["--cache-dir", "/absolute/path/to/cache"]
    }
  }
}
```

### VS Code

Add the server to [VS Code](https://code.visualstudio.com/docs/agent-customization/mcp-servers)
in `.vscode/mcp.json` and start it from the editor's MCP server list.

```json
{
  "servers": {
    "dgbit": {
      "type": "stdio",
      "command": "/absolute/path/to/dgbit-mcp",
      "args": ["--cache-dir", "/absolute/path/to/cache"]
    }
  }
}
```

## Run a cached backtest

1. Call `list_strategies`, then `describe_strategy` with a returned `name`.
2. Use `cache_status` to find a Bybit symbol, interval and available UTC range.
   If the cache is empty or incomplete, backfill it separately with
   `dgbit_data.client.DataServiceClient().backfill(symbol, interval, start_time, end_time)`
   against a running data service. Pass timezone-aware Python datetimes and
   check that the server points to that service's cache.
3. Call `run_backtest` with arguments like these.

```json
{
  "strategy": "ma_crossover",
  "symbol": "BTCUSDT",
  "interval": "1h",
  "start": "2025-01-01T00:00:00Z",
  "end": "2025-01-04T07:00:00Z",
  "initial_capital": 10000,
  "fee": 0.001
}
```

The time bounds are inclusive candle opens. Use an explicit timezone and
a continuous range of 2 to 10,000 candles. The server uses the whole window,
the strategy defaults, and the optional initial capital and per-side fee
fraction shown above. Results contain trade counts and metrics. Non-finite
values such as infinite profit factor become JSON `null`.

Read the [backtesting guide](backtesting.md) and
[modelling caveats in #32](https://github.com/cryptuon/dgbit/issues/32)
before interpreting results. A replay cannot establish live execution parity.
