import math
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from dgbit_core.backtesting.performance import equity_metrics
from dgbit_core.trading.position import Position, PositionSide
from dgbit_core.trading.strategy import BaseStrategy, TradeDirection, WaveletReversalStrategy


@dataclass
class BacktestConfig:
    """Configuration for backtesting."""

    initial_capital: float = 10000.0
    transaction_fee: float = 0.001  # 0.1%
    train_split: float = 0.7  # 70% train, 30% test
    report_dir: str = "reports"
    maker_fee: float | None = None  # take-profit limit
    taker_fee: float | None = None  # market entry and stop
    slippage: float = 0.0  # adverse fraction on taker fills
    walk_forward_splits: int = 1
    lookback_window: int | None = None
    n_trials: int = 1
    sr_variance: float | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.initial_capital) or self.initial_capital <= 0:
            raise ValueError("initial_capital must be finite and positive")
        for name in ("transaction_fee", "maker_fee", "taker_fee", "slippage", "train_split"):
            value = getattr(self, name)
            if value is None and name in ("maker_fee", "taker_fee"):
                continue
            if not 0 <= value < 1:
                raise ValueError(f"{name} must be in [0, 1)")
        for name in ("walk_forward_splits", "lookback_window", "n_trials"):
            value = getattr(self, name)
            if value is None and name == "lookback_window":
                continue
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.sr_variance is None:
            if self.n_trials > 1:
                raise ValueError("sr_variance is required when n_trials is greater than one")
        elif not math.isfinite(self.sr_variance) or self.sr_variance < 0:
            raise ValueError("sr_variance must be finite and nonnegative")

    def fee_rate(self, *, maker: bool) -> float:
        rate = self.maker_fee if maker else self.taker_fee
        return self.transaction_fee if rate is None else rate


@dataclass
class Trade:
    """Represents a single trade in the backtest."""

    timestamp: datetime
    action: str  # 'entry' or 'exit'
    symbol: str
    price: float
    quantity: float
    capital: float
    pnl: float | None = None
    pnl_pct: float | None = None
    duration_minutes: float | None = None
    exit_type: str | None = None  # 'take_profit' or 'stop_loss'
    side: PositionSide = PositionSide.LONG
    fee: float = 0.0  # cost of this fill, in quote currency


@dataclass
class BacktestResult:
    """Results from a backtest run."""

    trades: list[Trade]
    equity_curve: list[dict[str, Any]]
    metrics: dict[str, Any]
    config: BacktestConfig
    open_position: Position | None = None


