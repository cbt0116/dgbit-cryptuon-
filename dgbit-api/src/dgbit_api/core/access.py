"""Shared bearer authentication for protected HTTP and WebSocket routes."""

import asyncio
import json
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException, WebSocket
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.security.utils import get_authorization_scheme_param
from starlette.websockets import WebSocketState

from dgbit_api.core.config import settings

_bearer = HTTPBearer(auto_error=False)


def _authorized(token: object) -> bool:
    expected = settings.api_access_token.get_secret_value()
    return bool(
        expected and isinstance(token, str)
        and compare_digest(token.encode("utf-8"), expected.encode("utf-8"))
    )


def require_api_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    if credentials is None or not _authorized(credentials.credentials):
        raise HTTPException(
            status_code=401, detail="Valid API bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def authorize_websocket(websocket: WebSocket) -> bool:
    """Accept a native bearer header or one browser authentication message."""
    origin = websocket.headers.get("origin")
    if not settings.api_access_token.get_secret_value() or (
        origin is not None and origin not in settings.api_cors_origins
    ):
        await websocket.close(code=1008)
        return False

    header = websocket.headers.get("authorization")
    if header is not None:
        scheme, token = get_authorization_scheme_param(header)
        if scheme.lower() == "bearer" and _authorized(token):
            return True
        await websocket.close(code=1008)
        return False

    # Browsers cannot set an Authorization header on the upgrade request.
    # No event subscription exists until the first message is authenticated.
    await websocket.accept()
    try:
        message = await asyncio.wait_for(websocket.receive(), timeout=5)
        if message["type"] == "websocket.disconnect":
            return False
        text = message.get("text")
        if isinstance(text, str) and len(text) <= 1024:
            payload = json.loads(text)
            if (
                isinstance(payload, dict)
                and payload.get("type") == "authenticate"
                and _authorized(payload.get("token"))
            ):
                return True
    except (TimeoutError, ValueError, RecursionError):
        pass
    await websocket.close(code=1008)
    return False


async def websocket_ready(websocket: WebSocket) -> None:
    """Signal readiness after the authenticated client is subscribed."""
    if websocket.application_state == WebSocketState.CONNECTING:
        await websocket.accept()
    else:
        await websocket.send_json({"type": "authenticated"})
