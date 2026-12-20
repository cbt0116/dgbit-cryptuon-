"""Submit one backtest to a local dgbit API and poll its job for results."""

from time import sleep

import httpx


def run_backtest(client: httpx.Client) -> None:
    response = client.post(
        "/api/backtests",
        json={
            "symbol": "BTCUSDT",
            "interval": "60",
            "limit": 336,
            "strategy": "ma_crossover",
            "strategy_params": {"ma_type": "ema"},
        },
    )
    response.raise_for_status()
    submitted = response.json()
    path = f"/api/jobs/{submitted['job_id']}"
    print(f"Tracking {path}")

    # The POST can already report completion. The stored job holds the metrics.
    for attempt in range(30):
        if attempt:
            sleep(1)
        response = client.get(path)
        response.raise_for_status()
        job = response.json()
        status = job["status"]
        print(status)
        if status == "completed":
            metrics = job["result"]["metrics"]
            print(f"Closed trades: {metrics['total_trades']}")
            print(f"Total return: {metrics['total_return']:.2%}")
            return
        if status in {"failed", "cancelled"}:
            raise SystemExit(job.get("error") or f"Backtest {status}")
        if status == "pending" and submitted.get("warning"):
            raise SystemExit(f"{submitted['warning']}. Check dgbit-worker and GET {path}.")

    raise SystemExit(f"Stopped polling. Check GET {path} before submitting another job.")


def main() -> None:
    # The API may wait for a worker reply before returning the job ID.
    try:
        with httpx.Client(base_url="http://127.0.0.1:8000", timeout=65, trust_env=False) as client:
            run_backtest(client)
    except httpx.HTTPError as exc:
        raise SystemExit(f"Check the local dgbit API and worker logs. {exc}") from exc


if __name__ == "__main__":
    main()
