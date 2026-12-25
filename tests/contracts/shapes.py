"""What the current and the previous app and robot send, and the fields each reads back.

Each call names who makes it and where that client reads each field, so a break says the
field and who uses it. A field is a path: `items[].id` is `id` in every row of `items`; its
type is what the client decodes it as (a missing required field, or another type, fails the
client's decoding). The two versions of each send the same shapes but for the version they
say (`app/api/compat.py`); when a version changes a shape, its own calls go here beside the
other's, and the older ones go when that version leaves the window.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.api import compat

APP_NOW = f"app {compat.APP_CURRENT}"
APP_BEFORE = f"app {compat.APP_PREVIOUS}"
ROBOT_NOW = f"robot {compat.ROBOT_CURRENT}"
ROBOT_BEFORE = f"robot {compat.ROBOT_PREVIOUS}"

# What each app version says on every HTTP call: the one before says none.
APP_HEADERS = {APP_NOW: {compat.APP_HEADER: str(compat.APP_CURRENT)}, APP_BEFORE: {}}
APP_HELLO = {APP_NOW: {compat.APP_HELLO_FIELD: compat.APP_CURRENT}, APP_BEFORE: {}}
ROBOT_VERSION = {ROBOT_NOW: compat.ROBOT_CURRENT, ROBOT_BEFORE: compat.ROBOT_PREVIOUS}

# The account the server under test has (`test_shapes.server`).
CONTRACT_EMAIL, CONTRACT_WORD = "contract@example.com", "a-long-password-1"
ITEM_ID = "0f3c2a9e4b6d4e1f8a7b5c3d2e1f0a9b"


@dataclass
class Call:
    method: str
    path: str
    reads: dict[str, tuple[type, str]]       # field path: (type, where the client reads it)
    body: dict[str, Any] | None = None
    signed_in: bool = True
    status: int = 200
    users: tuple[str, ...] = (APP_NOW, APP_BEFORE)
    before: list["Call"] = field(default_factory=list)   # calls that set it up


AUTH = "AuthResponse, ios/SandyApp/Core/Networking/APIClient+Auth.swift"
FEATURES = "FeaturesResponse, ios/SandyApp/Core/Networking/APIClient+Auth.swift"
ITEM = "ListItem, ios/SandyApp/Core/Models/BlockModels.swift"
NODES = "NodeListResponse, ios/SandyApp/Core/Networking/APIClient+Devices.swift"
CHATS = "ConversationListResponse, ios/SandyApp/Core/Networking/APIClient+Chat.swift"
CHAT = "ConversationDetailResponse, ios/SandyApp/Core/Networking/APIClient+Chat.swift"
REPLY = "sendMessage, ios/SandyApp/Core/Networking/APIClient+Chat.swift"

THREE_LINES = [Call("POST", f"/api/conversations/{ITEM_ID}/messages", reads={},
                    body={"role": "user", "text": f"line {i}"}) for i in range(3)]

APP_CALLS = [
    Call("POST", "/api/auth/email/login", signed_in=False,
         body={"email": CONTRACT_EMAIL, "password": CONTRACT_WORD},
         reads={"token": (str, AUTH), "onboarding_done": (bool, AUTH)}),
    Call("GET", "/api/features", reads={"hidden": (list, FEATURES), "on": (list, FEATURES)}),
    Call("GET", "/api/items?list=shopping",
         before=[Call("POST", "/api/items", reads={},
                      body={"id": ITEM_ID, "list": "shopping", "text": "milk"})],
         reads={"items[].id": (str, ITEM), "items[].list": (str, ITEM),
                "items[].text": (str, ITEM), "items[].done": (bool, ITEM)}),
    Call("GET", "/api/nodes", reads={"items": (list, NODES)}),
    Call("GET", "/api/conversations", reads={"items": (list, CHATS)}),
    # A chat's lines: this app asks for a page and reads the number of each line and of the page
    # before; one that names no `limit` (every app from before pages) is sent the whole thread.
    Call("GET", f"/api/conversations/{ITEM_ID}?limit=2", before=THREE_LINES,
         reads={"next": (int, CHAT), "messages[].seq": (int, CHAT),
                "messages[].role": (str, CHAT), "messages[].text": (str, CHAT)}),
    Call("GET", f"/api/conversations/{ITEM_ID}", before=THREE_LINES,
         reads={"messages[].role": (str, CHAT), "messages[].text": (str, CHAT)}),
    Call("POST", "/api/agent", body={"message": "hello", "client_msg_id": ITEM_ID},
         reads={"reply": (str, REPLY)}),
]

# The chat stream: each event the app reads (`sendMessageStreaming`, APIClient+Chat.swift).
STREAM = "sendMessageStreaming, ios/SandyApp/Core/Networking/APIClient+Chat.swift"
STREAM_DONE = {"done": (bool, STREAM), "reply": (str, STREAM)}

# The voice socket's answer to the app's hello (`GeminiLiveManager.handleText`).
VOICE_APP = {"type": (str, "GeminiLiveManager.handleText, ios/SandyApp/Services"),
             "duplex": (bool, "GeminiLiveManager.handleText, ios/SandyApp/Services")}

# The robot: its signed hello's answer, what a command looks like, and its update.
LINK = "sandy_link.c on_ws_text, firmware/brain-core/main"
VOICE_ROBOT = {"type": (str, "sandy_voice_frames.c on_ws_text, firmware/brain-core/main")}
COMMAND = {"type": (str, LINK), "id": (int, LINK), "ch": (str, LINK), "v": (str, LINK)}
BEAT_BACK = {"type": (str, LINK)}
OTA = "sandy_ota.c, firmware/brain-core/main"
MANIFEST = {"version": (str, OTA), "size": (int, OTA), "sha256": (str, OTA),
            "signature": (str, OTA), "url": (str, OTA)}
# What `info` carries that the server keeps on the robot's row, read back by the app.
INFO_KEPT = {"firmware_version": (str, "NodeListResponse.Row, APIClient+Devices.swift")}
