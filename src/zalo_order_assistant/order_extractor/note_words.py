"""Acknowledgements that are not worth a note on the order (spec v4 N6). Pure functions, no I/O.

"dạ", "ok chị", "vâng ạ", "cảm ơn chị nhiều ạ", or only emoji: as notes they would fill every kitchen row with
"✎ dạ". A message with any other word ("em chuyển khoản rồi") is a note. Words match with or without diacritics.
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
ACK_WORDS = frozenset(_ACK) | frozenset(plain(w) for w in _ACK)


def ack_only(text: str) -> bool:
    """Only acknowledgement words, honorifics, punctuation and emoji (or nothing at all)."""
    return all(t in ACK_WORDS or plain(t) in ACK_WORDS for t in re.findall(r"\w+", text.lower()))
