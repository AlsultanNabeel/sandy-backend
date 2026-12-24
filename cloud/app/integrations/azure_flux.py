"""Azure FLUX.2-pro adapter — توليد وتعديل الصور عبر Azure AI Services."""

from __future__ import annotations

import base64
import json
import logging
import os
import time
from typing import Optional

import requests

from app.features import trace_store
from app.utils import http_read

logger = logging.getLogger(__name__)

_TIMEOUT_S = 60.0


class FluxTimedOut(Exception):
    """FLUX did not answer in time. It may still be drawing, and billing: the caller must
    not start a second provider on top (two minutes is past the worker's limit)."""


def _azure_config():
    return {
        "endpoint": os.getenv("AZURE_FLUX_ENDPOINT", "https://sandy-ai-azure.services.ai.azure.com").rstrip("/"),
        "api_key": os.getenv("AZURE_OPENAI_API_KEY", "").strip(),  # reuses the OpenAI key
        "deployment": os.getenv("AZURE_FLUX_DEPLOYMENT", "sandy-flux").strip(),
        "api_version": "preview",
    }


def _parse_size(size: str):
    try:
        w, h = map(int, size.split("x"))
        return w, h
    except (ValueError, AttributeError):
        return 1024, 1024


def _flux_request(prompt: str, size: str, what: str, image: Optional[bytes] = None,
                  timeout: float = _TIMEOUT_S) -> Optional[bytes]:
    config = _azure_config()
    if not config["api_key"]:
        logger.error("[azure_flux] Missing AZURE_OPENAI_API_KEY")
        return None

    w, h = _parse_size(size)
    url = f"{config['endpoint']}/providers/blackforestlabs/v1/flux-2-pro?api-version={config['api_version']}"
    headers = {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json",
    }
    fee = "flux_image" if image is None else "flux_edit"
    payload = {"prompt": prompt}
    if image is not None:
        payload["image"] = base64.b64encode(image).decode("utf-8")
    payload.update({"width": w, "height": h, "n": 1, "model": config["deployment"]})

    try:
        t0 = time.perf_counter()
        resp = http_read.call("POST", url, within=timeout, headers=headers, json=payload)
        elapsed_ms = (time.perf_counter() - t0) * 1000

        if resp.status_code != 200:
            # The status only: the answer's text can quote his prompt.
            logger.error("[azure_flux] HTTP %s", resp.status_code)
            return None

        b64_image = resp.json().get("data", [{}])[0].get("b64_json", "")
        if not b64_image:
            logger.error("[azure_flux] No b64_json in response")
            return None

        image_bytes = base64.b64decode(b64_image)
        logger.info(f"[azure_flux] {what} {len(image_bytes)} bytes in {elapsed_ms:.0f}ms")
        trace_store.note_fee(fee)
        return image_bytes

    except requests.Timeout as exc:
        logger.error(f"[azure_flux] timed out after {timeout:.0f}s")
        trace_store.note_fee(fee)   # still drawing there, and billed
        raise FluxTimedOut(what) from exc
    except requests.RequestException as exc:
        logger.error(f"[azure_flux] Request failed: {exc}")
        return None
    except (json.JSONDecodeError, KeyError, ValueError) as exc:
        logger.error(f"[azure_flux] Parse error: {exc}")
        return None


def generate_image_azure(prompt: str, *, size: str = "1024x1024",
                         timeout: float = _TIMEOUT_S) -> Optional[bytes]:
    """Text-to-image; image bytes or None. Raises FluxTimedOut."""
    return _flux_request(prompt, size, "Generated", timeout=timeout)


def edit_image_azure(prompt: str, original_image: bytes, *, size: str = "1024x1024",
                     timeout: float = _TIMEOUT_S) -> Optional[bytes]:
    """Image-to-image; edited bytes or None. Raises FluxTimedOut."""
    return _flux_request(prompt, size, "Edited image:", image=original_image, timeout=timeout)
