"""The worker is stopping: one event every long-lived socket watches.

A deploy or a daily restart sends SIGTERM, and Heroku kills what is still open 30 seconds later.
The radio and control sockets see `STOPPING` within a second, tell the robot ``restart`` and
close, so it opens a new one at once instead of finding out by silence.
"""

from __future__ import annotations

import os
import signal
import threading

STOPPING = threading.Event()


def watch_signals() -> None:
    """The worker's stop signals set `STOPPING` first, then do what they did. On the main
    thread only, where signals are handled."""
    if threading.current_thread() is not threading.main_thread():
        return
    STOPPING.clear()

    def ending(before):
        def handler(signum, frame):
            STOPPING.set()
            if callable(before):
                before(signum, frame)
            elif before == signal.SIG_DFL:
                signal.signal(signum, signal.SIG_DFL)
                os.kill(os.getpid(), signum)
        return handler
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGQUIT):
        signal.signal(sig, ending(signal.getsignal(sig)))
