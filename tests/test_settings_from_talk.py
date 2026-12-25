"""Her dialect and his monthly spending limit from the chat and the call (`settings`).

Until 20 Dec 2026 only the app's Persona screen changed her dialect and only My Life's budget
field set the monthly limit: «احكي مصري» or «حطّلي ميزانية 3000 بالشهر» got nothing. The free
text of the Persona screen stays his to type (standing instructions from talk are rules, which
he agrees to), and the skills' permission to turn on by themselves stays on the Skills screen
(`skill_store.set_auto` refuses any tool).
"""
from __future__ import annotations

import pytest
from accounts import agreed
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.brain import tools, voice
from app.brain.ctx import TurnCtx
from app.features import users_store
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture()
def users(brain_db):  # noqa: F811
    brain_db["sandy_users"].insert_many([agreed(_id="userA"), agreed(_id="userB")])
    return brain_db


@pytest.fixture()
def client_for():
    from app.api.server import create_app
    from app.api.auth_handlers import make_token
    http = create_app().test_client()

    class Client:
        def __init__(self, uid):
            self._headers = {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}

        def get(self, path):
            return http.get(path, headers=self._headers)

        def post(self, path, json):
            return http.post(path, json=json, headers=self._headers)
    return Client


def run(user=A, **args):
    with active_user_profile_context(user):
        return tools.execute("settings", args, TurnCtx(user_id=user["chat_id"], message="x"))


def test_offered_in_the_chat_and_on_the_call():
    assert "settings" in {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert "settings" in {d["name"] for d in voice.declarations(True, "u1")}


def test_dialect_and_budget_set_and_read_like_the_app(users):
    assert run(action="set", dialect="egyptian", budget=3000)["ok"]
    assert users_store.get_persona("userA")["dialect"] == "egyptian"
    assert users_store.get_budget("userA") == 3000
    r = run(action="status")
    assert r["dialect"] == "egyptian" and r["budget"] == 3000
    assert run(action="set", budget=0)["ok"] and users_store.get_budget("userA") == 0


def test_his_currency_set_and_read_from_talk_and_the_app(users, client_for):
    app = client_for("userA")
    assert run(action="status")["currency"] == "" == app.get("/api/stats").get_json()["currency"]
    assert run(action="set", currency="ils")["currency"] == "ILS"
    assert app.get("/api/stats").get_json()["currency"] == "ILS"
    assert app.post("/api/currency", json={"currency": "JOD"}).status_code == 200
    assert run(action="status")["currency"] == "JOD" and users_store.get_currency("userB") == ""
    for bad in ("shekel", "ils", 5, None):
        assert app.post("/api/currency", json={"currency": bad}).status_code == 400
    assert not run(action="set", currency="shekels")["ok"]
    assert run(action="set", currency="none")["currency"] == ""


def test_a_new_currency_leaves_what_is_recorded_as_it_was(users):
    from app.blocks import entries
    with active_user_profile_context(A):
        eid = entries.add("expense", "قهوة", {"amount": 5, "currency": "ILS"})
        users_store.set_currency("userA", "JOD")
        assert entries.get(eid)["data"] == {"amount": 5, "currency": "ILS"}


def test_which_model_replies_set_and_read_from_talk_and_the_app(users, client_for):
    assert run(action="status")["reply_model"] == "auto"
    assert run(action="set", reply_model="big")["reply_model"] == "big"
    app = client_for("userA")
    assert app.get("/api/persona").get_json()["reply_model"] == "big"
    assert app.post("/api/persona", json={"reply_model": "auto"}).status_code == 200
    assert run(action="status")["reply_model"] == "auto"
    assert app.post("/api/persona", json={"reply_model": "huge"}).status_code == 400
    assert not run(action="set", reply_model="huge")["ok"]
    assert users_store.get_persona("userB")["reply_model"] == "auto"


def test_a_bad_dialect_or_amount_or_nothing_is_refused(users):
    for args in ({"dialect": "klingon"}, {"budget": -5}, {}):
        r = run(action="set", **args)
        assert not r["ok"] and r["reply"], args
    assert users_store.get_persona("userA")["dialect"] != "klingon"


def test_one_account_never_changes_anothers(users):
    run(A, action="set", budget=100)
    assert users_store.get_budget("userB") == 0
