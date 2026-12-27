"""Image vision (Azure GPT-4o-mini) and image generation/editing (FLUX, DALL-E fallback)."""

import base64
import logging
import time
from typing import Optional

from app.features import picture_rules
from app.brain.persona import build_effective_persona, dialect_line

logger = logging.getLogger(__name__)


_VISION_CONTEXT = (
    "إنت الآن بتشوفي صورة بعتهالك. علّقي عليها بشخصيتك الطبيعية — "
    "بإيجاز، بعفوية، باستخدام تعابيرك وضحكاتك وإيموجي وكل اللي بتسوّيه عادة في الحوار. "
    "لا تكتبي وصف بصري جاف ولا قائمة بنود؛ احكي زي صاحبة بتشوف وبتعلّق."
)


def _build_sandy_vision_system(user_id: Optional[str] = None) -> str:
    """ساندي الفعلية (تخصيص المستخدم أو الافتراضية + قفل الهوية) + سياق الصورة."""
    return f"{build_effective_persona(user_id).strip()}\n\n{_VISION_CONTEXT}\n\n{dialect_line(user_id)}"


def analyze_image_with_azure(image_bytes: bytes, prompt: str, *,
                             user_id: Optional[str] = None,
                             budget_s: Optional[float] = None) -> Optional[str]:
    """Analyze image bytes via Azure GPT-4o-mini Vision, in Sandy's voice; None when it did
    not work (the caller says so: an error line here was shown, and saved, as the answer).
    ``budget_s`` bounds all its providers together (a route under Heroku's 30 s)."""
    if not image_bytes:
        return None

    try:
        image_b64 = base64.b64encode(image_bytes).decode("utf-8")
        data_url = f"data:image/jpeg;base64,{image_b64}"
        from app.brain import background

        response = background.call("vision", [
            {"role": "system", "content": _build_sandy_vision_system(user_id)},
            {"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]},
        ], priority=background.DIRECT, user_id=user_id, temperature=0.95,
            max_tokens=120, budget=budget_s)
        return (response.choices[0].message.content or "").strip() or None
    except Exception as e:
        logger.warning(f"[Azure Vision] analysis failed: {e}")
        return None


# Under a budget, a fallback with less time than this left is not started: it would only fail.
_MIN_FALLBACK_S = 5.0


def _left(deadline: Optional[float]) -> Optional[float]:
    """Seconds left before ``deadline`` (None: no budget, each provider waits its own time)."""
    return None if deadline is None else deadline - time.monotonic()


def _waits(budget_s: Optional[float]) -> dict:
    return {} if budget_s is None else {"timeout": budget_s}


def generate_image_with_azure(prompt: str, *, size: str = "1024x1024",
                              budget_s: Optional[float] = None) -> Optional[bytes]:
    """Generate an image. Azure FLUX.2-pro first, Azure DALL-E only as fallback. ``budget_s``
    bounds both together (a route under Heroku's 30 s), else each waits its own time.
    Raises `FluxTimedOut` when FLUX gave up still drawing: billed, and no fallback (a second
    provider would pay twice, too late)."""
    if not prompt or picture_rules.refused(prompt):
        return None

    from app.integrations.azure_flux import generate_image_azure
    deadline = None if budget_s is None else time.monotonic() + budget_s
    img = generate_image_azure(prompt, size=size, **_waits(budget_s))
    if img is not None:
        return img

    left = _left(deadline)
    if left is not None and left < _MIN_FALLBACK_S:
        logger.warning("[Image] Azure FLUX generation failed, no time left for a fallback")
        return None
    logger.warning("[Image] Azure FLUX generation failed, falling back to Azure DALL-E")
    from app.integrations.azure_image import generate_image_with_azure_dalle
    img = generate_image_with_azure_dalle(prompt, size=size, **_waits(left))
    if img is None:
        logger.warning("[Image] all image generation methods failed")
    return img


def edit_image_with_azure(image_bytes: bytes, prompt: str, *, size: str = "1024x1024",
                          budget_s: Optional[float] = None) -> Optional[bytes]:
    """Edit an image. Azure FLUX.2-pro (image-to-image), Azure DALL-E fallback; ``budget_s`` and
    `FluxTimedOut` as for `generate_image_with_azure`."""
    if not image_bytes or not prompt or picture_rules.refused(prompt, photo=True):
        return None

    from app.integrations.azure_flux import edit_image_azure
    deadline = None if budget_s is None else time.monotonic() + budget_s
    edited = edit_image_azure(prompt, image_bytes, size=size, **_waits(budget_s))
    if edited is not None:
        return edited

    left = _left(deadline)
    if left is not None and left < _MIN_FALLBACK_S:
        logger.warning("[Image Edit] Azure FLUX edit failed, no time left for a fallback")
        return None
    logger.warning("[Image Edit] Azure FLUX edit failed, falling back to Azure DALL-E")
    from app.integrations.azure_image import edit_image_with_azure_gptimg
    edited = edit_image_with_azure_gptimg(image_bytes, prompt, size=size, **_waits(left))
    if edited is None:
        logger.warning("[Image Edit] all image edit methods failed")
    return edited
