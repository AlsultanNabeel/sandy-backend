"""Azure OpenAI image fallback: DALL-E 3 generate, gpt-image-1 edit.

Deployments: AZURE_OPENAI_IMAGE_DEPLOYMENT, AZURE_OPENAI_IMAGE_EDIT_DEPLOYMENT (falls back to the first).
"""

from __future__ import annotations

import base64
import functools
import io
import logging
import os
from typing import Optional

import requests

from app.config import AZURE_OPENAI_API_VERSION
from app.features import trace_store
from app.utils import http_read

logger = logging.getLogger(__name__)

_IMAGE_TIMEOUT_S = 60.0


def _client():
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT", "").strip()
    api_key = os.getenv("AZURE_OPENAI_API_KEY", "").strip()
    if not endpoint or not api_key:
        return None
    return _cached_client(endpoint, api_key, AZURE_OPENAI_API_VERSION)


@functools.lru_cache(maxsize=2)
def _cached_client(endpoint: str, api_key: str, api_version: str):
    try:
        from openai import AzureOpenAI
        return AzureOpenAI(
            api_key=api_key,
            api_version=api_version,
            azure_endpoint=endpoint,
            max_retries=0,  # image calls are already slow
            timeout=_IMAGE_TIMEOUT_S, http_client=http_read.sdk_http())
    except Exception as e:
        logger.warning("[azure_image] AzureOpenAI client init failed: %s", e)
        return None


def _decode_image_response(response, timeout: float) -> Optional[bytes]:
    try:
        item = response.data[0]
    except (AttributeError, IndexError):
        return None
    b64 = getattr(item, "b64_json", None)
    if b64:
        try:
            return base64.b64decode(b64)
        except Exception as e:
            logger.debug("[azure_image] base64 decode failed: %s", e)
            return None
    url = getattr(item, "url", None)
    if url:
        try:
            r = http_read.call("GET", url, within=timeout)
            return r.content if r.status_code == 200 else None
        except requests.RequestException:
            return None
    return None


def generate_image_with_azure_dalle(prompt: str, *, size: str = "1024x1024",
                                   timeout: float = _IMAGE_TIMEOUT_S) -> Optional[bytes]:
    if not prompt:
        return None
    deployment = os.getenv("AZURE_OPENAI_IMAGE_DEPLOYMENT", "").strip()
    if not deployment:
        logger.warning("[azure_image] AZURE_OPENAI_IMAGE_DEPLOYMENT missing")
        return None
    client = _client()
    if client is None:
        return None
    try:
        resp = client.images.generate(
            model=deployment,
            prompt=prompt,
            size=size,
            n=1,
            timeout=timeout,
        )
    except Exception as e:
        logger.warning("[azure_image] DALL-E generate failed: %s", e)
        return None
    trace_store.note_fee("openai_image")
    return _decode_image_response(resp, timeout)


def edit_image_with_azure_gptimg(image_bytes: bytes, prompt: str, *, size: str = "1024x1024",
                                 timeout: float = _IMAGE_TIMEOUT_S) -> Optional[bytes]:
    if not image_bytes or not prompt:
        return None
    deployment = (
        os.getenv("AZURE_OPENAI_IMAGE_EDIT_DEPLOYMENT", "").strip()
        or os.getenv("AZURE_OPENAI_IMAGE_DEPLOYMENT", "").strip()
    )
    if not deployment:
        logger.warning("[azure_image] AZURE_OPENAI_IMAGE_DEPLOYMENT missing")
        return None
    client = _client()
    if client is None:
        return None
    try:
        buf = io.BytesIO(image_bytes)
        buf.name = "input.png"
        resp = client.images.edit(
            model=deployment,
            image=buf,
            prompt=prompt,
            size=size,
            n=1,
            timeout=timeout,
        )
    except Exception as e:
        logger.warning("[azure_image] gpt-image-1 edit failed: %s", e)
        return None
    trace_store.note_fee("openai_image")
    return _decode_image_response(resp, timeout)
