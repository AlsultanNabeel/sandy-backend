"""The browser's own machine on this one: the server's two sockets on a real port, and `python -m driver`
started where Heroku would start it, a process of its own given only what Heroku would give it."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

from flask import Flask
from werkzeug.serving import make_server

from app.api.driver_ws import register_driver_ws
from app.integrations import driver_link, heroku_dynos

CLOUD = Path(__file__).resolve().parents[1] / "cloud"


class Machines:
    """Isolation switched on, its machines started here; ``env`` is put among a machine's settings."""

    def __init__(self, monkeypatch, env=None):
        app = Flask(__name__)
        register_driver_ws(app)
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        self._server = make_server("127.0.0.1", 0, app, threaded=True)
        self.address = f"ws://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.started, self.processes, self._env = [], [], env or {}
        for name, value in (("APP", "sandy-browser"), ("KEY", "the-key-that-starts-it")):
            monkeypatch.setattr(driver_link.config, f"SANDY_BROWSER_DRIVER_{name}", value)
        monkeypatch.setattr(driver_link.config, "SANDY_PUBLIC_URL", "https://sandy.example")
        monkeypatch.setattr(heroku_dynos, "start", self._start)

    def _start(self, command, env, seconds):
        self.started.append((command, env, seconds))
        here = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"), **env, **self._env,
                driver_link.SERVER_VAR: self.address}
        self.processes.append(subprocess.Popen([sys.executable, "-m", "driver"], cwd=CLOUD, env=here,
                                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT))

    def close(self) -> None:
        self._server.shutdown()
        for process in self.processes:
            process.kill()
            process.communicate()
