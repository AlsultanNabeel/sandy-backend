"""An answer that takes long holds one of the server's places, and one account a few of them:
the rest of the app always finds a thread, and one past the limit is told so in a sentence."""
import json
import threading
import time
import uuid

import mongomock
import pytest

from app.api import answer_places


def _until(ok, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ok():
            return True
        time.sleep(0.02)
    return False


def _h(uid):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


@pytest.fixture()
def held(monkeypatch):
    """(app, charged, the turns' gate): a turn runs until the gate opens."""
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    from app.api.server import create_app
    from app.brain import loop, model
    from app.features import usage_store
    gate, charged = threading.Event(), []

    def run_turn(message, **_kw):
        say = (model.stream_hooks() or (None, None))[1]
        if say:
            say("عم فكّر")               # the line has begun: his phone holds it open
        gate.wait(10)
        return {"final_response": "تمام"}
    monkeypatch.setattr(loop, "run_turn", run_turn)
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: charged.append(a))
    app = create_app(mongo_db=mongomock.MongoClient().db)
    yield app, charged, gate
    gate.set()


def _send(app, uid, cmid=None):
    return app.test_client().post("/api/agent/stream", headers=_h(uid), json={
        "message": "مرحبا", "client_msg_id": cmid or uuid.uuid4().hex})


def _taken(app):
    return answer_places.in_app(app)._taken.total()


def _said(resp):
    return [json.loads(line[6:]) for line in resp.get_data(as_text=True).splitlines() if line.startswith("data: ")]


def test_one_account_has_a_few_replies_at_once_and_is_told_past_them(held):
    app, charged, gate = held
    most = answer_places.KIND_MAX["stream"]
    lines = [_send(app, "u1") for _ in range(most)]
    assert [r.status_code for r in lines] == [200] * most
    again = uuid.uuid4().hex
    past = _send(app, "u1", again)
    assert past.status_code == 429 and past.get_json()["error"] == "busy" and past.headers["Retry-After"]
    assert "عم جاوبك" in past.get_json()["message"]
    assert len(charged) == most, "a refused send was counted"
    assert _send(app, "u2").status_code == 200, "another account was held back"
    gate.set()
    assert all(_said(r)[-1]["done"] for r in lines)
    assert _until(lambda: _taken(app) <= 1)
    assert _said(_send(app, "u1", again))[-1]["reply"] == "تمام", "the line sent again was not answered"


def test_the_server_keeps_threads_for_the_rest_of_the_app(held):
    app, _, _ = held
    codes = [_send(app, f"u{i}").status_code for i in range(answer_places.SERVER_MAX)]
    assert codes == [200] * answer_places.SERVER_MAX
    past = _send(app, "late")
    assert past.status_code == 429 and "ضغط" in past.get_json()["message"]


def test_the_app_the_web_and_their_resends_fit(held):
    app, _, gate = held
    ids = [uuid.uuid4().hex, uuid.uuid4().hex]
    first = [_send(app, "u1", i) for i in ids]
    said = []
    resent = [threading.Thread(target=lambda i=i: said.append(_said(_send(app, "u1", i))[-1])) for i in ids]
    for t in resent:
        t.start()
    assert _until(lambda: _taken(app) == 4)
    gate.set()
    for t in resent:
        t.join(5)
    assert [r.status_code for r in first] == [200, 200] and [s["reply"] for s in said] == ["تمام", "تمام"]


def test_a_line_sent_again_and_again_keeps_one_place(held):
    app, _, gate = held
    cmid = uuid.uuid4().hex
    _send(app, "u1", cmid)
    waits = [threading.Thread(target=lambda: _said(_send(app, "u1", cmid))) for _ in range(4)]
    for t in waits:
        t.start()
        time.sleep(0.1)
    assert _until(lambda: [t.is_alive() for t in waits] == [False, False, False, True] and _taken(app) == 2), \
        "an older wait kept its place"
    gate.set()
    waits[-1].join(5)


def test_a_phone_that_left_gives_its_place_back_with_its_turn(held):
    app, _, gate = held
    line = _send(app, "u1")
    line.close()                      # gone before the first word; the turn goes on
    assert _taken(app) == 1
    gate.set()
    assert _until(lambda: _taken(app) == 0)


def test_a_count_that_fails_keeps_no_place(held, monkeypatch):
    from app.features import usage_store
    app, _, _ = held

    def down(*_a, **_k):
        raise RuntimeError("no database")
    monkeypatch.setattr(usage_store, "check_and_record", down)
    for path in ("/api/agent", "/api/agent/stream"):
        try:
            app.test_client().post(path, headers=_h("u1"), json={"message": "مرحبا"})
        except RuntimeError:
            pass
    assert _taken(app) == 0


def test_pictures_of_one_account_wait_their_turn(held, monkeypatch):
    from app.features import vision
    app, _, gate = held
    monkeypatch.setattr(vision, "generate_image_with_azure", lambda *_a, **_k: gate.wait(10) and b"png")

    def ask(out):
        out.append(app.test_client().post("/api/image", headers=_h("u1"), json={"prompt": "قطة"}).status_code)
    out = []
    asks = [threading.Thread(target=ask, args=(out,)) for _ in range(answer_places.KIND_MAX["made"])]
    for t in asks:
        t.start()
    assert _until(lambda: _taken(app) == len(asks))
    past = app.test_client().post("/api/image", headers=_h("u1"), json={"prompt": "قطة"})
    assert past.status_code == 429 and past.get_json()["message"]
    gate.set()
    for t in asks:
        t.join(5)
    assert out == [200] * len(asks) and _taken(app) == 0


@pytest.mark.parametrize("path", ["/api/agent", "/api/agent/stream"])
def test_a_turn_no_thread_can_begin_gives_its_place_back_and_says_so(held, monkeypatch, path):
    from app.utils import stopping
    app, _charged, gate = held
    gate.set()
    cmid, start = uuid.uuid4().hex, threading.Thread.start

    def none_left(self):
        if self.name == "SandyTurn":
            raise RuntimeError("can't start new thread")
        start(self)

    def ask():
        return app.test_client().post(path, headers=_h("u1"), json={"message": "مرحبا", "client_msg_id": cmid})
    with monkeypatch.context() as m:
        m.setattr(threading.Thread, "start", none_left)
        full = ask()
    assert full.status_code == 429 and full.get_json()["message"]
    assert _taken(app) == 0 and stopping.finish_turns() == 0
    assert ask().status_code == 200          # the same line sent again is answered
