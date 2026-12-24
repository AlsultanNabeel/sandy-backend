"""A weak connection on this computer, for the tests: a local server that answers slowly, cuts
the line, never answers or fails once, so a caller can be held to a clear end on each.

    with weak_server() as base:
        base + "/trickle"   headers at once, then one byte every 0.3 s, forever
        base + "/stall"     takes the request and never answers
        base + "/cut"       closes the line half way through the answer
        base + "/flaky"     the first request is cut, the next ones are answered
        base + "/ok"        answers at once (``{"ok": true}``)
"""

from __future__ import annotations

import http.server
import json
import socket
import threading
import time
from contextlib import contextmanager

OK_BODY = json.dumps({"ok": True}).encode()


@contextmanager
def weak_server():
    over = threading.Event()
    asked: dict[str, int] = {}

    class Weak(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _answer(self):
            path = "/" + self.path.split("?")[0].strip("/").split("/")[0]
            asked[path] = asked.get(path, 0) + 1
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            try:
                if path == "/stall":
                    over.wait(60)
                    return
                if path == "/cut" or (path == "/flaky" and asked[path] == 1):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    self.wfile.write(b'{"ok": tr')
                    self.wfile.flush()
                    # Shut, not only closed: the handler's own files still hold the socket.
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.close_connection = True
                    return
                if path == "/trickle":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "100000")
                    self.end_headers()
                    while not over.is_set():
                        self.wfile.write(b" ")
                        self.wfile.flush()
                        time.sleep(0.3)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(OK_BODY)))
                self.end_headers()
                self.wfile.write(OK_BODY)
            except OSError:
                pass

        do_GET = do_POST = _answer

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Weak)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        over.set()
        server.shutdown()
        server.server_close()


class Hung(Exception):
    """The call was still waiting when the test stopped looking."""


def timed(fn, *args, cap: float = 10.0, **kwargs):
    """``(what fn returned or the exception it raised, seconds it took)``. A call still going
    after ``cap`` seconds is left behind and comes back as `Hung`, so a test fails, never hangs."""
    got: list = []

    def run():
        try:
            got.append(fn(*args, **kwargs))
        except Exception as exc:  # noqa: BLE001  the test looks at which
            got.append(exc)
    began = time.monotonic()
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(cap)
    return (got[0] if got else Hung()), time.monotonic() - began
