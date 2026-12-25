"""Exa search client behind a circuit breaker."""

import logging
from typing import Any, Dict, List


from app.features import trace_store
from app.utils import http_read
from app.utils.circuit_breaker import CircuitBreaker

logger = logging.getLogger(__name__)

URL = "https://api.exa.ai/search"
_cb = CircuitBreaker(name="exa", failure_threshold=5, recovery_timeout=60.0)


def _do_search(
    query: str, exa_api_key: str, num_results: int, timeout: int
) -> List[Dict[str, Any]]:
    headers = {"x-api-key": exa_api_key, "Content-Type": "application/json"}
    payload = {
        "query": query,
        "numResults": num_results,
        "type": "auto",
        "contents": {"text": True},
    }
    response = http_read.call("POST", URL, within=timeout, headers=headers, json=payload)
    response.raise_for_status()
    trace_store.note_fee("exa_search")
    data = response.json()
    results = []
    for item in data.get("results", []):
        results.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "text": str(item.get("text") or "").strip(),
            }
        )
    return results


def search_exa(
    query: str,
    exa_api_key: str,
    num_results: int = 10,
    timeout: int = 15,
) -> List[Dict[str, Any]]:
    """What the search found. Raises when it could not run (the provider failed, the circuit is
    open): never an empty list then, which would read as «nothing found»."""
    results = _cb.call(_do_search, query, exa_api_key, num_results, timeout)
    logger.info("[Exa] found %d results", len(results))
    return results
