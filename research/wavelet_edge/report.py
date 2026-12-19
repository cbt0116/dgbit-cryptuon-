"""Read the committed tables without fetching data or running the simulation."""

import json
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent


def report():
    manifest = json.loads((BASE / "manifest.json").read_text())
    print("Source trades", sum(m["trades"] for m in manifest["sources"].values()))
    print("Empty bins", {k: m["empty_bins"] for k, m in manifest["series"].items()})
    raw = pd.read_csv(BASE / "replays.csv")
    table = pd.read_csv(BASE / "comparisons.csv")
    active = table.loc[table.active].copy()
    print("Replays", len(raw), "comparisons", len(table), "active", len(active))
    print("Negative net return", (active.net_return < 0).sum())
    print("Above the median random return", (active.delta > 0).sum())
    print(
        "Fewer closed trades than the random median",
        (active.closed < active.random_median_closed).sum(),
    )
    active["better"] = active.delta > 0
    active["fewer"] = active.closed < active.random_median_closed
    for keys in (["family", "level", "target", "stop"], ["minutes"], ["symbol"]):
        for index, group in active.groupby(keys):
            values = group[
                ["net_return", "random_median_net_return", "delta", "win_rate", "drawdown"]
            ].median()
            print(
                index,
                " ".join(f"{100 * x:.2f}" for x in values),
                f"{group.better.sum()}/{len(group)}",
                int(group.fewer.sum()),
            )


if __name__ == "__main__":
    report()