class Backtester:
    """Backtesting engine with clean separation of concerns."""

    def __init__(
        self,
        config: BacktestConfig | None = None,
        *,
        strategy: BaseStrategy | None = None,
    ):
        self.config = config or BacktestConfig()
        self.strategy = strategy if strategy is not None else WaveletReversalStrategy()
        self.positions: list[Position] = []
        self.trades: list[Trade] = []
        self.equity_curve: list[dict[str, Any]] = []
        self.capital = self.config.initial_capital

    def run(self, data: pd.DataFrame, *, intrabar: pd.DataFrame | None = None) -> BacktestResult:
        """Replay ordered candles, optionally resolving ambiguous exits with finer bars."""
        for col in ("timestamp", "open", "high", "low", "close", "volume"):
            if col not in data.columns:
                raise ValueError(f"Missing required column: {col}")
        times = pd.DatetimeIndex(data["timestamp"])
        if times.hasnans or not times.is_monotonic_increasing or not times.is_unique:
            raise ValueError("Candle timestamps must be strictly increasing")
        if intrabar is not None:
            fine_times = pd.DatetimeIndex(intrabar["timestamp"])
            if (
                fine_times.hasnans
                or not fine_times.is_monotonic_increasing
                or not fine_times.is_unique
            ):
                raise ValueError("Intrabar timestamps must be strictly increasing")
            if (fine_times.tz is None) != (times.tz is None):
                raise ValueError("Both candle sets must use the same timezone convention")
            intrabar = intrabar[["low", "high"]].set_axis(fine_times)

        self.capital = self.config.initial_capital
        self.positions = []
        self.trades = []
        self.equity_curve = []
        train_size = int(len(data) * self.config.train_split)
        splits = self.config.walk_forward_splits
        if splits > 1 and (not train_size or len(data) - train_size < splits):
            raise ValueError("Walk-forward splits require training data and nonempty test folds")

        # Each test candle is visited once. Refit only on rows before the next fold.
        test_size = len(data) - train_size
        starts = {train_size + fold * test_size // splits for fold in range(splits)}
        open_position = self._simulate(data, times, train_size, starts, intrabar)
        return BacktestResult(
            self.trades, self.equity_curve, self._calculate_metrics(), self.config, open_position
        )

    def _simulate(
        self,
        data: pd.DataFrame,
        times: pd.DatetimeIndex,
        train_size: int,
        starts: set[int],
        intrabar: pd.DataFrame | None,
    ) -> Position | None:
        position = None
        window = self.config.lookback_window
        for i, bar in enumerate(data.iloc[train_size:].itertuples(index=False), start=train_size):
            if i in starts:
                self.strategy.train(data.iloc[:i])
            now = times[i]
            exposed = position is not None
            if position is not None:
                exit_info = self._check_exit(position, bar.low, bar.high, times, i, intrabar)
                if exit_info:
                    self._close_position(position, exit_info, now)
                    position = None

            if position is None and self.capital > 0:
                first = max(train_size, i + 1 - window) if window else train_size
                signal = self.strategy.should_enter(data.iloc[first : i + 1])
                if signal[0]:
                    # Legacy two-value signals always open a long.
                    side = signal[2].value if len(signal) == 3 else "long"
                    if side == "both":
                        raise ValueError(
                            "TradeDirection.BOTH is ambiguous for entry; "
                            "should_enter must return LONG or SHORT for each entry signal."
                        )
                    position = self._open_position(
                        bar.close,
                        now,
                        getattr(bar, "symbol", "UNKNOWN"),
                        signal[1],
                        PositionSide(side),
                    )

            unrealized = 0.0
            if position is not None:
                unrealized = (
                    position.calculate_pnl(bar.close) * position.entry_price * position.quantity
                )
            self.equity_curve.append(
                {
                    "timestamp": now,
                    "capital": self.capital + unrealized,
                    "unrealized_pnl": unrealized,
                    "exposed": exposed,
                }
            )
        return position

    @staticmethod
    def _check_exit(
        position: Position,
        low: float,
        high: float,
        times: pd.DatetimeIndex,
        i: int,
        intrabar: pd.DataFrame | None,
    ) -> tuple[float, str] | None:
        """Use the earliest confirmed hit. Unresolved ties always go to the stop."""
        stop, target = position.stop_loss_price, position.take_profit_price
        short = position.side == PositionSide.SHORT
        stopped = high >= stop if short else low <= stop
        reached = low <= target if short else high >= target
        if stopped and reached and intrabar is not None:
            start = times[i]
            end = times[i + 1] if i + 1 < len(times) else start + (start - times[i - 1])
            bars = intrabar.iloc[
                intrabar.index.searchsorted(start) : intrabar.index.searchsorted(end)
            ]
            # Require regularly spaced sub-bars covering the parent and both hits.
            if (
                len(bars) > 1
                and bars.index.equals(pd.date_range(start, end, periods=len(bars) + 1)[:-1])
                and not bars.isna().any().any()
                and bars.low.min() == low
                and bars.high.max() == high
            ):
                stop_hits = bars.high >= stop if short else bars.low <= stop
                target_hits = bars.low <= target if short else bars.high >= target
                if target_hits.idxmax() < stop_hits.idxmax():
                    return target, "take_profit"
        if stopped:
            return stop, "stop_loss"
        if reached:
            return target, "take_profit"
        return None

    def _open_position(
        self, close: float, now: datetime, symbol: str, signal: float, side: PositionSide
    ) -> Position | None:
        budget = float(self.strategy.calculate_position_size(self.capital, signal))
        if not math.isfinite(budget) or not 0 <= budget <= self.capital:
            raise ValueError(
                "Position budget must be finite and between zero and available capital"
            )
        if not budget:
            return None
        slip = self.config.slippage if side == PositionSide.LONG else -self.config.slippage
        price = close * (1 + slip)
        if not math.isfinite(price) or price <= 0:
            raise ValueError("Entry price must be finite and positive")
        quantity = budget / price
        fee = budget * self.config.fee_rate(maker=False)
        target, stop = self.strategy.calculate_exit_prices(price, TradeDirection(side.value))
        position = Position(
            symbol=symbol,
            side=side,
            entry_price=price,
            entry_time=now,
            quantity=quantity,
            take_profit_price=target,
            stop_loss_price=stop,
            entry_fee=fee,
        )
        self.positions.append(position)
        self.capital -= fee
        self.trades.append(
            Trade(
                timestamp=now,
                action="entry",
                symbol=symbol,
                side=side,
                price=price,
                quantity=quantity,
                capital=self.capital,
                fee=fee,
            )
        )
        return position

    def _close_position(
        self, position: Position, exit_info: tuple[float, str], now: datetime
    ) -> None:
        price, exit_type = exit_info
        maker = exit_type == "take_profit"
        if not maker:
            slip = (
                self.config.slippage
                if position.side == PositionSide.SHORT
                else -self.config.slippage
            )
            price *= 1 + slip
        position.close(price, now)
        fee = position.quantity * price * self.config.fee_rate(maker=maker)
        notional = position.quantity * position.entry_price
        gross = notional * position.return_pct()
        # The entry fee was debited on the entry candle.
        self.capital += gross - fee
        pnl = gross - fee - position.entry_fee
        self.trades.append(
            Trade(
                timestamp=now,
                action="exit",
                symbol=position.symbol,
                side=position.side,
                price=price,
                quantity=position.quantity,
                capital=self.capital,
                fee=fee,
                pnl=pnl,
                pnl_pct=100 * pnl / notional,
                duration_minutes=position.duration,
                exit_type=exit_type,
            )
        )

    def _calculate_metrics(self) -> dict[str, Any]:
        exits = [trade for trade in self.trades if trade.action == "exit"]
        count = len(exits)
        pnl = [trade.pnl for trade in exits if trade.pnl is not None]
        profits = [value for value in pnl if value > 0]
        losses = [-value for value in pnl if value < 0]
        profit_factor = sum(profits) / sum(losses) if losses else (math.inf if profits else 0.0)

        def duration(side: PositionSide | None = None) -> float:
            minutes = [
                t.duration_minutes
                for t in exits
                if t.duration_minutes is not None and (side is None or t.side == side)
            ]
            return sum(minutes) / len(minutes) if minutes else 0.0

        return {
            **equity_metrics(
                self.config.initial_capital, self.equity_curve,
                n_trials=self.config.n_trials, sr_variance=self.config.sr_variance or 0.0,
            ),
            "total_trades": count,
            "wins": len(profits),
            "losses": len(losses),
            "win_rate": len(profits) / count if count else 0.0,
            "avg_return": sum(t.pnl_pct for t in exits if t.pnl_pct is not None) / (100 * count)
            if count
            else 0.0,
            "avg_duration": duration(),
            "avg_long_duration": duration(PositionSide.LONG),
            "avg_short_duration": duration(PositionSide.SHORT),
            "profit_factor": profit_factor,
            "total_fees": sum(t.fee for t in self.trades),
            "open_positions": sum(p.is_open for p in self.positions),
            "unrealized_pnl": self.equity_curve[-1]["unrealized_pnl"] if self.equity_curve else 0.0,
        }

    def plot_results(
        self, data: pd.DataFrame, result: BacktestResult, output_dir: str | None = None
    ) -> dict[str, str]:
        """Generate interactive plots of backtest results."""
        output_dir = output_dir or self.config.report_dir
        os.makedirs(output_dir, exist_ok=True)

        timestamp = pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')
        run_suffix = f"{timestamp}_{uuid4().hex}"
        files = {}

        # Create figure with secondary y-axis
        fig = make_subplots(
            rows=2, cols=1,
            shared_xaxes=True,
            vertical_spacing=0.03,
            subplot_titles=('Price Action', 'Marked Equity'),
            row_heights=[0.7, 0.3]
        )

        # Add candlestick
        fig.add_trace(
            go.Candlestick(
                x=data['timestamp'],
                open=data['open'],
                high=data['high'],
                low=data['low'],
                close=data['close'],
                name='Price'
            ),
            row=1, col=1
        )

        # Add entry points
        entries = [t for t in result.trades if t.action == 'entry']
        fig.add_trace(
            go.Scatter(
                x=[t.timestamp for t in entries],
                y=[t.price for t in entries],
                mode='markers',
                marker={"symbol": 'triangle-up', "size": 10, "color": 'green'},
                name='Entry Points'
            ),
            row=1, col=1
        )

        # Add exit points
        exits = [t for t in result.trades if t.action == 'exit']
        fig.add_trace(
            go.Scatter(
                x=[t.timestamp for t in exits],
                y=[t.price for t in exits],
                mode='markers',
                marker={"symbol": 'triangle-down', "size": 10, "color": 'red'},
                name='Exit Points'
            ),
            row=1, col=1
        )

        # Include open-position PnL at each close.
        fig.add_trace(
            go.Scatter(
                x=[e['timestamp'] for e in result.equity_curve],
                y=[e['capital'] for e in result.equity_curve],
                mode='lines',
                name='Marked Equity',
                line={"color": 'blue'}
            ),
            row=2, col=1
        )

        fig.update_layout(
            title='Backtest Results',
            yaxis_title='Price',
            yaxis2_title='Marked Equity',
            xaxis_rangeslider_visible=False,
            height=800
        )

        # Save plot
        filename = f"{output_dir}/backtest_results_{run_suffix}.html"
        fig.write_html(filename)
        files['chart'] = filename

        # Create metrics table
        metrics_fig = go.Figure()
        metrics = result.metrics
        metrics_data = [
            {'metric': 'Win Rate', 'value': f"{metrics['win_rate']*100:.1f}%"},
            {'metric': 'Avg Return', 'value': f"{metrics['avg_return']*100:.2f}%"},
            {'metric': 'Total Return', 'value': f"{metrics['total_return']*100:.2f}%"},
            {'metric': 'Max Drawdown', 'value': f"{metrics['max_drawdown']*100:.2f}%"},
            {'metric': 'Total Trades', 'value': str(metrics['total_trades'])},
            {'metric': 'Profit Factor', 'value': f"{metrics['profit_factor']:.2f}"},
            {'metric': 'Sharpe Ratio', 'value': f"{metrics['sharpe_ratio']:.4f}"},
            {'metric': 'Probabilistic Sharpe', 'value': f"{metrics['probabilistic_sharpe_ratio']:.2%}"},
            {'metric': 'Deflated Sharpe', 'value': f"{metrics['deflated_sharpe_ratio']:.2%}"},
        ]

        metrics_fig.add_trace(go.Table(
            header={"values": ['Metric', 'Value'], "fill_color": 'paleturquoise', "align": 'left'},
            cells={"values": [[d['metric'] for d in metrics_data], [d['value'] for d in metrics_data]],
                      "fill_color": 'lavender', "align": 'left'}
        ))

        metrics_fig.update_layout(title='Performance Metrics', height=400)

        metrics_filename = f"{output_dir}/performance_metrics_{run_suffix}.html"
        metrics_fig.write_html(metrics_filename)
        files['metrics'] = metrics_filename

        return files
