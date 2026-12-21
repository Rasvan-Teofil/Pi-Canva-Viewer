import asyncio
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self.connections: dict[str, WebSocket] = {}
        self.command_results: dict[str, dict[str, Any]] = {}
        self.device_state: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    def is_online(self, device_id: str) -> bool:
        return device_id in self.connections

    async def connect(self, device_id: str, ws: WebSocket) -> None:
        async with self._lock:
            old = self.connections.get(device_id)
            self.connections[device_id] = ws
        if old is not None and old is not ws:
            try:
                await old.close(code=4000)
            except Exception:
                pass

    async def disconnect(self, device_id: str, ws: WebSocket) -> None:
        async with self._lock:
            if self.connections.get(device_id) is ws:
                del self.connections[device_id]

    async def send(self, device_id: str, message: dict) -> bool:
        ws = self.connections.get(device_id)
        if ws is None:
            return False
        try:
            await ws.send_json(message)
            return True
        except Exception:
            await self.disconnect(device_id, ws)
            return False
