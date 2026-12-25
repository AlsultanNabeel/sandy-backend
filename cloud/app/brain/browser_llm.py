"""The model browser-use drives a fill with: ours, through `background.call("browser_step")`.

browser-use would call its provider itself; here every step goes through the one door every model
call outside a reply goes through (traced and priced on his account, under any cap set there),
on the deployment `SANDY_BACKGROUND_MODELS` names for «browser_step» (the chat's by default). A
step it asks as a structured answer is asked as a JSON schema and read back as its own model
(`driver/llm.py`, which holds no key and asks `answer`, here or over a machine's socket).
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from driver.llm import AskedLLM

# A step's answer: its thinking, memory, next goal and up to five actions as JSON. Cut short it is
# no JSON at all, and three such steps end the fill (`browser_agent.AGENT_LIMITS`), so the cap is
# well above what a step writes.
MAX_TOKENS = 4000
# One step's call, cut before the fill's own watch on the step (`browser_agent.STEP_S`) gives up.
CALL_S = 25


async def answer(user_id: str, messages: List[Dict[str, Any]], response_format: Optional[Dict[str, Any]]) -> str:
    """One step's text from our model."""
    from app.brain import background
    # In a copy of this context: the trace and the tenant go with it.
    said = await asyncio.to_thread(
        background.call, "browser_step", messages, priority=background.DIRECT, user_id=user_id,
        max_tokens=MAX_TOKENS, temperature=0, response_format=response_format, budget=CALL_S)
    return said.choices[0].message.content or ""


class SandyLLM(AskedLLM):
    """browser-use's model in this process: each step is `answer`ed on his account."""

    def __init__(self, user_id: str):
        async def ask(messages, response_format):
            return await answer(user_id, messages, response_format)
        super().__init__(ask)
