"""What a call carries from one connection to Gemini to the next: its threads, the turn under way,
the tools still running, and the answers no connection has told her yet."""

from __future__ import annotations

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from app.api.voice_ws.memory import get_voice_identity
from app.features import trace_store


class _Carried:
    """What a call keeps when its Gemini connection is opened again (a drop, a GoAway): his
    request not yet answered and what was done for it, the tool rounds still running, and the
    threads they use. Made by the call and closed as it ends (`_live_session`)."""

    def __init__(self) -> None:
        # One thread for everything written to the device: strict FIFO, never starved.
        self.tx = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice-tx")
        # الأدوات بمجمعها (ممكن كذا أداة بنفس الدور، بالتوازي) عشان ما تأخّر الصوت.
        self.tools = ThreadPoolExecutor(max_workers=4, thread_name_prefix="voice-tool")
        # His words of the turn not yet answered (`_handle`, at each of the live model's turns).
        self.heard: List[str] = []
        # The tools that worked since she last answered: what she may say she did (`honesty`).
        self.worked: List[str] = []
        # The device switches of this request, by call (`_SWITCH_ONCE`), until she answers it.
        self.switched: Dict[str, "asyncio.Future[Dict[str, Any]]"] = {}
        # What the call read so far, pages and his data: its model keeps them all till it ends.
        self.browsed: Dict[str, Any] = {}
        # Tool rounds running beside the relay.
        self.rounds: set = set()
        # (tool, what it answered) that a lost connection never took, and the bridge now up that
        # tells her (`_ToolRounds.tell_undelivered`).
        self.undelivered: List["tuple[str, str]"] = []
        self.on_undelivered: Optional[Any] = None
        self.new_turn()

    def new_turn(self) -> None:
        """The next turn: its id, under which its writes are kept for «تراجعي»
        (`blocks.changes`), and its trace (`trace_store`: tokens, tools, words)."""
        self.turn_id = uuid.uuid4().hex
        self.trace = trace_store.Trace(get_voice_identity(), "voice", thread_id="voice",
                                       turn_id=self.turn_id)

    def finish_trace(self, request: str, reply: str) -> None:
        """Write the turn's trace, if it holds anything, and open the next turn's."""
        done = self.trace
        if request or reply or done.model_calls or done.tools:
            asyncio.get_running_loop().run_in_executor(None, lambda: done.finish(
                request=request, reply=reply, routed_by="voice"))
        self.new_turn()

    def close(self) -> None:
        # A turn she never answered (the call ended after its tool) is still kept.
        self.finish_trace(" ".join(self.heard), "")
        for task in list(self.rounds):
            task.cancel()
        self.tx.shutdown(wait=False)
        self.tools.shutdown(wait=False)
