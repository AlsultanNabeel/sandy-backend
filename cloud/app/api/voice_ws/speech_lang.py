"""On a call she speaks Arabic or English, nothing else.

Gemini Live's native-audio models choose the language of a reply by themselves, from what
they heard: a weak or noisy voice was heard as Spanish or Chinese and answered in it (Dec
2026). Three layers, none of them a model call:

- `LANGUAGE_CODE`: `speech_config.language_code`, the user's language. Google documents
  that the native-audio models choose their language by themselves and do not take this
  setting; it is sent for a model that does, and a model that refuses it is dialled again
  without it (`session._config_for`).
- `RULE`: the head of the call's instruction, in both languages.
- `is_foreign`: her transcript, read at the end of each turn. A reply in a third language
  is logged, and the next turn is steered back with `steer` (a context note, no reply of
  its own). His words are kept as they were heard.
"""
from __future__ import annotations

import re

from app.brain import lang

# The language code each of the call's languages is sent as.
LANGUAGE_CODE = {lang.AR: "ar-XA", lang.EN: "en-US"}

RULE = (
    "قاعدة اللغة بالمكالمة (فوق كل إشي): احكي بس عربي أو إنجليزي، باللغة اللي بيحكيها هو، "
    "والعربي هو الأساس. إذا الكلام ما كان واضح أو حسّيتيه بلغة تانية، ردّي بالعربي "
    "واطلبي منه يعيد، وأبداً ما تردّي بأي لغة تانية.\n"
    "Call language rule (above all else): speak only Arabic or English, in the language he "
    "speaks, Arabic by default. If what you heard is unclear or seems to be another "
    "language, answer in Arabic and ask him to repeat; never answer in any other language."
)

_STEER = {
    lang.AR: ("[ملاحظة النظام] ردّك الأخير ما كان بالعربي ولا بالإنجليزي. من هلّق ردّي "
              "بالعربي، أو بالإنجليزي إذا حكى إنجليزي، وإذا ما فهمتِ اطلبي منه بالعربي يعيد. "
              "System note: reply in Arabic."),
    lang.EN: ("[System note] Your last reply was in neither Arabic nor English. From now on "
              "reply in English, or in Arabic if he speaks Arabic; if you did not understand, "
              "ask him in English to repeat."),
}

# Arabic in all its Unicode blocks; anything else that is a letter and not plain Latin is a
# third language (CJK, Cyrillic, Greek, Hebrew, Devanagari, accented Latin...).
_ARABIC = re.compile("[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
# Plain-letter words that are common in Spanish, French, German, Italian or Portuguese and
# are no English word: a reply of them without accents is still not English.
_NOT_ENGLISH = frozenset((
    "que", "los", "las", "por", "para", "una", "pero", "como", "esta", "hola", "gracias",
    "muy", "bien", "usted", "puedo", "tengo", "estoy", "puede", "eres", "soy", "claro",
    "bonjour", "merci", "vous", "nous", "avec", "pour", "oui", "je", "suis", "ich", "und",
    "nicht", "ist", "bitte", "danke", "grazie", "ciao", "sono", "obrigado", "voce",
))
# The share of a text's words in a third language that makes it that language: a name or
# a borrowed word («café», «Müller») in an Arabic or English sentence does not.
_FOREIGN_SHARE = 0.3
# Spanish's opening marks are in no Arabic or English sentence.
_SPANISH_MARKS = re.compile("[¿¡]")


def _foreign_word(word: str) -> bool:
    if word.isascii():
        return word.lower() in _NOT_ENGLISH
    return not _ARABIC.search(word)


def is_foreign(text: str) -> bool:
    """The text is in neither Arabic nor English (a transcript, his or hers)."""
    text = text or ""
    words = _WORD.findall(text)
    if not words:
        return bool(_SPANISH_MARKS.search(text))
    foreign = sum(1 for w in words if _foreign_word(w))
    if _SPANISH_MARKS.search(text):
        foreign += 1
    return foreign / len(words) >= _FOREIGN_SHARE


def steer(language: str) -> str:
    """The context note that brings her next reply back to his language."""
    return _STEER[lang.EN if language == lang.EN else lang.AR]
