"""
One set of rules for "is this the same song / the same artist?", used everywhere: the library (library_view), World Charts,
the chart Venn, the publish build and the host cron. Plain Python (no pandas, no Flask), so the host can run it too.
"""
import re

HONORIFICS = None
_akey_cache = {}


def norm(s):
    s = str(s or "").lower()
    s = re.sub(r"^(the|a|an)\s+", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def person_key(name):
    """'Greene, Robert' / 'Robert Greene' / 'Dr. Robert Greene PhD' -> 'greenerobert' (sorted words)."""
    from functions.spoken.audible_library import person_key as pk
    return pk(name)


def artist_key(name):
    """One key per person/band: 'Greene, Robert' = 'Robert Greene' = 'Dr. Robert Greene PhD'; 'The Beatles' = 'Beatles'."""
    k = _akey_cache.get(name)
    if k is None:
        k = person_key(re.sub(r"^(the|a|an)\s+", "", str(name or "").strip(), flags=re.I)) or norm(name)
        _akey_cache[name] = k
    return k


def tnorm(t):
    """A title for matching: '(feat …)', '(Remastered)', '(Live)' and punctuation dropped."""
    t = re.sub(r"\s*[\(\[].*?(feat|ft\.|with|remaster|version|edit|live).*?[\)\]]", "", str(t or ""), flags=re.I)
    return re.sub(r"[^\w]+", "", t.lower())


_NOISE = re.compile(r"\s*[\(\[][^\)\]]*(official|video|audio|lyric|visuali[sz]er|music|mv|m/v|hd|4k)[^\)\]]*[\)\]]", re.I)
_SPLIT_ARTIST = re.compile(r",| & | and | x | × | feat\.? | ft\.? | with | vs\.? ", re.I)


def clean_title(title):
    t = _NOISE.sub("", str(title or ""))
    t = t.split(" | ")[0]
    t = re.sub(r"\s+-\s+(official|lyric|audio).*$", "", t, flags=re.I)
    return t.strip()


def chart_song_key(artist, title):
    """The same recording on different charts (the chart Venn): main artist + clean title."""
    main = _SPLIT_ARTIST.split(str(artist or ""))[0].strip()
    return artist_key(main) + "|" + tnorm(clean_title(title))
