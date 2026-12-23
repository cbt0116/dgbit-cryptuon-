# WebSocket reference

Connect to the API before submitting a backtest. The API sends a JSON message
whenever it receives a new job status. No subscription command is required.

| Endpoint | Messages |
| --- | --- |
| `/api/ws/events` | Live job updates across all jobs |
| `/api/ws/jobs/{job_uuid}` | A `subscribed` confirmation followed by updates for that UUID only |

Use the `job_id` returned by `POST /api/backtests` as the UUID. The POST waits for
the worker reply, so the job may already be complete when you receive the ID.
Fetch `GET /api/jobs/{job_uuid}` to check the current state, results and errors.

## Message format

```json
{
  "type": "job.created",
  "timestamp": "2026-12-19T18:30:00+00:00",
  "payload": {
    "job_id": "550e8400-e29b-41d4-a716-446655440000",
    "job_type": "backtest",
    "status": "pending"
  }
}
```

The timestamp records when the API prepared the notification in UTC.
All five events use the same payload fields.

| Event | Status | When sent |
| --- | --- | --- |
| `job.created` | `pending` | The API saved the new job. |
| `job.started` | `running` | The worker marked the job as running. |
| `job.completed` | `completed` | The worker saved the result. |
| `job.failed` | `failed` | The worker recorded a failure. |
| `job.cancelled` | `cancelled` | The API saved a terminal cancellation. |

Cancellation before pickup skips the calculation. An active calculation
can continue, but its late result or error cannot replace the cancelled
state. Rejected transitions emit no status event.

A dispatch problem can leave a job pending. Check the POST response for a
`warning` and use the [REST API](rest-api.md) to inspect the job.

## Example

Run this client with the API and worker running, then submit a backtest from
the dashboard or another terminal.

```python
import asyncio
import json

import websockets


async def monitor_jobs():
    async with websockets.connect("ws://localhost:8000/api/ws/events") as ws:
        async for message in ws:
            event = json.loads(message)
            if event["type"].startswith("job."):
                job = event["payload"]
                print(job["job_id"], job["status"])


asyncio.run(monitor_jobs())
```

For compatibility, sending text on the global stream returns a `ping` message
with a `received` field. The per-job stream replies with `ack` and `job_uuid`.
These control messages are separate from job updates.

## Delivery and deployment

- The API publishes creation and cancellation in the process handling the
  request. Use one API process for a complete stream of local changes.
- The worker publishes status updates over NNG. Set `NNG_EVENT_ADDRESS` to the
  same address in both processes. The default is `ipc:///tmp/dgbit_events.ipc`.
  Containers using IPC need a shared directory for the socket.
- Delivery is best effort. Disconnected clients miss events and a slow client
  may lose older queued updates. After reconnecting, use `GET /api/jobs` or
  `GET /api/jobs/{job_uuid}` to refresh state. There is no replay.
- The dashboard uses the same host as the page and switches to `wss` over
  HTTPS. Vite and nginx forward the `/api/ws/` path to the API.
- Job filtering does not provide authorization. Keep this unauthenticated API
  on a trusted local network.
