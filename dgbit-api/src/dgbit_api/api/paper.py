"""Read-only WebSocket relay for local paper fills."""

import asyncio
from typing import Literal

import pynng
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from dgbit_api.core.access import authorize_websocket, websocket_ready

router = APIRouter()
PAPER_ADDRESS = "tcp://127.0.0.1:15631"


class PaperFill(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    symbol: str = Field(pattern=r"^[A-Z0-9]{1,40}$")
    side: Literal["long", "short"]
    quantity: float = Field(gt=0)
    price: float = Field(gt=0)
    fee: float = Field(ge=0)
    capital: float
    exit_type: Literal["take_profit", "stop_loss"] | None


class PaperEvent(BaseModel):
    event_type: Literal["trade.entered", "trade.exited"]
    source: Literal["paper"]
    timestamp: AwareDatetime
    data: PaperFill


async def _forward(socket: pynng.Sub0, websocket: WebSocket) -> None:
    while True:
        raw = await socket.arecv()
        try:
            event = PaperEvent.model_validate_json(raw, strict=True)
        except ValidationError:
            continue
        if (event.event_type == "trade.entered") == (event.data.exit_type is None):
            # Rebuild the payload so arbitrary bus fields cannot reach clients.
            try:
                await websocket.send_json(event.model_dump(mode="json"))
            except (OSError, WebSocketDisconnect):
                return


@router.websocket("/ws/paper")
async def paper_events(websocket: WebSocket) -> None:
    """Subscribe until the client disconnects, including during quiet periods."""
    if not await authorize_websocket(websocket):
        return
    with pynng.Sub0(
        dial=PAPER_ADDRESS, block_on_dial=False, topics=b"", recv_max_size=16384
    ) as socket:
        await websocket_ready(websocket)
        async with asyncio.TaskGroup() as group:
            relay = group.create_task(_forward(socket, websocket))
            try:
                while (await websocket.receive())["type"] != "websocket.disconnect":
                    pass
            finally:
                relay.cancel()
