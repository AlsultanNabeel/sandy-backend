"""The device's end of a call: what it sends, read from the first moment and kept in order
(`_DeviceReader`), and a frame sent to it (`_send_json`)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Optional


class _DeviceReader:
    """Drain the device socket from the moment the session starts.

    Opening Live takes seconds; unread frames would block the robot's writes and it
    would hang up. The buffer is bounded in bytes (frames are 40 ms from the app and
    128 ms from the board, so a frame count meant nothing) and drops the oldest frames
    when full.
    """

    # Eight seconds of 16 kHz 16-bit mono.
    _MAX_BYTES = 8 * 16000 * 2

    # Each blocking read waits at most this long, so a stopped reader exits
    # promptly: a parked executor thread stalls asyncio.run() shutdown and holds
    # one of gunicorn's 16 threads.
    _POLL_S = 0.25

    # Returned on close, so a real close isn't confused with a quiet poll.
    _CLOSED = object()

    def __init__(self, ws, max_bytes: int = _MAX_BYTES):
        self._ws = ws
        self._q: asyncio.Queue = asyncio.Queue()
        self._max_bytes = max_bytes
        self._bytes = 0
        self._task: Optional[asyncio.Task] = None
        self._stop = False
        # True once the device's socket is gone ("robot hung up" vs "Gemini did").
        self.finished = False
        # Own single-thread pool: asyncio.run() only waits on the default executor,
        # and outbound audio shouldn't queue behind parked readers.
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice-rx")
        self.dropped = 0
        # When the robot last said someone talked over her (its own voice detector), and
        # who is told at once (the relay, which stops her reply there).
        self.barged_at: Optional[float] = None
        self.on_barge: Optional[Callable[[], None]] = None
        self.on_talk_over: Optional[Callable[[], None]] = None
        # When the device last said he is done listening ({"type":"listen_end","by":…}): the
        # robot's wake word or the app's button.
        self.listen_end_at: Optional[float] = None
        self.listen_end_by = ""

    def start(self) -> "_DeviceReader":
        self._task = asyncio.create_task(self._run())
        return self

    def _receive_once(self):
        """One bounded blocking read. `_CLOSED` when the socket is finished."""
        try:
            return self._ws.receive(timeout=self._POLL_S)
        except Exception:      # ConnectionClosed, or the socket died under us
            return self._CLOSED

    async def _run(self) -> None:
        loop = asyncio.get_event_loop()
        while not self._stop:
            try:
                chunk = await loop.run_in_executor(self._pool, self._receive_once)
            except Exception:  # noqa: BLE001 — pool shut down under us; we are done
                break
            if chunk is self._CLOSED:
                break
            if chunk is None:
                continue       # quiet quarter second — the device is just silent
            if isinstance(chunk, str):
                if "barge_in" in chunk:
                    # The robot heard someone talk over her and already silenced her.
                    self.barged_at = time.monotonic()
                    if self.on_barge is not None:
                        self.on_barge()
                elif "listen_end" in chunk:
                    self.listen_end_by = "wake" if '"wake"' in chunk else "button"
                    self.listen_end_at = time.monotonic()
                continue
            if not isinstance(chunk, (bytes, bytearray)):
                continue
            data = bytes(chunk)
            while self._bytes + len(data) > self._max_bytes and not self._q.empty():
                self._bytes -= len(self._q.get_nowait() or b"")
                self.dropped += 1
            self._q.put_nowait(data)
            self._bytes += len(data)
        self.finished = True
        # Wake whoever is waiting so the bridge ends instead of hanging.
        self._q.put_nowait(None)

    def pending(self) -> int:
        """Frames waiting to be read: empty means live, anything else is stored speech."""
        return self._q.qsize()

    async def frames(self):
        """Yield PCM frames, oldest buffered first, until the device goes away.

        Every frame is whole 16-bit samples: a socket message can end mid-sample (an odd
        length), and decoding that one crashed the call. The stray byte waits for the next.
        """
        carry = b""
        while True:
            chunk = await self._q.get()
            if chunk is None:
                return
            self._bytes -= len(chunk)
            chunk = carry + chunk
            cut = len(chunk) - len(chunk) % 2
            chunk, carry = chunk[:cut], chunk[cut:]
            if chunk:
                yield chunk

    def stop(self) -> None:
        self._stop = True
        if self._task:
            self._task.cancel()
        # wait=False: the reader notices `_stop` within _POLL_S and exits by itself.
        self._pool.shutdown(wait=False)


def _send_json(ws, payload: Dict[str, Any]) -> None:
    try:
        ws.send(json.dumps(payload, ensure_ascii=False))
    except Exception:
        logging.getLogger(__name__).debug("ignoring non-critical error", exc_info=True)
