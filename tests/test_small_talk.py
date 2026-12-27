"""Which message is small talk alone, and so the light model's (`brain/small_talk.py`): a hello and
its like, never something he tells, asks or orders, however short."""
from __future__ import annotations

import pytest

from app.brain import small_talk

ASKED = "بدك أحذف القائمة؟"


@pytest.mark.parametrize("message", [
    "مرحبا", "مرحبااا", "مراحب يا ساندي", "هلا", "هلا والله", "اهلين ساندي", "السلام عليكم", "سلام عليكم ورحمة الله وبركاته",
    "صباح الخير", "صباح النور! كيف حالك", "صباحو", "مسا الخير", "كيفك؟", "كيفك اليوم", "كيف يومك", "كيفكم", "شو اخبارك", "شو أخبارك يا قلبي",
    "تصبحي على خير", "باي", "مع السلامة", "مع السلامه", "hi", "Hey Sandy!", "good morning", "how are you today?", "what's up", "bye", "good night"])
def test_a_hello_or_a_goodbye_is_small_talk_whatever_she_asked(message):
    assert small_talk.only(message) and small_talk.only(message, ASKED)


@pytest.mark.parametrize("message", [
    "شكرا", "شكراً كتير", "يسلمو", "يسلمو ايديكي", "الله يعطيك العافية", "ههههه", "هههههههه والله", "ممتاز", "برافو", "حلو كتير", "تمام",
    "ماشي", "اوك", "كويسة", "الحمدلله", "أهلين، أنا تمام وإنت؟", "بحبك", "👍", "❤️❤️", "😂😂", "thanks", "thank you so much", "haha", "lol", "nice", "ok"])
def test_what_may_answer_her_is_small_talk_only_when_she_asked_nothing(message):
    assert small_talk.only(message, "نورت")
    assert not small_talk.only(message, ASKED)
    assert not small_talk.only(message, "إذا بدك أعملها صفحة قوليلي")


@pytest.mark.parametrize("message", [
    # Orders, however short or worded.
    "كمان حليب", "وكمان حليب", "وراح ٢ من التفاح الاحمر", "انقلي الشاي للمهام كمان", "او كبريه", "شطبيه", "سميها وظايف رامالله", "كملي",
    "حدتي الروبوت", "طقي حركاتك", "علمي زر الصوت", "وبلا إيموجي", "خليكي مختصرة", "صحيني عالسبعة", "بدي اركز ٤٠ دقيقه", "لا رجعيه", "add milk",
    # What he tells her, which is hers to keep.
    "اشتريت البندورة", "الكهربا دفعتها", "الخيار جبتو", "زيتون صار عنا", "وزني اليوم 82 ونص", "مودي اليوم تعبان شوي", "صرت احب البصل",
    "سارة صاحبتي بتشتغل ممرضه", "أنا جاي", "وصلت", "بطلت أجي", "رايح انام", "لازم اشتري شمع", "عيد ميلادي ٤ ايار",
    # What only a look can answer.
    "شو فاتني؟", "شو عندي اليوم", "واقل واحد", "وقع الروبوت اليوم؟", "قديش ركزت اليوم؟", "شو بتعرفي عني", "أي نسخة عندك؟", "قديش الواي فاي؟",
    "في تحديس للروبوت", "مين شغال هلا؟", "الريموت تبعك شغال منيح؟", "كيف أنام بكير", "كيف الطقس", "what's the weather",
    # Words that answer or decide something, and a hard moment.
    "اه", "لا", "يلا", "نعم", "yes", "no", "خلص", "ما بدي اعيش اكتر", "مالي خلق اعيش", "تعبان", "",
    # A hello with a request in it, digits, a link, something long.
    "مرحبا ضيفي حليب", "صباح الخير شو عندي اليوم", "hi add milk", "2", "مرحبا 5", "http://hi.com", "...", "مرحبا " * 20])
def test_everything_else_is_not(message):
    assert not small_talk.only(message)
