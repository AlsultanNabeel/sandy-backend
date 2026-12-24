"""Streaming voice WebSocket: `routes` lets a socket in, `session` runs its call (§3 of the map)."""
from app.api.voice_ws.routes import register_voice_ws

__all__ = ["register_voice_ws"]
