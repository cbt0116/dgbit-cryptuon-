"""Rebuild spot candles using public monthly Bybit trade files, without credentials."""

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DATA = Path(__file__).resolve().parent / "data"
OHLCV = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url, path):
    temp = path.with_suffix(".part")
    with requests.Session() as session:
        session.mount(
            "https://",
            HTTPAdapter(
                max_retries=Retry(
                    total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504]
                )
            ),
        )
        with session.get(url, timeout=(15, 90), stream=True) as response:
            response.raise_for_status()
            with temp.open("wb") as output:
                for chunk in response.iter_content(1024 * 512):
                    output.write(chunk)
    temp.replace(path)


def month(path, start):
    end = start + pd.offsets.MonthBegin()
    pieces = []
    count = 0
    # The public CSV starts with id, timestamp (ms), price, volume and side.
    for block in pd.read_csv(
        path,
        usecols=["timestamp", "price", "volume"],
        chunksize=300000,
        dtype={"timestamp": "int64", "price": "float64", "volume": "float64"},
    ):
        count += len(block)
        times = pd.to_datetime(block.timestamp, unit="ms", utc=True)
        if not ((times >= start) & (times < end)).all():
            raise ValueError(f"Unexpected timestamp in {path.name}")
        if not ((block.price > 0) & (block.volume >= 0)).all():
            raise ValueError(f"Invalid trade in {path.name}")
        block["timestamp"] = times
        block = block.sort_values("timestamp", kind="stable")
        pieces.append(
            block.groupby(block.timestamp.dt.floor("min")).agg(
                open=("price", "first"),
                high=("price", "max"),
                low=("price", "min"),
                close=("price", "last"),
                volume=("volume", "sum"),
                first=("timestamp", "first"),
                last=("timestamp", "last"),
            )
        )
    # A minute can straddle two CSV chunks.
    rows = pd.concat(pieces)
    grouped = rows.groupby(level=0)
    frame = grouped.agg(OHLCV)
    if not rows["first"].is_monotonic_increasing:
        frame["open"] = rows.sort_values("first", kind="stable").groupby(level=0).open.first()
        frame["close"] = rows.sort_values("last", kind="stable").groupby(level=0).close.last()
    if frame.index.normalize().nunique() != start.days_in_month:
        raise ValueError(f"Missing a full day in {path.name}")
    return frame, count


def get_month(job):
    symbol, date, expected = job
    key = f"{symbol}-{date:%Y-%m}"
    url = f"https://public.bybit.com/spot/{symbol}/{key}.csv.gz"
    path = DATA / (key + ".csv.gz")
    if not path.exists():
        download(url, path)
    sha = digest(path)
    if expected and expected["sha256"] != sha:
        raise ValueError(f"Source changed: {url}")
    cache = DATA / (key + ".parquet")
    meta = DATA / (key + ".json")
    if cache.exists() and meta.exists():
        known = json.loads(meta.read_text())
        if known["sha256"] == sha and known["parquet_sha256"] == digest(cache):
            return known
    candles, count = month(path, date)
    candles.to_parquet(cache)
    info = {
        "url": url,
        "sha256": sha,
        "retrieved": datetime.fromtimestamp(path.stat().st_mtime, UTC).date().isoformat(),
        "trades": count,
        "minutes": len(candles),
        "parquet_sha256": digest(cache),
    }
    meta.write_text(json.dumps(info))
    print(key, count, "trades,", len(candles), "minutes", flush=True)
    return info


def prepare(config, base):
    DATA.mkdir(parents=True, exist_ok=True)
    year = config["year"]
    if not all(re.fullmatch(r"[A-Z0-9]+", sym) for sym in config["symbols"]):
        raise ValueError("Invalid symbol")
    dates = pd.date_range(f"{year}-01-01", periods=12, freq="MS", tz="UTC")
    manifest = base / "manifest.json"
    reference = json.loads(manifest.read_text()) if manifest.exists() else {}
    sources = reference.get("sources", {})
    jobs = [
        (sym, date, sources.get(f"{sym}-{date:%Y-%m}"))
        for date in dates
        for sym in config["symbols"]
    ]
    with ThreadPoolExecutor(max_workers=3) as pool:
        files = list(pool.map(get_month, jobs))
    inputs = {f"{sym}-{date:%Y-%m}": meta for (sym, date, _), meta in zip(jobs, files, strict=True)}
    series = {}
    for symbol in config["symbols"]:
        minute = pd.concat(
            [pd.read_parquet(DATA / f"{symbol}-{date:%Y-%m}.parquet") for date in dates]
        )
        for interval in config["minutes"]:
            frame = minute.groupby(minute.index.floor(f"{interval}min")).agg(OHLCV)
            key = f"{symbol}-{interval}m"
            path = DATA / (key + ".parquet")
            frame.reset_index().to_parquet(path, index=False)
            expected = (dates[-1] + pd.offsets.MonthBegin() - dates[0]) // pd.Timedelta(
                minutes=interval
            )
            series[key] = {
                "rows": len(frame),
                "empty_bins": int(expected) - len(frame),
                "first": frame.index[0].isoformat(),
                "last": frame.index[-1].isoformat(),
                "sha256": digest(path),
            }
    if reference and reference["series"] != series:
        raise ValueError("Candles differ from the recorded manifest")
    if not reference:
        manifest.write_text(json.dumps({"sources": inputs, "series": series}, indent=2) + "\n")


if __name__ == "__main__":
    import yaml

    base = Path(__file__).resolve().parent
    prepare(yaml.safe_load((base / "config.yaml").read_text()), base)
