"""A row is chosen by whole words: «تمر» is never «تمرين». Part of a word is a guess, asked about."""
import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import items
from app.brain import tools
from app.brain.ctx import TurnCtx
from app.brain.matching import match_rows
from app.utils.user_profiles import active_user_profile_context


def _found(said, *names):
    m = match_rows(said, [{"id": n, "text": n} for n in names])
    return (m["row"] or {}).get("id"), m.get("tier")


@pytest.mark.parametrize("said, name", [("تمر", "تمرين الصدر"), ("car", "birthday card"), ("حل", "حليب"), ("جبن", "جبنة")])
def test_part_of_a_word_is_only_a_guess(said, name):
    assert _found(said, name) == (name, "fuzzy")


@pytest.mark.parametrize("said, name", [
    ("الحليب", "حليب قليل الدسم"), ("خبز", "حليب وخبز"), ("الجيم", "روح بالجيم"), ("سيارة", "زيت للسيارة"),
    ("الجيم", "روح عالجيم"), ("كتاب", "رجّع كتابي"), ("car", "wash the cars"), ("قليل الدسم", "حليب قليل الدسم"), ("٥", "موعد 5"), ("milk", "Milk, 2 bottles")])
def test_whole_words_still_find_it(said, name):
    assert _found(said, name, "إشي تاني") == (name, "contained")


def test_the_whole_word_wins_over_a_longer_word():
    assert _found("تمر", "تمرين", "اشتري تمر") == ("اشتري تمر", "contained")


def test_deleting_dates_never_deletes_the_workout(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        workout = items.add("shopping", "تمرين")
        out = tools.execute("list_delete", {"list": "shopping", "match_text": "تمر"}, TurnCtx(user_id="userA"))
        assert not out["ok"] and items.get(workout) is not None
