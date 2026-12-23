"""What the route files share."""
from __future__ import annotations

import functools
from datetime import datetime
from typing import Any, Callable

from flask import jsonify

from app.api.auth_handlers import require_tenant
from app.brain.when import aware_utc


def switched(offered: Callable[[str], bool]) -> Callable:
    """A route that runs in the caller's tenant, and is not there (404) for an account
    ``offered`` says no to."""
    def wrap(view):
        @functools.wraps(view)
        def wrapped(*args, claims, **kwargs):
            if not offered(claims["user_id"]):
                return jsonify({"error": "not_found"}), 404
            return view(*args, claims=claims, **kwargs)
        return require_tenant(wrapped)
    return wrap


def flagged(switch: str) -> Callable:
    """`switched` on one of `SANDY_FLAGS`."""
    from app.utils import flags
    return switched(lambda user_id: flags.on(switch, user_id))


def iso(value: Any) -> str:
    """A row's time as UTC ISO (the store hands back naive UTC), "" for none."""
    return aware_utc(value).isoformat() if isinstance(value, datetime) else ""
