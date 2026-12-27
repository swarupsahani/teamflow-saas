"""Tenant-isolated WebSocket consumer for real-time workspace updates."""

from __future__ import annotations

import json
from typing import Any

from channels.generic.websocket import AsyncWebsocketConsumer

from apps.notifications.services import tenant_group_name


class WorkspaceConsumer(AsyncWebsocketConsumer):
    """Allows authenticated tenant members to subscribe ONLY to their own tenant's event group."""

    async def connect(self) -> None:
        user = self.scope.get("user")
        claims = self.scope.get("jwt_claims") or {}
        tenant_id = claims.get("tenant_id")

        if user is None or not user.is_authenticated or not tenant_id:
            await self.close(code=4401)
            return

        self.tenant_id = str(tenant_id)
        self.group_name = tenant_group_name(self.tenant_id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send(
            text_data=json.dumps(
                {
                    "event": "workspace.connected",
                    "data": {"tenant_id": self.tenant_id},
                }
            )
        )

    async def disconnect(self, close_code: int) -> None:
        group = getattr(self, "group_name", None)
        if group:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive(self, text_data: str | None = None, bytes_data: bytes | None = None) -> None:
        if not text_data:
            return
        try:
            payload = json.loads(text_data)
        except json.JSONDecodeError:
            await self.send(
                text_data=json.dumps({"event": "error", "data": {"message": "Invalid JSON"}})
            )
            return

        if payload.get("action") == "ping":
            await self.send(text_data=json.dumps({"event": "pong", "data": {}}))

    async def workspace_event(self, event: dict[str, Any]) -> None:
        await self.send(
            text_data=json.dumps(
                {
                    "event": event["event"],
                    "data": event.get("data", {}),
                }
            )
        )
