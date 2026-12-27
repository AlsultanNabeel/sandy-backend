"""Every collection the backend opens is either erased with an account or excused
with a written reason (`account_delete.NOT_ERASED`).

The deletion list is written out by hand on purpose, which is also how a new store's
rows came to outlive the account they belonged to (the voice-learning clips, the
stopped replies). The collections are read from the code, every `db[...]`,
`db.<name>`, `scoped(db, ...)` and GridFS bucket, so a new one fails here until
somebody decides about it, and so does one whose name cannot be read from the code.
"""
from collections_in_code import opened
from app.features import account_delete as ad


def erased_collections():
    """Every collection an account deletion clears, however it is keyed (`_erase`, the STM,
    the account row, its cache stamps, its photos' bytes)."""
    return (ad._BY_USER + ad._BY_ID + ad._BY_ID_PREFIX
            + [ad._STM, "sandy_users", "sandy_cache_stamps",
               f"{ad._PHOTO_BUCKET}.files", f"{ad._PHOTO_BUCKET}.chunks"])


# Where the code opens a collection by a name it is handed, and where that name is read instead.
NAMED_ELSEWHERE = {
    ("utils/tenant_db.py", "scoped"): "its callers",
    ("utils/tenant_db.py", "scoped_for"): "its callers",
    ("blocks/_base.py", "coll"): "its callers",
    ("blocks/_base.py", "undo"): "the changes it puts back, each in a block's own collection",
    ("blocks/changes.py", "_as_they_are"): "the rows an undo is about to put back, in the collections `_base.undo` names",
    ("blocks/boards.py", "_coll"): "its callers",
    ("blocks/tables.py", "_coll"): "its callers",
    ("features/usage_store.py", "_counted"): "its callers",
    ("features/usage_store.py", "refund"): "the two counters `check_and_record` opens",
    ("features/account_delete.py", "_erase"): "the lists of what is erased",
}


def collections_in_code():
    found = {}
    for o in opened():
        if o.name:
            found.setdefault(o.name, set()).add(o.file)
    return found


def test_the_reader_sees_the_stores():
    found = collections_in_code()
    for known in ("sandy_entries", "sandy_stm", "conversations", "turn_stops",
                  "sandy_voice_enroll", "sandy_photo_files.files", "sandy_firmware",
                  "sandy_task_state", "sandy_task_results", "sandy_boards", "agent_turns"):
        assert known in found, known


def test_no_collection_is_opened_by_a_name_that_cannot_be_read():
    unread = {(o.file, o.function): o.line for o in opened() if o.name is None and not o.index_only}
    new = {w: line for w, line in unread.items() if w not in NAMED_ELSEWHERE}
    assert not new, (f"collections opened by a name only the run knows: {new}; name them by a "
                     "constant, or say in NAMED_ELSEWHERE where the name is read")
    assert not set(NAMED_ELSEWHERE) - set(unread), "NAMED_ELSEWHERE names places that are gone"


def test_every_collection_is_erased_or_excused():
    found = collections_in_code()
    erased = erased_collections()
    unclassified = {n: sorted(w) for n, w in found.items()
                    if n not in erased and n not in ad.NOT_ERASED}
    assert not unclassified, (
        f"collections nobody decided about on account deletion: {unclassified} — erase "
        "them in account_delete.py or add them to NOT_ERASED with the reason")
    assert not set(erased) & set(ad.NOT_ERASED)
    assert all(reason.strip() for reason in ad.NOT_ERASED.values())


def test_nothing_is_erased_that_the_code_no_longer_opens():
    gone = set(erased_collections()) - set(collections_in_code())
    assert not gone, f"the deletion lists name collections nothing opens: {sorted(gone)}"


def test_no_excuse_outlives_its_collection():
    stale = set(ad.NOT_ERASED) - set(collections_in_code())
    assert not stale, f"NOT_ERASED names collections nothing opens: {sorted(stale)}"
