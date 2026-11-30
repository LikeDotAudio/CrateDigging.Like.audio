"""One song key: normalised "artist::title".

Matches the Download Cart's historical _key() exactly (lower case, punctuation dropped, whitespace
collapsed), so existing cart rows and the master-CSV index agree. Other modules keep their own
normalisers for now (audit B-14); new code should use song_key().
"""
import re

_PUNCT = re.compile(r"[^\w\s]")
_SPACE = re.compile(r"\s+")


def norm_part(s):
    return _SPACE.sub(" ", _PUNCT.sub("", (s or "").lower())).strip()


def song_key(artist, title):
    return f"{norm_part(artist)}::{norm_part(title)}"
