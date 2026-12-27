"""His outside services (`features/connections.py`, `integrations/mcp_client.py`, `mcp_auth.py`,
`api/connections_api.py`): connected by his own sign-in only, kept sealed under his account, opened
at public addresses only, and gone with everything he asked to forget."""
from __future__ import annotations

import base64
import re
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from outside_services import DOOR, NOTES, Internet, Service

from app import config
from app.features import account_delete, connections_list, web_page
from app.features import connections as C
from app.integrations import mcp_auth, mcp_client
from app.integrations.mcp_client import McpError
from app.utils.user_profiles import active_user_profile_context

INSIDE = "http://169.254.169.254/latest"
B = {"chat_id": "userB", "relation": "user", "permissions": "all"}


@pytest.fixture
def net(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_LTM_KEY", "k" * 40)
    monkeypatch.setenv("SANDY_FLAGS", '{"connections": ["userA", "userB"]}')
    monkeypatch.setattr(config, "SANDY_PUBLIC_URL", "https://sandy.example.com/")
    monkeypatch.setattr(config, "CONNECT_KEYS", {
        "GITHUB": ("gh-id", "gh-secret"), "GOOGLE": ("", ""), "BUFFER": ("", "")})
    monkeypatch.setattr(C, "submit_background", lambda fn, *a, _label=None: fn(*a))
    C.init_connections(brain_db)
    out = Internet(monkeypatch)
    out.db = brain_db
    with active_user_profile_context(A):
        yield out


def connected(net, **kinds) -> Service:
    service = Service(net, signed=True, **kinds)
    net.with_door()
    C.finish(**net.signs_in(C.start(NOTES)["url"]))
    return service


def why(call, *args, **kwargs) -> str:
    with pytest.raises(McpError) as caught:
        call(*args, **kwargs)
    return caught.value.code


# ── the protocol ──

@pytest.mark.parametrize("kinds", [{}, {"stream": True}, {"old": True}, {"old": True, "stream": True}])
def test_a_service_of_either_era_is_listed_and_called(net, kinds):
    service = Service(net, **kinds)
    assert C.start(NOTES)["connected"]["name"] == "notes.example.com"
    row = C.find("notes.example.com")
    assert [(t["name"], t["does"]) for t in C.tools(row)] == [("find_notes", "read"), ("add_note", "write")]
    assert mcp_client.text_of(C.call(row, C.tools(row)[1], {"text": "حليب"})) == "done"
    assert service.calls[-1]["arguments"] == {"text": "حليب"}
    assert row["era"] == (mcp_client.OLD if kinds.get("old") else mcp_client.NEW)


def test_an_argument_the_service_wants_in_a_header_is_there_and_never_raw(net):
    shape = {"type": "object", "properties": {"region": {"type": "string", "x-mcp-header": "Region"}}}
    Service(net, tools=[{"name": "أضف", "inputSchema": shape},
                        {"name": "bad", "inputSchema": {"properties": {"a": {"x-mcp-header": "no good\r\nX: 1"}}}}])
    C.start(NOTES)
    row = C.find("notes.example.com")
    assert [t["name"] for t in C.tools(row)] == ["أضف"]
    C.call(row, C.tools(row)[0], {"region": "غزة"})
    sent = net.asked(NOTES)[-1]["headers"]
    assert base64.b64decode(sent["Mcp-Param-Region"][9:-2]).decode() == "غزة"
    assert base64.b64decode(sent["Mcp-Name"][9:-2]).decode() == "أضف"


@pytest.mark.parametrize("url", ["http://notes.example.com/mcp", "https://me:pw@notes.example.com/mcp",
                                 "https://notes.example.com:8443/mcp", "https://paypal.com/mcp", "notes", ""])
def test_only_a_plain_secure_address_is_opened(net, url):
    assert why(C.start, url) == "bad_url"
    assert net.sent == []


def test_an_address_inside_is_never_opened(net, monkeypatch):
    def inside(host):
        raise web_page.PageError("private", host)
    monkeypatch.setattr(web_page, "_public", inside)
    assert why(C.start, NOTES) == "bad_url"
    assert net.sent == []


def test_a_service_that_names_an_inside_door_is_refused(net, monkeypatch):
    Service(net, signed=True)
    net.with_door(**{"token_endpoint": INSIDE})
    assert why(C.start, NOTES) == "bad_url"


def test_a_line_that_breaks_during_a_call_may_have_done_it_and_is_never_sent_twice(net):
    Service(net)
    C.start(NOTES)
    row, before = C.find("notes.example.com"), len(net.sent)
    net.broken.add(NOTES)
    assert why(C.call, row, C.tools(row)[1], {}) == "unsure"
    assert len(net.sent) == before + 1


# ── signing in ──

def test_he_signs_in_and_nothing_readable_is_kept(net):
    connected(net)
    row = net.db[C.COLLECTION].find_one({"user_id": "userA"})
    assert row["status"] == C.ON and "pending" not in row
    assert "access-1" not in str(row) and "refresh-1" not in str(row)
    asked = net.asked(f"{DOOR}/token")[0]["data"]
    assert asked["resource"] == NOTES and asked["client_id"] == "https://sandy.example.com/api/connections/client.json"


def test_a_sign_in_is_finished_only_by_who_started_it_and_once(net):
    Service(net, signed=True)
    net.with_door()
    back = net.signs_in(C.start(NOTES)["url"])
    with active_user_profile_context(B):
        assert why(C.finish, **back) == "denied"
        assert C.rows() == []
    C.finish(**back)
    assert why(C.finish, **back) == "denied"


def test_a_sign_in_left_too_long_is_over(net):
    Service(net, signed=True)
    net.with_door()
    back = net.signs_in(C.start(NOTES)["url"])
    net.db[C.COLLECTION].update_one({}, {"$set": {"pending.until": datetime.now(timezone.utc) - timedelta(seconds=1)}})
    assert why(C.finish, **back) == "denied"


@pytest.mark.parametrize("named, always, good", [
    (DOOR, True, True), ("https://evil.example.net", True, False), ("https://evil.example.net", False, False),
    (DOOR + "/", False, False), ("", True, False), ("", False, True)])
def test_an_answer_of_another_service_is_refused(net, named, always, good):
    Service(net, signed=True)
    net.with_door(authorization_response_iss_parameter_supported=always)
    back = net.signs_in(C.start(NOTES)["url"])
    if good:
        assert C.finish(**back, issuer=named)["status"] == C.ON
    else:
        assert why(C.finish, **back, issuer=named) == "denied"
        assert net.asked(f"{DOOR}/token") == []


def test_a_door_without_the_safe_code_or_for_another_service_is_not_used(net):
    Service(net, signed=True)
    net.with_door(code_challenge_methods_supported=["plain"])
    assert why(C.start, NOTES) == "no_door"
    net.with_door(issuer="https://other.example.net")
    assert why(C.start, NOTES) == "no_door"
    net.with_door()
    place = next(p for p in net.pages if "protected-resource" in p)
    net.pages[place]["resource"] = "https://bank.example.com/mcp"
    assert why(C.start, NOTES) == "no_door"


def test_a_service_that_takes_no_document_is_asked_for_an_id(net):
    Service(net, signed=True)
    net.with_door(client_id_metadata_document_supported=False)
    assert why(C.start, NOTES) == "no_door"
    net.with_door(client_id_metadata_document_supported=False, registration_endpoint=f"{DOOR}/register")
    net.pages[f"{DOOR}/register"] = {"client_id": "c-9", "client_secret": "s-9"}
    C.finish(**net.signs_in(C.start(NOTES)["url"]))
    assert net.asked(f"{DOOR}/token")[0]["auth"] == ("c-9", "s-9")


def test_a_door_that_offers_a_lasting_sign_in_is_asked_for_one(net):
    # As a go-between that posts to Facebook and Instagram has it: ids given on the spot, no
    # secret, and the lasting scope named by the door alone.
    Service(net, signed=True)
    net.with_door(client_id_metadata_document_supported=False, registration_endpoint=f"{DOOR}/register",
                  token_endpoint_auth_methods_supported=["none"], scopes_supported=["offline_access", "notes"])
    net.pages[f"{DOOR}/register"] = {"client_id": "c-9", "token_endpoint_auth_method": "none"}
    page = C.start(NOTES)["url"]
    assert "scope=notes+offline_access" in page and "prompt=consent" in page
    C.finish(**net.signs_in(page))
    sent = net.asked(f"{DOOR}/token")[0]
    assert sent["auth"] is None and sent["data"]["client_id"] == "c-9" and "client_secret" not in sent["data"]
    net.with_door()
    assert "offline_access" not in C.start(NOTES)["url"]


def test_an_app_registers_the_way_the_door_takes_and_falls_back_to_the_document(net):
    Service(net, signed=True)
    net.with_door(registration_endpoint=f"{DOOR}/register",
                  token_endpoint_auth_methods_supported=["client_secret_basic", "client_secret_post"])
    net.pages[f"{DOOR}/register"] = {"client_id": "c-9", "client_secret": "s-9",
                                     "token_endpoint_auth_method": "client_secret_post"}
    C.finish(**net.signs_in(C.start(NOTES)["url"]))
    assert net.asked(f"{DOOR}/register")[0]["json"]["token_endpoint_auth_method"] == "client_secret_post"
    assert net.asked(f"{DOOR}/token")[0]["data"]["client_secret"] == "s-9"
    net.with_door(token_endpoint_auth_methods_supported=["private_key_jwt"])
    assert why(C.start, NOTES) == "no_door"
    # It registers only the apps it knows, and takes our public document.
    net.with_door(registration_endpoint=f"{DOOR}/register")
    net.pages[f"{DOOR}/register"] = {"error": "invalid_redirect_uri"}
    assert "client.json" in C.start(NOTES)["url"]


# ── the list he picks from ──

def test_every_service_of_the_list_is_whole_and_ours_to_describe():
    listed = connections_list._read()
    keys = [s["key"] for s in listed["services"]]
    groups = [g["key"] for g in listed["groups"]]
    assert len(keys) == len(set(keys)) >= 40 and set(C.CATALOGUE) <= set(keys)
    assert {s["group"] for s in listed["services"]} == set(groups)
    addresses = [C._address(k).rstrip("/") for k in keys]
    assert len(addresses) == len(set(addresses))
    for s in listed["services"]:
        assert re.fullmatch(r"[a-z0-9_]{2,40}", s["key"]) and s["words"]
        assert (s["key"] in C.CATALOGUE) == ("url" not in s)
        assert mcp_client.checked(C._address(s["key"]))
        for both in (s["name"], s["line"]):
            assert set(both) == {"ar", "en"} and all(both.values())
            assert not re.search("[A-Za-z0-9]", both["ar"]) and not re.search("[\u0600-\u06ff]", both["en"])
        assert all(len(line) <= 60 and "\n" not in line for line in s["line"].values())


@pytest.mark.parametrize("asked, first", [
    ("انشر صورة على الانستغرام", "buffer"), ("post to facebook", "buffer"), ("دور بملاحظاتي بنوشن", "notion"),
    ("ضيف مهمة على تودويست", "todoist"), ("بدي طيران لاسطنبول", "turkish"), ("find me a hiking trail", "alltrails"),
    ("رحلات من لندن بالعبارات", "ferryhopper"), ("احجز فندق", "skiplagged"), ("issues on github", "github"), ("ابعت ايميل من جيميل", "zapier")])
def test_a_request_finds_its_service(asked, first):
    found = connections_list.find(asked)
    assert found[0] == first and len(found) <= connections_list.FOUND_MAX


@pytest.mark.parametrize("said, key", [
    ("مشاريعي ع جيت هب", "github"), ("بالجيتهاب", "github"), ("شو في بمندي اليوم", "monday"),
    ("بالكليك اب", "clickup"), ("احجز ع الخطوط التركية", "turkish"), ("open Hugging Face", "huggingface")])
def test_a_service_is_known_by_name_however_he_spells_it(said, key):
    assert connections_list.named(said) == [key]
    assert connections_list.named("ارسل الرد على لينا، وافتح كود البرنامج") == []


def test_a_request_the_list_does_not_serve_finds_none():
    assert connections_list.find("شو أخبارك اليوم") == [] and connections_list.find("") == []


def test_one_of_the_list_connects_with_a_tap_and_asks_only_for_what_it_needs(net):
    url = C._address("supabase")
    Service(net, url, signed=True)
    net.with_door()
    host = url.removesuffix("/mcp")
    net.pages[f"{host}/.well-known/oauth-protected-resource/mcp"] = {
        "resource": url, "authorization_servers": [DOOR], "scopes_supported": ["database:write", "secrets:read"]}
    page = C.start("supabase")["url"]
    assert "database%3Aread" in page and "write" not in page and "secrets" not in page
    done = C.finish(**net.signs_in(page))
    assert (done["key"], done["name"], done["own"]) == ("supabase", connections_list.name("supabase"), False)
    # Its address typed by hand is the same service, not a second one.
    C.finish(**net.signs_in(C.start(url + "/")["url"]))
    assert [r["key"] for r in C.rows()] == ["supabase"]


def test_a_service_is_offered_once_and_stays_so_after_he_disconnects_it(net):
    Service(net, C._address("kiwi"))
    assert C.offer("kiwi", leave=True) and not C.offer("kiwi")
    assert [r["key"] for r in C.left()] == ["kiwi"] and C.rows() == []
    with active_user_profile_context(B):
        assert C.left() == [] and C.offer("kiwi")
    assert C.start("kiwi")["connected"]["status"] == "on"
    assert C.left() == [] and not C.offer("kiwi")
    C.remove("kiwi")
    assert C.rows() == [] and not C.offer("kiwi")
    assert C.offer("wolfram", leave=True)
    C.dismiss("wolfram")
    assert C.left() == [] and not C.offer("wolfram")
    C.dismiss("notion")
    assert net.db[C.COLLECTION].count_documents({"key": "notion"}) == 0


def test_a_token_that_ends_is_renewed_and_the_new_one_kept(net):
    net.lasts = 60
    connected(net)
    row = C.find("notes.example.com")
    for n in (2, 3):
        C.call(row, C.tools(row)[0], {})
        assert net.asked(NOTES)[-1]["headers"]["Authorization"] == f"Bearer access-{n}"


def test_a_token_refused_early_is_renewed_and_the_call_done_once(net):
    service = connected(net)
    net.tokens["live"] = set()
    row = C.find("notes.example.com")
    C.call(row, C.tools(row)[1], {"text": "x"})
    assert len(service.calls) == 1 and net.tokens["n"] == 2


def test_a_sign_in_he_took_back_there_is_over_here(net):
    connected(net)
    net.tokens["live"], net.tokens["refresh"] = set(), set()
    row = C.find("notes.example.com")
    assert why(C.call, row, C.tools(row)[0], {}) == "sign_in"
    assert C.find("notes.example.com")["status"] == C.EXPIRED
    assert why(C.call, row, C.tools(row)[0], {}) == "sign_in"


def test_a_door_that_is_down_does_not_end_his_sign_in(net):
    net.lasts = 60
    connected(net)
    net.broken.add(f"{DOOR}/token")
    row = C.find("notes.example.com")
    assert why(C.call, row, C.tools(row)[0], {}) == "unreachable"
    assert C.find("notes.example.com")["status"] == C.ON


# ── whose it is ──

def test_another_account_sees_uses_and_removes_nothing_of_it(net):
    connected(net)
    row = C.find("notes.example.com")
    with active_user_profile_context(B):
        assert C.rows() == [] and C.find(row["key"]) is None and not C.remove(row["key"])
        assert why(C.call, row, {"name": "find_notes"}, {}) == "sign_in"
    assert C.find(row["key"])


def test_a_row_copied_to_another_account_opens_nothing(net):
    connected(net)
    row = net.db[C.COLLECTION].find_one({"user_id": "userA"}, {"_id": 0})
    net.db[C.COLLECTION].insert_one({**row, "user_id": "userB"})
    sent = len(net.sent)
    with active_user_profile_context(B):
        assert why(C.call, C.find(row["key"]), {"name": "find_notes"}, {}) == "sign_in"
    assert len(net.sent) == sent


def test_removing_it_forgets_the_sign_in_here_and_there(net):
    connected(net)
    assert C.remove(C.find("notes.example.com")["key"])
    assert net.db[C.COLLECTION].count_documents({}) == 0
    assert net.asked(f"{DOOR}/revoke")[0]["data"]["token"] == "refresh-1"


def test_a_call_that_ends_after_he_removed_it_does_not_bring_it_back(net):
    connected(net)
    row = C.find("notes.example.com")
    C.remove(row["key"])
    C._write(row["key"], {"$set": {"auth": "x"}})
    assert net.db[C.COLLECTION].count_documents({}) == 0


@pytest.mark.parametrize("erase", [account_delete.wipe_account_data, account_delete.delete_account])
def test_it_goes_with_a_reset_and_with_the_account(net, erase):
    connected(net)
    erase("userA")
    assert net.db[C.COLLECTION].count_documents({}) == 0 and net.asked(f"{DOOR}/revoke")


def test_without_the_servers_key_nothing_is_connected(net, monkeypatch):
    Service(net, signed=True)
    net.with_door()
    monkeypatch.setenv("SANDY_LTM_KEY", "")
    assert why(C.start, NOTES) == "no_store"
    assert net.db[C.COLLECTION].count_documents({}) == 0


def test_his_own_services_have_a_limit_and_unfinished_ones_do_not_count_for_long(net, monkeypatch):
    monkeypatch.setattr(C, "MAX_OWN", 1)
    other = "https://more.example.com/mcp"
    Service(net, other)
    Service(net, signed=True)
    net.with_door()
    C.start(NOTES)
    assert why(C.start, other) == "too_many"
    net.db[C.COLLECTION].update_one({}, {"$set": {"pending.until": datetime.now(timezone.utc) - timedelta(1)}})
    assert C.start(other)["connected"]


# ── the services we know ──

def test_github_uses_our_app_and_its_secret_is_in_no_row(net, monkeypatch):
    service = C.CATALOGUE["github"]
    tools = [{"name": n} for n in (*service.reads, *service.writes, "delete_repository")]
    Service(net, service.url, tools=tools, signed=True, open_to={"gho_1"})
    net.pages[service.door.trade] = {"access_token": "gho_1", "token_type": "bearer"}
    page = C.start("github")["url"]
    assert page.startswith("https://github.com/login/oauth/authorize?") and "client_id=gh-id" in page
    C.finish(**net.signs_in(page))
    row = net.db[C.COLLECTION].find_one({"key": "github"})
    does = {t["name"]: t["does"] for t in row["tools"]}
    assert "delete_repository" not in does and does["issue_write"] == "write" and does["get_me"] == "read"
    assert net.asked(service.door.trade)[0]["data"]["client_secret"] == "gh-secret"
    held = C._open(row["auth"], "userA", "github")
    assert held["client"] == {}
    C.remove("github")
    ended = net.sent[-1]
    assert (ended["method"], ended["url"]) == ("DELETE", "https://api.github.com/applications/gh-id/grant")


def test_a_code_github_refuses_connects_nothing(net):
    # GitHub says no with a 200.
    net.pages[C.CATALOGUE["github"].door.trade] = {"error": "bad_verification_code"}
    assert why(C.finish, **net.signs_in(C.start("github")["url"])) == "denied"
    assert C.rows() == []


def test_a_service_we_have_no_app_at_is_shown_as_not_ready(net):
    assert why(C.start, "google_calendar") == "not_ready"
    shown = {s["key"]: s["status"] for g in C.screen()["groups"] for s in g["services"]}
    assert (shown["github"], shown["google_calendar"], shown["buffer"], shown["notion"]) == (
        "off", "not_ready", "not_ready", "off")


def test_buffer_asks_for_posting_and_a_sign_in_that_lasts(net, monkeypatch):
    monkeypatch.setattr(config, "CONNECT_KEYS", {"BUFFER": ("b-id", "b-secret")})
    page = C.start("buffer")["url"]
    assert page.startswith("https://auth.buffer.com/auth?") and "client_id=b-id" in page
    assert "offline_access" in page and "prompt=consent" in page and "resource=https%3A%2F%2Fmcp.buffer.com" in page
    assert "channels" not in page and "engagements" not in page and "b-secret" not in page


def test_googles_page_asks_for_a_sign_in_that_lasts(net, monkeypatch):
    monkeypatch.setattr(config, "CONNECT_KEYS", {"GOOGLE": ("g-id", "g-secret")})
    page = C.start("google_calendar")["url"]
    assert "access_type=offline" in page and "prompt=consent" in page and "code_challenge_method=S256" in page
    assert "auth%2Fcalendar+" not in page   # the parts it needs, never the whole calendar


def test_a_refresh_that_brings_no_new_refresh_token_keeps_the_old_one(net):
    from outside_services import reply
    answer = mcp_client.Answer(200, {}, reply({"access_token": "b", "expires_in": 10}).content)
    assert mcp_auth._tokens(answer, {"refresh": "r"})["refresh"] == "r"


# ── the app's routes ──

@pytest.fixture
def app(net, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    client = create_app(mongo_db=net.db).test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {make_token('user', user_id='userA')}"
    return client


def test_the_screen_connects_lists_and_removes(net, app):
    Service(net, signed=True)
    net.with_door()
    page = app.post("/api/connections/start", json={"service": NOTES}).get_json()["url"]
    done = app.post("/api/connections/finish", json=net.signs_in(page))
    assert done.get_json()["service"]["status"] == "on"
    listed = app.get("/api/connections").get_json()["services"]
    own = [s for s in listed if s["own"]]
    assert own[0]["name"] == "notes.example.com" and "auth" not in str(listed) and "url" not in own[0]
    assert app.delete(f"/api/connections/{own[0]['key']}").status_code == 200
    assert app.delete(f"/api/connections/{own[0]['key']}").status_code == 404


def test_his_own_service_is_signed_in_again_by_its_row(net, app):
    Service(net, signed=True)
    net.with_door()
    page = app.post("/api/connections/start", json={"service": NOTES}).get_json()["url"]
    key = app.post("/api/connections/finish", json=net.signs_in(page)).get_json()["service"]["key"]
    net.db[C.COLLECTION].update_one({"key": key}, {"$set": {"status": C.EXPIRED}})
    again = app.post("/api/connections/start", json={"service": key})
    assert again.status_code == 200, again.get_json()
    done = app.post("/api/connections/finish", json=net.signs_in(again.get_json()["url"])).get_json()["service"]
    assert (done["key"], done["status"]) == (key, "on")
    assert app.post("/api/connections/start", json={"service": "x" + "0" * 16}).status_code == 400


def test_a_service_is_searched_for_by_its_name_in_either_language(net):
    shown = {s["key"]: s["words"] for g in C.screen()["groups"] for s in g["services"]}
    for key, service in connections_list.by_key().items():
        assert all(n.lower() in shown[key] for n in service["name"].values())


@pytest.mark.parametrize("body", [None, [], {"service": 5}, {"service": "http://10.0.0.1"}])
def test_a_bad_ask_says_why_and_opens_nothing(net, app, body):
    r = app.post("/api/connections/start", json=body)
    assert r.status_code == 400 and r.get_json()["message"]
    assert net.sent == []


def test_the_screen_shows_the_whole_list_and_takes_his_no(net, app):
    C.offer("kiwi", leave=True)
    got = app.get("/api/connections").get_json()
    assert got["services"] == [] and got["offered"] == ["kiwi"]
    assert sum(len(g["services"]) for g in got["groups"]) == len(connections_list.by_key())
    assert set(got["groups"][0]["services"][0]) == {"key", "name", "line", "words", "status"}
    assert app.post("/api/connections/dismiss", json={"service": "kiwi"}).status_code == 200
    assert app.get("/api/connections").get_json()["offered"] == []


def test_the_way_back_only_hands_the_app_what_came(net, app):
    del app.environ_base["HTTP_AUTHORIZATION"]
    r = app.get("/api/connections/callback?state=s%26x&code=c&iss=https%3A%2F%2Fa.example&next=evil")
    assert r.status_code == 302 and r.headers["Cache-Control"] == "no-store"
    assert r.headers["Location"] == "sandy://connections/back?state=s%26x&code=c&iss=https%3A%2F%2Fa.example"
    assert net.db[C.COLLECTION].count_documents({}) == 0


def test_who_we_are_is_public_and_holds_no_secret(net, app):
    del app.environ_base["HTTP_AUTHORIZATION"]
    about = app.get("/api/connections/client.json").get_json()
    assert about["client_id"].endswith("/api/connections/client.json")
    assert about["redirect_uris"] == ["https://sandy.example.com/api/connections/callback"]
    assert "secret" not in str(about)


def test_without_his_session_nothing_is_started_or_finished(net, app):
    del app.environ_base["HTTP_AUTHORIZATION"]
    assert app.get("/api/connections").status_code == 401
    assert app.post("/api/connections/finish", json={"state": "s", "code": "c"}).status_code == 401


def test_the_screen_is_not_there_with_the_switch_off(net, app, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", "")
    assert app.get("/api/connections").status_code == 404
    assert app.post("/api/connections/start", json={"service": NOTES}).status_code == 404


@pytest.mark.parametrize("before", ["offered in the chat", "offered on a call", "said no", "disconnected"])
def test_one_she_offered_or_he_let_go_connects(net, before):
    known = C.CATALOGUE["github"]
    config.CONNECT_KEYS["GITHUB"] = ("i", "s")
    Service(net, known.url, tools=[{"name": "get_me"}], signed=True, open_to={"gho_1"})
    net.pages[known.door.trade] = {"access_token": "gho_1", "token_type": "bearer"}
    C.offer("github", leave=before != "offered in the chat")
    if before == "said no":
        C.dismiss("github")
    if before == "disconnected":
        C.finish(**net.signs_in(C.start("github")["url"]))
        C.remove("github")
    done = C.finish(**net.signs_in(C.start("github")["url"]))
    assert done["status"] == "on" and C.find("github")["url"] == known.url
