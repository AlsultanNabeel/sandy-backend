"""What went out with a reply beside its words (a file, a picture, a page's button) is remembered with
it: on 27 Dec 2026 she apologised for a file he had already opened, since all she had was her words."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.blocks import tables
from app.brain import loop, past_turns, said_with, stm
from app.utils.user_profiles import active_user_profile_context

SENT = [{"kind": "file", "name": "عروض الشغل.csv"}]


def _turn(message, model, **kw):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA", complete=model, **kw)


def _export(monkeypatch):
    monkeypatch.setattr("app.brain.tools_tables.offered", lambda uid: True)
    with active_user_profile_context(A):
        t = tables.create("عروض الشغل", [{"name": "الزبون"}])
        tables.add_rows(t, [{"الزبون": "خالد"}])
    return _turn("صدّري جدول العروض", ScriptedModel(
        tools_reply(call("table_export", table="عروض الشغل")), text_reply("جهّزتلك الملف، مرفق")))


def test_the_next_turn_knows_the_file_went_out(brain_db, monkeypatch):  # noqa: F811
    assert _export(monkeypatch)["files"]
    model = ScriptedModel(text_reply("ماشي"))
    _turn("حوليه", model)
    said = [(m["role"], m["content"]) for m in model.seen[0]]
    at = next(i for i, (role, text) in enumerate(said) if role == "assistant" and "مرفق" in text)
    assert said[at + 1][0] == "system" and "«عروض الشغل.csv»" in said[at + 1][1]
    # Her own words stay hers: a mark inside them would be written again with no file behind it.
    assert "سجلّ النظام" not in said[at][1]


def test_a_reply_of_words_alone_has_no_note(brain_db):  # noqa: F811
    _turn("مرحبا", ScriptedModel(text_reply("أهلين")))
    model = ScriptedModel(text_reply("منيحة"))
    _turn("كيفك", model)
    assert not any("سجلّ النظام" in str(m["content"]) for m in model.seen[0])
    assert "sent" not in stm.load("userA", "userA")[1]


def test_a_picture_and_a_page_are_remembered_too():
    sent = said_with.sent_with({"image_bytes": b"x", "boards": [{"id": "b", "title": "مصاريفي"}]})
    note = said_with.sent_note({"sent": sent})
    assert "صورة" in note and "«مصاريفي»" in note


def test_a_reply_cut_after_it_ended_no_longer_has_its_file(brain_db):  # noqa: F811
    """The app drops what stood under it (`conversations_api._cut_line`), so she does not claim it."""
    stm.save("c", "userA", "صدّري", "جهّزت الملف", sent=SENT, msg_id="a" * 32)
    stm.cut_last("c", "userA", "جهّ", msg_id="a" * 32)
    assert "sent" not in stm.load("c", "userA")[-1]


def test_what_was_said_in_an_older_dialect_keeps_it():
    now = datetime.now(timezone.utc)
    out = past_turns.messages([{"role": "assistant", "content": "مرفق", "sent": SENT,
                                "timestamp": (now - timedelta(hours=1)).isoformat()}], now)
    assert len(out) == 1 and "«عروض الشغل.csv»" in out[0]["content"]


def test_a_conversations_own_line_gives_the_same():
    line = {"attachments": [{"id": "x", "kind": "file", "name": "عروض الشغل.csv"}, {"id": "y", "kind": "image", "name": "sandy.png"}],
            "boards": [{"id": "b", "title": "مصاريفي"}]}
    assert said_with.sent_with_line(line) == [*SENT, {"kind": "image", "name": ""}, {"kind": "page", "name": "مصاريفي"}]


def test_a_call_after_the_chat_knows_it_too(brain_db):  # noqa: F811
    from app.api.voice_ws import memory
    turns = [{"role": "assistant", "content": "جهّزت الملف", "sent": SENT, "via": "شات التطبيق",
              "timestamp": datetime.now(timezone.utc).isoformat()}]
    with active_user_profile_context(A):
        memory.set_voice_identity("userA")
        assert "«عروض الشغل.csv»" in memory._load_stm_context(turns)


def test_a_picture_that_could_not_be_kept_is_not_remembered_as_sent(brain_db, monkeypatch):  # noqa: F811
    from flask import Flask

    from app.api import agent_api
    from app.api.auth_handlers import make_token
    from app.features import attachments

    def full(*a, **k):
        raise attachments.AttachmentError("storage_full", "ما في مكان")
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setattr(attachments, "save", full)
    monkeypatch.setattr("app.features.vision.generate_image_with_azure", lambda prompt: b"\x89PNG")
    monkeypatch.setattr(loop, "first_reads", lambda *a, **k: (list, lambda: ScriptedModel(
        tools_reply(call("image", prompt="قطة")), text_reply("رسمتها"))))
    app = Flask(__name__)
    agent_api.register_agent_api(app, mongo_db=brain_db)
    r = app.test_client().post("/api/agent", json={"message": "ارسميلي قطة"},
                               headers={"Authorization": "Bearer " + make_token("owner", user_id="userA")})
    assert r.status_code == 200 and "image" not in r.get_json(), r.get_json()
    kept = stm.load("userA", "userA")
    assert kept and all("sent" not in m or not m["sent"] for m in kept)
