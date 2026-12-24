"""The setup page (F2-03, F2-04, F2-05), and small repairs of her screen and neck (F2-07 to
F2-09). These read the source, since the board cannot run here."""
from __future__ import annotations

from pathlib import Path

from firmware_source import face_source
from test_firmware_ota_trial import _block

MAIN = Path(__file__).resolve().parent.parent / "firmware/brain-core/main"


def _src(name):
    return (MAIN / name).read_text(encoding="utf-8")


def test_the_setup_page_stays_up_while_a_network_is_tried():
    src = _src("sandy_provision.c")
    task = _block(src, "static void provision_task(")
    assert task.index("s_testing") < task.index("wifi_sandy_is_connected()")
    post = _block(src, "static esp_err_t provision_post(")
    on, switch = post.index("atomic_store(&s_testing, true)"), post.index("wifi_sandy_switch(")
    said, off = post.index("atomic_store(&s_said_until"), post.index("atomic_store(&s_testing, false)")
    assert on < switch < said < off
    assert "show_setup_code()" in task, "the code never came back after a network that failed"


def test_connected_again_is_not_a_word_from_the_server():
    task = _block(_src("sandy_provision.c"), "static void provision_task(")
    assert "seen && now - seen < PROVISION_PROBE_MS" in task


def test_the_page_answers_only_her_own_setup_network():
    src = _src("sandy_provision.c")
    for name in ("static esp_err_t root_get(", "static esp_err_t provision_post("):
        first = _block(src, name).split(";")[0]
        assert "from_setup_network(req)" in first, name
    check = _block(src, "static bool from_setup_network(")
    assert "getsockname(" in check and "getpeername(" in check


def test_a_busy_network_that_brought_a_word_counts_as_reached():
    switch = _block(_src("sandy_wifi.c"), "wifi_switch_result_t wifi_sandy_switch(")
    assert "r == REACH_BUSY && reach_last_ms() > got_ip + WIFI_OLD_WORDS_MS" in switch


def test_the_focus_ring_is_coloured_only_when_the_phase_changes():
    cb = _block(face_source(), "void focus_timer_cb(")
    changed = _block(cb, "if (phase != shown_phase)")
    assert "arc_color" in changed and "text_color" in changed
    assert "arc_color" not in cb.replace(changed, "")


def test_what_is_put_up_after_a_dismiss_is_shown():
    src = _src("sandy_screen.c")
    for name in ("void screen_show_text(", "void screen_show_qr("):
        assert "s_want_dismiss =" in _block(src, name), name


def test_a_gesture_that_takes_over_comes_home_to_where_the_first_began():
    task = _block(_src("sandy_servo.c"), "static void _gesture_task(")
    assert "if (home < 0) home = servo_get_angle();" in task
    assert task.index("int home = -1;") < task.index("for (;;)")
