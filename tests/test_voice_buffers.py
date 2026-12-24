"""What a caller can make the server hold: one message, and the audio waiting for Gemini."""
import asyncio

from flask import Flask

from app.api.voice_ws import device_reader, session as sess


def test_a_message_over_64_kb_is_refused_by_the_socket_itself():
    app = Flask(__name__)
    sess.register_voice_ws(app)
    assert app.config["SOCK_SERVER_OPTIONS"]["max_message_size"] == 64 * 1024


class _Burst:
    """A board that sends `n` frames of `size` bytes at once, then hangs up."""

    def __init__(self, n, size):
        self._left = [bytes(size)] * n

    def receive(self, timeout=None):
        if self._left:
            return self._left.pop()
        raise ConnectionError("closed")


def _buffered(n, size):
    async def main():
        reader = device_reader._DeviceReader(_Burst(n, size)).start()
        while not reader.finished:
            await asyncio.sleep(0.01)
        held = reader._bytes
        reader.stop()
        return held, reader.dropped
    return asyncio.run(main())


def test_the_reader_holds_eight_seconds_of_audio_whatever_the_frame_size():
    """It used to count 400 frames: 51 s of the board's 128 ms frames, 16 s of the app's."""
    eight_s = 8 * 16000 * 2
    for size in (4096, 1280):          # the board's frame, the app's
        held, dropped = _buffered(200, size)
        assert held <= eight_s
        assert held > eight_s - size, "dropped more than it had to"
        assert dropped == 200 - held // size
