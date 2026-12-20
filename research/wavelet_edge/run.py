"""Execute the preregistered comparison. Only --prepare can access the network."""

import argparse
import json
from itertools import product
from pathlib import Path

import pandas as pd
import yaml
from model import predict, replay, schedules
from prepare import DATA, digest, prepare

KEYS = ["symbol", "minutes", "family", "level", "target", "stop", "quarter"]


def evaluate(frame, symbol, minutes, cfg):
    windows = cfg["window"]
    quarters = [frame[frame.timestamp.dt.quarter == q] for q in range(1, 5)]
    candles = [
        tuple(chunk[k].iloc[windows - 1 :].tolist() for k in ("high", "low", "close"))
        for chunk in quarters
    ]
    for family, level in product(cfg["families"], cfg["levels"]):
        folds = [predict(part.close, family, level, windows) for part in quarters]
        for i, seed, scores in schedules(folds, cfg["seeds"]):
            scores = scores.tolist()
            for target, stop in cfg["exits"]:
                stats = replay(
                    candles[i],
                    scores,
                    target,
                    stop,
                    cfg["fee"],
                    cfg["threshold"],
                    cfg["initial_capital"],
                )
                yield {
                    "symbol": symbol,
                    "minutes": minutes,
                    "family": family,
                    "level": level,
                    "target": target,
                    "stop": stop,
                    "quarter": i + 1,
                    "seed": seed,
                    **stats,
                }


def summarize(raw):
    signal = raw[raw.seed == "signal"].set_index(KEYS).drop(columns="seed")
    controls = raw[raw.seed != "signal"].groupby(KEYS)
    med = (
        controls[["net_return", "win_rate", "drawdown", "closed", "open"]]
        .median()
        .add_prefix("random_median_")
    )
    paired = signal.join(med)
    paired["delta"] = paired.net_return - paired.random_median_net_return
    paired["active"] = paired.closed + paired.open > 0
    return paired.sort_index().reset_index()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.yaml"))
    parser.add_argument(
        "--prepare",
        action="store_true",
        help="Download public spot archives and aggregate them first",
    )
    args = parser.parse_args()
    base = args.config.resolve().parent
    cfg = yaml.safe_load(args.config.read_text())
    if args.prepare:
        prepare(cfg, base)
    manifest = json.loads((base / "manifest.json").read_text())
    rows = []
    for sym, minutes in product(cfg["symbols"], cfg["minutes"]):
        key = f"{sym}-{minutes}m"
        path = DATA / (key + ".parquet")
        if not path.exists():
            parser.error(
                f"Missing {path.name}. Run again with --prepare to rebuild from public files."
            )
        if digest(path) != manifest["series"][key]["sha256"]:
            raise ValueError(f"Check input hash for {key}")
        frame = pd.read_parquet(path)
        if (
            not frame.timestamp.is_monotonic_increasing
            or not frame.timestamp.is_unique
            or not (frame.timestamp.dt.year == cfg["year"]).all()
        ):
            raise ValueError(f"Invalid time index for {key}")
        rows.extend(evaluate(frame, sym, minutes, cfg))
        print(key, len(rows), "cumulative replays", flush=True)
    raw = pd.DataFrame(rows)
    paired = summarize(raw)
    raw.to_csv(base / "replays.csv", index=False, float_format="%.12g", lineterminator="\n")
    paired.to_csv(base / "comparisons.csv", index=False, float_format="%.12g", lineterminator="\n")
    print(
        paired.groupby(["family", "level", "target", "stop"]).agg(
            active=("active", "sum"), trades=("closed", "sum"), median_delta=("delta", "median")
        )
    )


if __name__ == "__main__":
    main()
