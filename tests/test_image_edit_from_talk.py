"""Editing a photo from the chat (`image` with a photo), as the app's image editor does.

Until 20 Dec 2026 «خلّي السما زرقا بهالصورة» with a photo got a new drawing from words at best:
only the app's editor (`/api/image/edit`) changed a picture he gave. The `image` tool now takes
a photo he sent in the chat (`attachment_id`) or one of his album (`photo_id`) and edits it with
the same model call; with neither it draws from words, as before.
"""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401 (fixture)

from app.brain import tools
from app.brain.ctx import TurnCtx
from app.features import attachments, vision
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def edits(brain_db, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(vision, "edit_image_with_azure",
                        lambda src, prompt, **kw: seen.append((src, prompt)) or b"PNG-edited")
    monkeypatch.setattr(vision, "generate_image_with_azure", lambda prompt: b"PNG-new")
    return seen


def run(**args):
    ctx = TurnCtx(user_id="userA", message="x")
    with active_user_profile_context(A):
        return tools.execute("image", args, ctx), ctx


def test_a_photo_he_sent_is_edited_not_drawn_again(edits):
    with active_user_profile_context(A):
        sent = attachments.save(b"JPEG-his", "a.jpg", "image/jpeg")
    r, ctx = run(prompt="خلّي السما زرقا", attachment_id=sent["id"])
    assert r["ok"] and edits == [(b"JPEG-his", "خلّي السما زرقا")]
    assert ctx.artifacts["image_bytes"] == b"PNG-edited"


def test_with_no_photo_it_draws_from_words_as_before(edits):
    r, ctx = run(prompt="قطة")
    assert r["ok"] and not edits and ctx.artifacts["image_bytes"] == b"PNG-new"


def test_a_photo_that_is_not_his_or_not_a_picture_is_refused(edits):
    r, _ = run(prompt="x", attachment_id="nope")
    assert not r["ok"] and r["reply"] and not edits
