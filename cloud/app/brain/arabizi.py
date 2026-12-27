"""Arabic written in English letters («shu akhbarek», "ana ta3ban"): told from English, so it is
answered in Arabic (`lang.of`). A message is one when a word of it is no English word but is one of
these, and most of what it says is.
"""

from __future__ import annotations

import re

# A digit where Arabic has a letter English has not: 3 for ع, 7 for ح, 2 for ء, 5 for خ.
_DIGIT = re.compile(r"(?=[a-z]*[2375])(?!\d+(?:st|nd|rd|th|am|pm|d|g|k|m|h|s|x|kg|km|cm|gb|mb|min|days?|x\d+)$)"
                    r"(?:[a-z]{2,}[2375]+[a-z]*|[a-z][2375][a-z]+|[375][a-z]{2,})")
_NOT_HIS = re.compile(r"(?:mp|co|h|b|r|u|c|web|covid|iphone|ps|xbox|gpt|v|usb|type|gate|room|day|week|level|part|page|step|top|no|q)\d+[a-z]?|b2[bc]|[a-z]2[a-z]|7up|3ds?|5g")
_WORDS = re.compile(
    r"shu+|sho+|shou|keef(?:ak|ek|ik|kom)?|kif(?:ak|ek|ik|kom)?|a?khbar(?:ak|ek|ik|kom)|an[ae]|ent[aei]|int[aei]|bed+[iy]|bid+[iy]|bad+[iey]|"
    r"bed+(?:ak|ek|ik)|mish|mesh|mush|wen|wein|wain|ween|lesh|leish|laish|hal+a[2q]?|yal+a|habib(?:i|ti|ty)|shukran|mar[7h]aba|salam|"
    r"saba[7h]|k?teer|kt[ie]r|emta|imta|bukra|bokra|lyom|elyom|el[- ]?yom|wal+a(?:h|hi)?|insh?al+ah?|hamd[ui]l+[ai]h|tamam|tayeb|tayib|"
    r"mni7|mnee7|mneeh|zahgan|ta3ban|taaban|jo3an|juaan|sa3a|shway|shwaya|3shan|ashan|3an|mneha|aywa|eh|la2|lah|mafi|fee|sho2|dakhil(?:ak|ek)|"
    r"tzakkar(?:ini)?|zakrini|zakkrini|sajjli|sajli|dhifi|deefi|7utti|hutti|imsa7i|sakri|sakkri|shaghli|taf+i")
# Said in both, or English words too: they count beside one of the above, never alone.
_BESIDE = re.compile(r"ana|ane|salam|mesh|el|al|w|wa|fi|ma|la|bi|min|mn|ya|3a|3ala|ala|3al|bel|bil|lal|hala|shi|she|sandy|a3mel|kol|kul|kil|yom|bas|bs|kaman|ok|okay|men|eh|fee")


def is_it(text: str) -> bool:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    his = [w for w in words if _WORDS.fullmatch(w) or (_DIGIT.fullmatch(w) and not _NOT_HIS.fullmatch(w))]
    sure = [w for w in his if not _BESIDE.fullmatch(w)]
    beside = [w for w in words if w not in his and _BESIDE.fullmatch(w)]
    return bool(sure) and 2 * (len(his) + len(beside)) >= len(words)
