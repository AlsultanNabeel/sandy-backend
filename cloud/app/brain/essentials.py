"""Her turn once this month's allowance is used (`features/allowance`): the light model with the
tools of `allowance.ESSENTIAL`, never silence.

The chat's step is `Step` (`router.for_user`), a call is opened with the same tools and the same
note (`voice.declarations`, `voice_ws/memory`). The fast path, a held yes and the emergency stop
run before any model as always. The light model failing is no reason to leave him without an
answer: the ordinary chain takes over (`model.complete`), with the same few tools.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from openai import OpenAIError

from app.brain import model
from app.brain.model import Reply
from app.errors import ConfigError
from app.features.allowance import ESSENTIAL

logger = logging.getLogger(__name__)

NOTE = ("[رصيده لهالشهر خلص. بتقدري هلّق: الحكي معه، تذكيراته ومواعيده، قوائمه، أجهزته، والطقس. "
        "اللي بيستنى أول الشهر الجاي: البحث، الصور، المتصفح، الخدمات الموصولة، والشغل بالخلفية. إذا طلب إشي منهم "
        "قوليله بجملة لطيفة وقصيرة إنه رصيده لهالشهر خلص وإنه هالإشي بيرجع أول الشهر الجاي (بهالكلمات، كل مرة)، "
        "مش إنك ما بتقدري ترسمي أو تبحثي: بتقدري، بس بعد أول الشهر. وما توعدي فيه ولا تحكي عنه كأنه صار. "
        "ولما يطلب إشي من أجهزته أو قوائمه أو تذكيراته استعملي الأداة فوراً، باسم الجهاز كامل زي ما قاله. ما تجيبي سيرة الرصيد من حالك. إذا كان متضايق أو بلحظة صعبة، اهتمامك "
        "فيه كامل زي دايماً، وولا كلمة عن الرصيد.]")


def kept(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The tools that stay, of the chat's specs or a call's declarations."""
    return [t for t in tools if (t.get("function") or t).get("name") in ESSENTIAL]


class Step:
    """The turn's model step on the light deployment (None: the chat's own), whose tool calls
    are run here, there being no bigger model to hand them to."""

    def __init__(self, model_hint: Optional[str]) -> None:
        self._model_hint = model_hint

    def __call__(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]],
                 on_text: Optional[Callable[[str], None]] = None) -> Optional[Reply]:
        if tools:   # a rewrite of her words (`language_guard`) comes with none, and needs no note
            messages = [*messages[:1], {"role": "system", "content": NOTE}, *messages[1:]]
            tools = kept(tools)
        try:
            return model.primary(messages, tools, on_text, model_hint=self._model_hint)
        except (OpenAIError, RuntimeError, ValueError, ConfigError) as exc:
            logger.warning("[router] the light model failed past the allowance: %s", exc)
            return model.complete(messages, tools, on_text)
