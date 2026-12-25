"""When the distance sensor's readings mean somebody came near (`sandy_range_rules.c`), compiled
with this machine's compiler and run; and that a board without the sensor stays as it was."""
from __future__ import annotations

import ctypes
import re
import shutil
import subprocess
from pathlib import Path

import pytest

MAIN = Path(__file__).resolve().parent.parent / "firmware/brain-core/main"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
EVERY_MS = 150

GLUE = r"""
#include "sandy_range_rules.h"
static range_state_t s;
void again(void) { s = (range_state_t){0}; }
int look(int cm, long long now) { return range_came_near(&s, cm, now); }
int cm(long long us) { return range_cm(us); }
"""


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("range")
    (d / "glue.c").write_text(GLUE)
    subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                    f"-I{MAIN / 'include'}", str(d / "glue.c"), str(MAIN / "sandy_range_rules.c"),
                    "-o", str(d / "range.so")], check=True)
    return ctypes.CDLL(str(d / "range.so"))


@pytest.fixture()
def room(lib):
    """Feeds readings one look apart; says how many times somebody came near."""
    lib.again()
    clock = [0]

    def see(*readings):
        came = 0
        for r in readings:
            clock[0] += EVERY_MS
            came += lib.look(r, ctypes.c_longlong(clock[0]))
        return came
    see.wait = lambda ms: clock.__setitem__(0, clock[0] + ms)
    return see


def test_an_echo_is_read_as_centimetres_and_nonsense_as_nobody(lib):
    assert lib.cm(ctypes.c_longlong(58 * 50)) == 50
    for us in (0, 60, 38000, 200000, 58 * 401):   # a glitch, nothing in reach, a copy's long pulse
        assert lib.cm(ctypes.c_longlong(us)) == 0


def test_somebody_coming_near_counts_once_however_long_he_stays(room):
    assert room(0, 200, 90) == 0
    assert room(60, 60) == 0          # not yet sure
    assert room(60) == 1
    assert room(*[55] * 500) == 0


def test_one_wrong_echo_is_not_somebody(room):
    assert room(0, 40, 0, 40, 40, 0, 40) == 0


def test_a_moment_turned_away_or_a_step_back_is_not_leaving(room):
    assert room(60, 60, 60) == 1
    assert room(*[0] * 14, 60, *[90] * 40, 60, 60, 60) == 0


def test_he_is_greeted_again_only_after_really_being_gone(room):
    assert room(60, 60, 60) == 1
    room(*[0] * 15)                   # gone
    assert room(60, 60, 60) == 0      # back in half a second: the same visit
    room(*[0] * 15)
    room.wait(31000)
    assert room(60, 60, 60) == 1


def test_a_board_without_the_sensor_declares_and_does_nothing_new():
    commands = (MAIN / "sandy_commands.c").read_text(encoding="utf-8")
    outputs = commands[commands.index("OUTPUTS_JSON ="):commands.index('"]";')]
    assert "near" not in outputs                       # never in the fixed list
    assert re.search(r"if \(range_fitted\(\)\) \{", commands)
    source = (MAIN / "sandy_range.c").read_text(encoding="utf-8")
    init = source[source.index("esp_err_t range_init"):]
    # No answer: the pins are given back and no task starts.
    gone = init[init.index("if (!answered)"):init.index("nvs_handle_t")]
    assert "return ESP_OK;" in gone and "gpio_reset_pin(PIN_RANGE_TRIG)" in gone
    assert init.index("if (!answered)") < init.index("xTaskCreate")


def test_it_is_off_until_he_turns_it_on():
    source = (MAIN / "sandy_range.c").read_text(encoding="utf-8")
    assert re.search(r"atomic_bool\s+s_on;", source)
    assert re.search(r"int32_t on = 0;", source)          # what an unset NVS key leaves


def test_it_makes_no_sound_and_opens_no_microphone():
    source = (MAIN / "sandy_range.c").read_text(encoding="utf-8")
    assert not re.search(r"\b(buzzer|spk|voice|mic|servo)_", source)


def test_the_app_draws_its_switch_and_shows_how_it_stands():
    from app.features import node_provision, node_store
    assert node_provision.PART_CATALOGUE["near"]["control_type"] == "switch"
    kept = node_store._clean_telemetry({"near_on": True})
    assert node_provision.board_states(kept) == {"near": "on"}
    assert node_provision.board_states({"near_on": False}) == {"near": "off"}
    assert "near" not in node_provision.board_states({})
