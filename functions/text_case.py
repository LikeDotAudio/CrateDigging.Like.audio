"""
Smart Title Case for song titles, artists and albums that arrive in ALL CAPS (radio playlogs).

    smart_title("SHINE ON YOU CRAZY DIAMOND")        -> "Shine On You Crazy Diamond"
    smart_title("THE BALLAD OF JOHN AND YOKO")       -> "The Ballad of John and Yoko"
    smart_title("DON'T STOP ME NOW (LIVE AT WEMBLEY)") -> "Don't Stop Me Now (Live at Wembley)"
    smart_title("MARVIN GAYE FEAT. TAMMI TERRELL")   -> "Marvin Gaye feat. Tammi Terrell"
    smart_title("AC/DC"), smart_title("M.I.A."), smart_title("DJ SHADOW") -> "AC/DC", "M.I.A.", "DJ Shadow"

Only text with no lowercase letters is changed, so properly cased text is never touched.
"""
import re

# lowercase mid-title (but not "on", "up", "over", "off" — in song titles they are usually adverbs: "Shine On")
SMALL = {"a", "an", "and", "as", "at", "but", "by", "for", "in", "nor", "of", "or", "the", "to", "vs", "vs.", "via", "n'", "o'"}
FEAT = {"feat", "feat.", "ft", "ft.", "featuring"}   # a capital X is usually part of a name (Lil Nas X)
KEEP_UPPER = {"DJ", "MC", "UK", "USA", "US", "LA", "NYC", "TV", "OK", "EP", "LP", "BBC", "CBC", "ABC", "NBC", "MTV", "AC/DC",
              "R&B", "UB40", "U2", "INXS", "MGMT", "ELO", "TLC", "NWA", "REM", "R.E.M.", "BTS", "ABBA", "KISS", "AJR", "UFO",
              "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII", "XIII", "XX", "XXX", "HMLTD", "SZA", "PNL", "YMCA",
              "DNA", "USSR", "NASA", "FM", "AM", "CD", "DVD", "MP3", "HQ", "ID", "NY", "DC", "PM", "OG", "BC", "AD", "MGK",
              "LSD", "SOS", "DMX", "KRS", "EPMD", "RZA", "GZA", "ASAP", "A$AP", "NSYNC", "NERD", "N.E.R.D.", "B.O.B", "T.I.",
              "UK.", "TKO", "VHS", "ATM", "RPM", "BPM", "CCR", "ZZ", "XTC", "OMD", "ELP", "CSN", "CSNY", "MFSB", "KC"}


def _cap_part(p):
    """Capitalise one hyphen/slash-free chunk: o'brien -> O'Brien, mccartney -> McCartney, don't -> Don't."""
    if not p:
        return p
    low = p.lower()
    m = re.match(r"^([od])'([a-z]{2,})$", low)              # O'Brien, D'Angelo
    if m:
        return m.group(1).upper() + "'" + m.group(2).capitalize()
    m = re.match(r"^(mc)([a-z]{3,})$", low)                  # McCartney, McLean (not "Mc" alone)
    if m:
        return "Mc" + m.group(2).capitalize()
    i = next((k for k, ch in enumerate(low) if ch.isalpha()), None)   # skip leading quotes / brackets
    if i is None:
        return p
    return low[:i] + low[i].upper() + low[i + 1:]


def _word(w, first, last):
    core = w.strip("()[]{}\"'“”‘’,:;!?")
    if not core:
        return w
    if any(ch.islower() for ch in core):        # already-cased bits ("ft.", "feat.") stay as they are
        return w.lower() if core.lower() in FEAT else w
    if core.upper() in KEEP_UPPER or re.fullmatch(r"(?:[A-Z]\.){2,}[A-Z]?\.?", core):   # acronyms, M.I.A.
        return w
    if re.search(r"\d", core) and re.fullmatch(r"[A-Z0-9\-]+", core) and len(core) <= 5:  # B52, U2-ish codes
        return w
    low = core.lower()
    if low in FEAT:
        return w.replace(core, low)
    if low in SMALL and not first and not last:
        return w.replace(core, low)
    out = "-".join("/".join(_cap_part(s) for s in seg.split("/")) for seg in w.lower().split("-"))
    return out


def smart_title(s):
    """Title-case text that is ALL CAPS; anything with lowercase letters is returned unchanged."""
    if not s or not isinstance(s, str):
        return s
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 2:
        return s
    # ALL CAPS apart from joining words ("ft.", "feat.", "x", "with", "vs"): "JUSTICE ft.TAME IMPALA", "DRAKE feat. RIHANNA"
    rest = re.sub(r"(?<![^\W\d_])(ft|feat|featuring|x|with|vs)\.?(?![^\W\d_])", " ", s)
    rest_letters = [c for c in rest if c.isalpha()]
    if len(rest_letters) < 2 or any(c.islower() for c in rest_letters):
        return s
    s = re.sub(r"\b(ft|feat|FT|FEAT)\.(?=\S)", r"\1. ", s)   # "ft.TAME" -> "ft. TAME"
    words = s.split(" ")
    out = []
    for i, w in enumerate(words):
        # a word right after "(" , ":" or " - " starts a new phrase
        starts = i == 0 or w.startswith(("(", "[", "\"", "“")) or (out and out[-1].endswith((":", "-", "–", "/")))
        out.append(_word(w, starts, i == len(words) - 1))
    return " ".join(out)


if __name__ == "__main__":
    for t in ["SHINE ON YOU CRAZY DIAMOND", "THE BALLAD OF JOHN AND YOKO", "DON'T STOP ME NOW (LIVE AT WEMBLEY)",
              "MARVIN GAYE FEAT. TAMMI TERRELL", "AC/DC", "M.I.A.", "DJ SHADOW", "PAUL MCCARTNEY", "SINEAD O'CONNOR",
              "NEW PORNOGRAPHERS, PHIL PALAZZOLO, JOHN COLLINS, NEWMAN, A. C", "THE BIRD (SINGLE) (CLEAN VERSION)",
              "ANDERSON .PAAK", "BLINK-182", "WHO'S GONNA", "ROCK-N-ROLL HIGH SCHOOL", "Already Fine Case", "U2", "SEXUAL HEALING",
              "MY RIGHTS VERSUS YOURS", "HOLD DOWN THE FORT", "A TRIBE CALLED QUEST", "SIMON & GARFUNKEL", "THE KING OF LIMBS"]:
        print(f"{t!r:60} -> {smart_title(t)!r}")
