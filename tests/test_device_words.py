"""What she says a device was told is in his words, never what its board reads."""
import re

import pytest

from app.brain import device_words, lang
from app.features.device_store import command_payload

REMOTE = {"control_type": "ir", "meta": {"buttons": {"طفي": "NEC:0x77"}}}
AC = {"control_type": "enum", "meta": {"values": ["cool", "heat", "سريع"]}}


@pytest.mark.parametrize("device, value, said", [
    (REMOTE, "طفي", "ضغطت «طفي» على الجهاز"),
    ({"control_type": "text"}, "مساء الخير", "كتبت على الجهاز: مساء الخير"),
    ({"control_type": "text"}, "clear", "مسحت اللي على الجهاز"),
    (AC, "cool", "ضبطت الجهاز: تبريد"), (AC, "سريع", "ضبطت الجهاز: سريع"),
    ({"control_type": "cover"}, "stop", "وقّفت الجهاز"),
    ({"control_type": "dimmer"}, "40", "ضبطت الجهاز على ٤٠"),
    ({"control_type": "switch"}, "off", "طفّيت الجهاز")])
def test_done_and_to_do_hold_no_code(device, value, said):
    with lang.using("ar"):
        res = command_payload(device, value, value)
        assert device_words.done("الجهاز", res) == said
        assert not re.search(r"[A-Za-z0-9]", device_words.to_do("الجهاز", res))


def test_what_it_takes_is_said_in_words():
    with lang.using("ar"):
        for device, bad in ((AC, "x"), ({"control_type": "cover"}, "x"), ({"control_type": "media"}, "x"),
                            ({"control_type": "dimmer"}, "x"), ({"control_type": "text"}, "x" * 400)):
            res = command_payload(device, bad, bad)
            assert not res["ok"] and not re.search(r"[A-Za-z0-9]", device_words.allowed(res["allowed"]))
    assert device_words.state("NEC:0x77") != "NEC:0x77" and device_words.state("text:hi") == "hi"
