"""One machine started on Heroku for one job (`POST /apps/{app}/dynos`), and gone when its program
ends or its time is up, whichever is first; it is paid for by the second.

It is started on an app of its own (`SANDY_BROWSER_DRIVER_APP`), whose settings hold nothing: it is
given ``env`` alone. `SANDY_BROWSER_DRIVER_KEY` starts it and stays on the server.
"""

from __future__ import annotations

from typing import Dict

import requests

from app import config
from app.utils import http_read

API = "https://api.heroku.com"
TIMEOUT_S = 20
SIZE = "basic"


class DynoError(RuntimeError):
    """Heroku did not start the machine."""


def start(command: str, env: Dict[str, str], seconds: int) -> None:
    """``command`` begun on a machine of its own, stopped by Heroku after ``seconds`` at most."""
    try:
        resp = http_read.call(
            "POST", f"{API}/apps/{config.SANDY_BROWSER_DRIVER_APP}/dynos", within=TIMEOUT_S,
            json={"command": command, "env": env, "size": SIZE, "time_to_live": int(seconds), "attach": False},
            headers={"Accept": "application/vnd.heroku+json; version=3",
                     "Authorization": f"Bearer {config.SANDY_BROWSER_DRIVER_KEY}"})
    except requests.RequestException as exc:
        raise DynoError(f"Heroku did not answer: {type(exc).__name__}") from exc
    if not resp.ok:
        raise DynoError(f"Heroku answered {resp.status_code}")
