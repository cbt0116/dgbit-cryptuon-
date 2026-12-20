
import numpy as np
import pandas as pd
import pywt


class PricePredictor:
    def __init__(self):
        self.wavelet = 'db1'  # Daubechies 1 wavelet
        self.level = 3        # Decomposition level
        self.window_size = 60  # Number of closes, independent of the candle interval

    def decompose_signal(self, data: np.ndarray) -> tuple[np.ndarray, list[np.ndarray]]:
        """Perform wavelet decomposition on price data"""
        coeffs = pywt.wavedec(data, self.wavelet, level=self.level)
        return coeffs[0], coeffs[1:]

    def detect_trend_change(self, approximation: np.ndarray, details: list[np.ndarray]) -> float:
        """Score a falling trend when the finest detail band dominates."""
        # The default 60-close db1 decomposition yields eight level-3 approximations.
        lookback = 5
        if len(approximation) < lookback or not details:
            return 0.0
        if any(len(band) < lookback for band in details):
            return 0.0

        # The sign of the mean difference depends only on the endpoints.
        # Ignore roundoff between equal coefficients of the normalised signal.
        falling = approximation[-1] < approximation[-lookback] - 1e-12
        if not falling:
            return 0.0

        # wavedec returns details from coarsest to finest (cD3, cD2, cD1 at level 3).
        magnitudes = [np.abs(band[-lookback:]).mean() for band in details]
        total = sum(magnitudes)
        finest_share = magnitudes[-1] / total if total > 0 else 0.0
        if finest_share > 0.5:
            return min(1.0, float(finest_share) * 1.5)

        return 0.0

    def predict(self, df: pd.DataFrame) -> float:
        """Score the most recent complete window of closes, returning zero during warm-up."""
        if len(df) < self.window_size:
            return 0.0

        prices = df['close'].iloc[-self.window_size:].to_numpy(dtype=float, na_value=np.nan)
        if not np.isfinite(prices).all():
            return 0.0
        scale = prices.std()
        if scale == 0:
            return 0.0

        approximation, details = self.decompose_signal((prices - prices.mean()) / scale)
        return self.detect_trend_change(approximation, details)

    def train(self, df: pd.DataFrame):
        """No training needed for wavelet analysis"""
        pass
