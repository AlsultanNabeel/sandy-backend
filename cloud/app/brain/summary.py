"""A summary as text for the app: the `summarize` tool's rows, one model call, no tools."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from app.brain.persona import build_effective_persona, dialect_line
from app.brain import model, tools_recall
from app.brain.ctx import TurnCtx
from app.features import trace_store
from app.utils.user_profiles import address_instruction
from app.brain import lang

logger = logging.getLogger(__name__)

def summarize_text(user_id: str, period: str, focus: str = "", *,
                   deadline: Optional[float] = None) -> Dict[str, Any]:
    """{"ok", "text", "count"}; ``ok`` False with ``error`` when the period is bad or the model
    failed. ``deadline`` (`time.monotonic`) bounds the model's chain, as `model.complete` says."""
    result = tools_recall.summarize({"period": period, "focus": focus},
                                    TurnCtx(user_id=user_id, source="app"))
    if not result.get("ok"):
        return {"ok": False, "error": result.get("error", "bad_period")}
    if not result["rows"]:
        return {"ok": True, "text": lang.say("summary_empty"), "count": 0}
    from app.features.rules_store import rules_block
    system = "\n\n".join(p for p in (build_effective_persona(user_id or None),
                                     address_instruction(), rules_block(user_id),
                                     result["instruction"], dialect_line(user_id)) if p)
    rows = json.dumps({k: result[k] for k in ("period", "from", "to", "rows", "spending", "left_out") if k in result},
                      ensure_ascii=False, default=str)
    with trace_store.background(user_id, "summary"):
        reply = model.complete(
            [{"role": "system", "content": system}, {"role": "user", "content": rows}], [],
            deadline=deadline)
    if reply is None or not reply.text:
        logger.warning("[brain] summary: no text from the model")
        return {"ok": False, "error": "model_failed"}
    return {"ok": True, "text": reply.text, "count": result["count"]}
