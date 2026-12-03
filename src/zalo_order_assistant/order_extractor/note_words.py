"""Acknowledgements that are not worth a note on the order (spec v4 N6). Pure functions, no I/O.

"dạ", "ok chị", "vâng ạ", "cảm ơn chị nhiều ạ", or only emoji: as notes they would fill every kitchen row with
"✎ dạ". A message with any other word ("em chuyển khoản rồi") is a note. Words match as written, or fully without
diacritics.
"""

from __future__ import annotations

import re

from zalo_order_assistant.order_extractor.day_words import plain

_ACK = (
    "dạ", "vâng", "ok", "oke", "okie", "okay", "ừ", "uh", "ừm", "ạ", "ak", "ah", "nhé", "nhe", "nha", "rồi",
    "cảm", "cám", "ơn", "nhiều", "thanks", "thank", "tks", "thx", "nhiu",
    # honorifics (spec v3 V6), and their short forms
    "chị", "anh", "em", "cô", "chú", "bác", "bà", "ông", "bạn", "c", "a", "e",
)  # fmt: skip
ACK_WORDS = frozenset(_ACK)
_ACK_PLAIN = frozenset(plain(w) for w in _ACK)


def _is_ack(t: str) -> bool:
    # A plain form only matches a word written with no diacritics at all: "Có ạ" (yes) and "bận ạ" (busy) are
    # answers, though plain "co" and "ban" are also "cô" and "bạn".
    return t in ACK_WORDS or (t == plain(t) and t in _ACK_PLAIN)


def ack_only(text: str) -> bool:
    """Only acknowledgement words, honorifics, punctuation and emoji (or nothing at all)."""
    return all(_is_ack(t) for t in re.findall(r"\w+", text.lower()))
