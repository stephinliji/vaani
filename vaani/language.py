"""Work out which language the caller used, from the words they said.

Malayalam and Hindi have their own scripts, so counting letters is fast, free and
reliable. The word lists only help when Malayalam or Hindi is typed in English letters.
"""

import re

ROMAN_MALAYALAM = set(
    "njan njaan enikku enikk enik ente entha enthokke enthu ningal venam veno vendi undo und alla athe "
    "sheri cheyyan cheyyanam joli joliku jolikku apekshikkanam ethra evide engane parayu ariyanam "
    "aanu aano illa mathi nale innu kazhinju varsham pattumo kittumo".split()
)
ROMAN_HINDI = set(
    "mujhe mera meri mere hai hain kya kaise kitna kitne chahiye karna karni naukri nahi nahin haan "
    "main mein aap ka ke ki ko liye saal kal aaj batao bataiye kab kahan".split()
)

NAMES = {
    "ml": "Malayalam",
    "en": "English",
    "hi": "Hindi",
    "ml-en": "Malayalam mixed with English",
    "hi-en": "Hindi mixed with English",
}


def detect(text: str) -> str | None:
    """Return ml, en, hi, ml-en or hi-en. None means there were no words to judge."""
    malayalam = re.findall(r"[\u0D00-\u0D7F]+", text)
    hindi = re.findall(r"[\u0900-\u097F]+", text)
    latin = re.findall(r"[a-z]+", text.lower())

    if malayalam or hindi:
        base = "ml" if len(malayalam) >= len(hindi) else "hi"
        return f"{base}-en" if latin else base
    if not latin:
        return None

    ml_hits = sum(word in ROMAN_MALAYALAM for word in latin)
    hi_hits = sum(word in ROMAN_HINDI for word in latin)
    hits = max(ml_hits, hi_hits)
    # One matching word can be chance ("main" is also English), so ask for more
    # evidence in longer sentences.
    if hits >= 2 or (hits == 1 and len(latin) <= 2):
        base = "ml" if ml_hits >= hi_hits else "hi"
        return base if hits == len(latin) else f"{base}-en"
    return "en"
