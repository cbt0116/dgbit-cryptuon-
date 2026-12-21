# Use dgbit and Bybit MCP together

Use `dgbit` to discover strategies, inspect your local cache and replay
historical candles. Its tools are read-only and never place orders. Use
`bybit` for current market data and, with a read-only exchange key, account
state. [Bybit's official server](https://github.com/bybit-exchange/trading-mcp)
also exposes trading tools, so keep account access read-only during research.

## Configure both servers

Install [dgbit's MCP extra](mcp.md#install) and Node.js 20.6 or newer. Add both
entries to a client that accepts `mcpServers`, such as Claude Desktop or
Cursor. Replace the paths with the installed executable and local cache
directory. The Bybit entry starts on testnet without credentials.

```json
{
  "mcpServers": {
    "dgbit": {
      "command": "/absolute/path/to/dgbit-mcp",
      "args": ["--cache-dir", "/absolute/path/to/cache"]
    },
    "bybit": {
      "command": "npx",
      "args": ["-y", "bybit-official-trading-server@2.2.1"],
      "env": {"BYBIT_TESTNET": "true"}
    }
  }
}
```

On Windows, point the first entry at `Scripts\dgbit-mcp.exe` inside your
environment. If the MCP client cannot launch `npx` directly on Windows, use
`cmd.exe` for the Bybit command and prepend `"/d", "/c", "npx.cmd"` to its
arguments.

For Claude Code, register each server by name or use the same entries in a
local MCP configuration. Skip the standalone dgbit entry if the plugin
already enabled its server.

Bybit's public market tools work without a key. If you need account data,
create a Bybit key with read-only permissions in the environment you intend
to query. Supply the credentials only to the Bybit server using your client's
local secret configuration. Keep credentials out of prompts, shared MCP
configuration, and version control. Check for credentials inherited by your
client before starting a credential-free session.

## Select the server for each task

The two tool lists have no overlapping names for the Bybit package version
shown above. In clients that group tools by server, select `dgbit` for
`list_strategies`, `describe_strategy`, `cache_status` and `run_backtest`.
Select `bybit` for public market queries or read-only account queries. Claude
Code displays server-qualified tool names, for example
`mcp__dgbit__run_backtest`.
