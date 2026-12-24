"""The hub's list of held questions reads only this account's rows, by the key each row already
has (`chat_id:thread`), so no index beyond `_id` is needed and nobody else's rows are read."""

import mongomock

from app.brain import pending


def _held(db, chat_id, thread, at):
    db["sandy_pending_state"].insert_one({
        "_id": f"{chat_id}:{thread}", "chat_id": chat_id, "updated_at": at,
        "pending": {"tool": "x", "expires_at": 4102444800}})


def test_the_hub_reads_held_questions_by_their_key(monkeypatch):
    db = mongomock.MongoClient().db
    monkeypatch.setattr(pending, "live", lambda p: bool(p))
    _held(db, "u1", "t1", 1)
    _held(db, "u1", "t2", 2)
    _held(db, "u10", "t9", 3)     # a longer id that starts the same
    asked = []
    real = mongomock.collection.Collection.find

    def find(self, filter_=None, *a, **k):
        asked.append(filter_)
        return real(self, filter_, *a, **k)
    monkeypatch.setattr(mongomock.collection.Collection, "find", find)

    assert [t for t, _ in pending.waiting("u1", db)] == ["t2", "t1"]
    assert "_id" in asked[0], f"read without its key: {asked[0]}"
