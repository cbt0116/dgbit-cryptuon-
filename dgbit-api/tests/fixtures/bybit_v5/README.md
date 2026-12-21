These fixtures use the public response examples from Bybit's V5 documentation.

- `kline-inverse-60.json` comes from [Get Kline](https://bybit-exchange.github.io/docs/v5/market/kline#response-example).
- `instruments-linear.json` and `instruments-spot.json` come from [Get Instruments Info](https://bybit-exchange.github.io/docs/v5/market/instrument#response-example).
- `tickers-spot.json` comes from [Get Tickers](https://bybit-exchange.github.io/docs/v5/market/tickers#response-example).

The spot kline rows generated in the test module are synthetic. They exercise the
remaining interval mappings with distinct open times and prices.
