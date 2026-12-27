"""The robot's side of the control link (`firmware/brain-core/main/sandy_link.c`), compiled for
this computer and run against the server's real `control_ws`: the two halves of one contract
meet here. `tests/firmware_host` stands in for ESP-IDF and the rest of her, with a clock twenty
times faster than the wall's."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest
from simple_websocket import ConnectionClosed

from app.api import control_ws
from app.features import device_keys, node_store
from app.integrations import robot_link
from app.utils import stopping
from test_control_link import ROBOT, SHARED, _as, _row, _until, _volume, server  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "tests/firmware_host"
MAIN = ROOT / "firmware/brain-core/main"
CJSON = ROOT / "firmware/brain-core/managed_components/espressif__cjson/cJSON"


@pytest.fixture(scope="session")
def program(tmp_path_factory):
    cc = shutil.which("cc")
    if not cc or not (CJSON / "cJSON.c").exists():
        # In CI both are there (tests.yml fetches cJSON): without them this contract goes unchecked.
        assert not os.getenv("CI"), "CI has no C compiler or no cJSON for the link test"
        pytest.skip("needs a C compiler and the firmware's components (one firmware build)")
    out = tmp_path_factory.mktemp("link")
    # Every ESP-IDF header sandy_link.c and her own headers name is host.h here.
    names = set()
    for src in (MAIN / "sandy_link.c", *(MAIN / "include").glob("*.h")):
        names |= set(re.findall(r'#include "((?:esp_|freertos/|mbedtls/|driver/)[\w/]+\.h)"',
                                src.read_text(encoding="utf-8")))
    for name in names:
        (out / name).parent.mkdir(exist_ok=True)
        (out / name).write_text('#include "host.h"\n')
    subprocess.run([cc, "-std=gnu17", "-Wall", "-o", out / "link", f"-I{out}", f"-I{HOST}",
                    f"-I{MAIN / 'include'}", f"-I{CJSON}", MAIN / "sandy_link.c", HOST / "host.c",
                    CJSON / "cJSON.c", "-lm", "-lpthread"], check=True)
    return out / "link"


class _Socket:
    """One link's TCP end as the server's websocket, signing the hello on the way in."""

    def __init__(self, conn, keys):
        self.conn, self.keys = conn, keys
        self.environ = {"REMOTE_ADDR": "10.0.0.1"}
        self.got: list = []
        self.lock = threading.Lock()
        # A slow line: each frame to the board arrives this many seconds late.
        self.late = 0.0

    def _read(self, n):
        data = b""
        while len(data) < n:
            part = self.conn.recv(n - len(data))
            if not part:
                raise ConnectionClosed(1006, "gone")
            data += part
        return data

    def receive(self, timeout=None):
        self.conn.settimeout(timeout)
        try:
            head = self.conn.recv(1, socket.MSG_PEEK)
        except TimeoutError:
            return None
        except OSError as exc:
            raise ConnectionClosed(1006, "gone") from exc
        if not head:
            raise ConnectionClosed(1006, "gone")
        self.conn.settimeout(5)
        text = self._read(struct.unpack(">I", self._read(4))[0]).decode()
        m = json.loads(text)
        self.got.append(m)
        if m["type"] != "hello":
            return text
        ts = int(time.time() * 1000)
        key = self.keys["own"] if m.get("kv") == 2 else SHARED
        mac = hmac.new(key, f"{m['device_id']}{ts}".encode(), hashlib.sha256).hexdigest()
        return json.dumps({**m, "ts": ts, "hmac": mac})

    def send(self, data):
        raw = data.encode()
        m = json.loads(data)
        if m.get("device_key"):
            self.keys["own"] = bytes.fromhex(m["device_key"])
        if self.late:
            threading.Timer(self.late, self._out, args=(raw, False)).start()
            return
        self._out(raw)

    def _out(self, raw, raising=True):
        with self.lock:
            try:
                self.conn.sendall(struct.pack(">I", len(raw)) + raw)
            except OSError as exc:
                if raising:
                    raise ConnectionClosed(1006, "gone") from exc


class Board:
    def __init__(self, program, *args):
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.links: list = []
        self.keys: dict = {}
        self.up = True
        threading.Thread(target=self._accept, daemon=True).start()
        self.proc = subprocess.Popen([program, str(self.listener.getsockname()[1]), *args],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.lines: list = []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            self.lines.append(line.strip())

    def _accept(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            ws = _Socket(conn, self.keys)
            self.links.append(ws)
            threading.Thread(target=self._serve, args=(ws,), daemon=True).start()

    def _serve(self, ws):
        control_ws._control_stream(ws)
        ws.conn.close()

    def said(self, kind):
        return [m for ws in self.links for m in ws.got if m["type"] == kind]

    def stop(self):
        self.proc.kill()
        self.proc.wait(5)
        self.listener.close()


@pytest.fixture
def board(server, program):  # noqa: F811
    boards = []

    def start(*args):
        boards.append(Board(program, *args))
        return boards[-1]
    yield start
    for b in boards:
        b.stop()


@pytest.fixture
def mine(server):  # noqa: F811
    with _as("u1"):
        assert node_store.pair_node("SANDY-8421")["ok"]
    return server


def test_a_paired_robot_takes_its_key_then_lives_on_one_link(mine, board):
    b = board("ir")
    # The shared key, then at once its own: the server hears it signed with that.
    assert _until(lambda: _row(mine).get("firmware_version"), 10), b.lines
    assert [bool(m.get("kv")) for m in b.said("hello")] == [False, True]
    assert device_keys.get_key(ROBOT)["state"] == "confirmed" and "PATH /robot" in b.lines
    assert _row(mine)["telemetry"]["ssid"] == 'Ho"me'

    assert _until(lambda: _volume()) and _until(lambda: "CMD volume 2 0" in b.lines)
    assert _volume(value="bad").why == "refused"
    assert _until(lambda: _row(mine).get("last_ir") == "9000,4500,560")
    assert _until(lambda: mine["sandy_robot_events"].find_one({"kind": "wake"}))
    # Beats keep it: far past the time a silent link would be dropped, still the same one.
    assert _until(lambda: len(b.said("beat")) >= 5, 10)
    assert len(b.links) == 2
    assert "outputs" in b.said("info")[0] and "outputs" not in b.said("beat")[0]


def test_a_long_command_arrives_whole(mine, board):
    b = board()
    assert _until(lambda: _row(mine).get("firmware_version"), 10)
    links = robot_link.get_robot_link()
    with _as("u1"):
        assert _until(lambda: links.send_service(f"{ROBOT}/screen_img", "0:1:" + "A" * 11000))
    assert _until(lambda: "CMD screen_img 11004 0" in b.lines)


def test_a_robot_nobody_paired_is_limited_and_pairing_opens_it_whole(server, board):  # noqa: F811
    b = board()
    assert _until(lambda: node_store.unpaired_board_present(ROBOT), 10), b.lines
    links = robot_link.get_robot_link()
    assert links.send_service(f"{ROBOT}/pair_code", "123456")
    assert _until(lambda: "CMD pair_code 6 1" in b.lines)
    assert b.said("event") == []
    with _as("u1"):
        assert node_store.pair_node("SANDY-8421")["ok"]
    assert _until(lambda: _row(server).get("firmware_version"), 10), b.lines
    assert _until(lambda: _volume(), 5) and "CMD volume 2 0" in b.lines


def test_it_comes_back_after_a_restart_and_after_a_drop(mine, board, monkeypatch):
    b = board()
    assert _until(lambda: _row(mine).get("firmware_version"), 10)
    before = len(b.links)
    stopping.STOPPING.set()
    assert _until(lambda: robot_link.get_robot_link().get(ROBOT) is None)
    stopping.STOPPING.clear()
    assert _until(lambda: robot_link.get_robot_link().get(ROBOT), 10)
    # It was told, so nothing was lost: no «server lost» for a restart.
    assert not any("server_lost" in line for line in b.lines)
    assert _until(lambda: "EVENT wifi server_back" in b.lines)

    b.links[-1].conn.shutdown(socket.SHUT_RDWR)
    assert _until(lambda: "EVENT wifi server_lost" in b.lines)
    assert _until(lambda: len(b.links) >= before + 2 and _volume(), 10)


def test_a_server_that_stops_answering_is_left(mine, board, monkeypatch):
    b = board()
    assert _until(lambda: _row(mine).get("firmware_version"), 10)
    n = len(b.links)
    monkeypatch.setattr(control_ws, "_handle", lambda link, raw: None)
    assert _until(lambda: len(b.links) > n, 10), "it stayed on a dead link"


def test_a_key_the_server_no_longer_knows_is_dropped(mine, board):
    b = board()
    assert _until(lambda: _row(mine).get("firmware_version"), 10)
    device_keys.revoke_key(ROBOT)
    b.links[-1].conn.shutdown(socket.SHUT_RDWR)
    assert _until(lambda: "KEY -" in b.lines, 10), b.lines
    # Outside its window the shared key is refused: she says so and keeps asking.
    assert _until(lambda: "STATUS 1" in b.lines, 10), b.lines


def test_on_a_slow_line_a_late_answer_is_not_known_and_the_command_goes_once(mine, board):
    """A line slower than the wait for the board's word: the command ends as not known
    (`no_answer`) in time, never as refused or done, and the board does it once."""
    b = board()
    assert _until(lambda: _row(mine).get("firmware_version"), 10)
    b.links[-1].late = robot_link.ACK_WAIT_S + 1
    began = time.monotonic()
    sent = _volume(value="40")
    assert time.monotonic() - began < robot_link.ACK_WAIT_S + 1.5
    assert (sent.ok, sent.why) == (False, "no_answer")
    assert _until(lambda: "CMD volume 2 0" in b.lines, 10), b.lines
    time.sleep(1)
    assert b.lines.count("CMD volume 2 0") == 1, "the command went twice"
