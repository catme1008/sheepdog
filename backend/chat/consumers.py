"""WebSocket consumer for live session events."""

from __future__ import annotations

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .models import ChatSession


class SessionConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=4401)
            return

        self.session_id = self.scope["url_route"]["kwargs"]["session_id"]
        owns = await self._owns_session(user.id, self.session_id)
        if not owns:
            await self.close(code=4403)
            return

        self.group_name = f"session_{self.session_id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send_json({"type": "connected", "session_id": int(self.session_id)})

    async def disconnect(self, code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive_json(self, content, **kwargs):
        # Client-to-server control is handled via REST; ignore unknown frames.
        _ = content

    async def session_event(self, event):
        await self.send_json(event["event"])

    @database_sync_to_async
    def _owns_session(self, user_id: int, session_id: str) -> bool:
        return ChatSession.objects.filter(id=session_id, owner_id=user_id).exists()
