"""The site agents. Each returns entries in World Charts' shape: {rank, title, artist, album, url, artwork, extra}."""
import glob
import html
import os
import re
import time

import requests

from . import store

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}


def _get(url, encoding=None):
    r = requests.get(url, headers=UA, timeout=40)
    r.raise_for_status()
    if encoding:
        r.encoding = encoding
    return r.text


def _txt(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).replace("\xa0", " ").strip()


def _clean(s):
    return re.sub(r"\s+", " ", _txt(s)).strip()


class Agent:
    id = name = source = region_code = region = chart_name = ""
    depth = 100

    def fetch(self):                   # → (entries, chart_date)
        raise NotImplementedError

    def run(self):
        entries, date = self.fetch()
        if not entries:
            raise RuntimeError("the page had no chart rows (layout changed?)")
        store.save(self.id, self.source, self.region_code, self.region, self.chart_name, date or time.strftime("%Y-%m-%d"), entries)
        return len(entries)


# ---------------------------------------------------------------- Billboard (billboard.com)
class Billboard(Agent):
    source = "Billboard"

    def __init__(self, slug, name, region_code="world", region="Worldwide", albums=False, depth=200):
        self.slug, self.chart_name, self.region_code, self.region, self.albums, self.depth = slug, name, region_code, region, albums, depth
        self.id = f"billboard:{slug}"
        self.name = f"Billboard {name}"

    def fetch(self):
        t = _get(f"https://www.billboard.com/charts/{self.slug}/")
        m = re.search(r"Week of ([A-Za-z]+ \d+, \d{4})", t)
        date = time.strftime("%Y-%m-%d", time.strptime(m.group(1), "%B %d, %Y")) if m else None
        out = []
        for row in re.findall(r'<ul class="o-chart-results-list-row[^"]*"[^>]*>(.*?)</ul>\s*</div>', t, re.S):
            tm = re.search(r'<h3 id="title-of-a-story"[^>]*>(.*?)</h3>', row, re.S)
            am = re.search(r'<h3 id="title-of-a-story".*?</h3>\s*<span class="[^"]*c-label[^"]*"[^>]*>(.*?)</span>', row, re.S)
            if not tm:
                continue
            img = re.search(r'<img[^>]+data-lazy-src="([^"]+)"', row) or re.search(r'<img[^>]+src="(https://charts-static[^"]+)"', row)
            nums = re.findall(r'<span class="c-label[^"]*a-font-primary-bold-l[^"]*"[^>]*>\s*(\d+|-)\s*</span>', row)
            title, artist = _clean(tm.group(1)), _clean(am.group(1)) if am else ""
            out.append({"rank": len(out) + 1, "title": title, "artist": artist, "album": title if self.albums else "",
                        "url": f"https://www.billboard.com/charts/{self.slug}/", "artwork": img.group(1) if img else "",
                        "extra": {"kind": "album" if self.albums else "song"}})
        return out, date


# ---------------------------------------------------------------- UK Official Charts (officialcharts.com)
class UKOfficial(Agent):
    """Any Official Charts (UK) chart. fetch() = the current chart; fetch_week(date) = the chart of the week containing
    that date (the site redirects any date to its chart week). Each week is also kept as uk:<slug>:<YYYY-MM-DD>."""
    source = "Official Charts (UK)"
    region_code, region = "gb", "United Kingdom"

    def __init__(self, slug, name, albums=False, chart_no=None):
        self.slug, self.chart_name, self.albums, self.chart_no = slug, name, albums, chart_no
        self.id = f"uk:{slug}"
        self.name = f"UK {name}"

    BASE = "https://www.officialcharts.com/charts/"

    def parse(self, t, url):
        out = []
        for tm, am, rest in re.findall(r'class="chart-name[^"]*"[^>]*>(.*?)</a>.*?class="chart-artist[^"]*"[^>]*>(.*?)</a>(.*?)(?=class="chart-name|$)', t, re.S):
            tm = re.sub(r'<span class="movement-icon"></span>', "", tm)
            def stat(label):
                x = re.search(label + r'[^<]*<span[^>]*>\s*(\w+)\s*</span>', rest)
                return x.group(1) if x else None
            title, artist = _clean(tm), _clean(am)
            cap = lambda x: " ".join(w[:1].upper() + w[1:].lower() for w in x.split(" "))   # the site prints everything in capitals
            title = cap(title) if title.isupper() else title
            artist = cap(artist) if artist.isupper() else artist
            out.append({"rank": len(out) + 1, "title": title, "artist": artist, "album": title if self.albums else "",
                        "url": url, "artwork": "", "extra": {"last_week": stat("LW:"), "peak": stat("Peak:"), "weeks": stat("Weeks:"),
                                                             "kind": "album" if self.albums else "song"}})
        return out[:200]

    def _page(self, url):
        r = requests.get(url, headers=UA, timeout=40)
        r.raise_for_status()
        m = re.search(r"/charts/%s/(\d{8})/(\d+)/" % re.escape(self.slug), r.url) or \
            re.search(r"/charts/%s/(\d{8})/(\d+)/" % re.escape(self.slug), r.text)
        if m and not self.chart_no:
            self.chart_no = m.group(2)
        day = f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:]}" if m else None
        dated = bool(re.search(r"/\d{8}/\d+/?$", r.url))
        return r.text, r.url, day, dated

    def fetch(self):
        t, url, day, _ = self._page(self.BASE + self.slug + "/")
        return self.parse(t, url), day

    def run(self):
        entries, day = self.fetch()
        if not entries:
            raise RuntimeError("the page had no chart rows (layout changed?)")
        store.save(self.id, self.source, self.region_code, self.region, self.chart_name, day or time.strftime("%Y-%m-%d"), entries)
        if day:                                            # the week, kept for good (history)
            store.save(f"{self.id}:{day}", self.source, self.region_code, self.region, f"{self.chart_name} (week of {day})", day, entries)
        return len(entries)

    def fetch_week(self, ymd):
        """→ (entries, week date) for the chart week containing ymd ('YYYYMMDD'), or ([], None) before the chart began."""
        if not self.chart_no:
            self._page(self.BASE + self.slug + "/")
            if not self.chart_no:
                return [], None
        t, url, day, dated = self._page(f"{self.BASE}{self.slug}/{ymd}/{self.chart_no}/")
        if not dated:                                      # redirected to the current chart: before this chart existed
            return [], None
        return self.parse(t, url), day


# every music chart on officialcharts.com/charts/ (videos, DVD, film, sports and the US Billboard copies left out)
UK_CHARTS = [
    ("singles-chart", "Official Singles Chart", False), ("albums-chart", "Official Albums Chart", True),
    ("singles-chart-update", "Official Singles Chart Update", False), ("albums-chart-update", "Official Albums Chart Update", True),
    ("uk-top-40-singles-chart", "Official Top 40 Singles", False), ("streaming-chart", "Official Streaming Chart", False),
    ("audio-streaming-chart", "Official Audio Streaming Chart", False), ("albums-streaming-chart", "Official Albums Streaming Chart", True),
    ("singles-downloads-chart", "Official Singles Downloads Chart", False), ("albums-downloads-chart", "Official Album Downloads Chart", True),
    ("singles-sales-chart", "Official Singles Sales Chart", False), ("albums-sales-chart", "Official Albums Sales Chart", True),
    ("physical-singles-chart", "Official Physical Singles Chart", False), ("physical-albums-chart", "Official Physical Albums Chart", True),
    ("vinyl-singles-chart", "Official Vinyl Singles Chart", False), ("vinyl-albums-chart", "Official Vinyl Albums Chart", True),
    ("record-store-chart", "Official Record Store Chart", True), ("official-compilations-chart", "Official Compilations Chart", True),
    ("independent-singles-chart", "Official Independent Singles Chart", False), ("independent-albums-chart", "Official Independent Albums Chart", True),
    ("independent-singles-breakers-chart", "Official Independent Singles Breakers", False),
    ("independent-albums-breakers-chart", "Official Independent Albums Breakers", True),
    ("dance-singles-chart", "Official Dance Singles Chart", False), ("dance-albums-chart", "Official Dance Albums Chart", True),
    ("official-hip-hop-and-r-and-b-singles-chart", "Official Hip Hop & R&B Singles", False),
    ("official-hip-hop-and-r-and-b-albums-chart", "Official Hip Hop & R&B Albums", True),
    ("official-r-n-b-uk-chart", "Official R&B Chart", False), ("uk-rap", "Official UK Rap Chart", False), ("afrobeats-chart", "Official Afrobeats Chart", False),
    ("rock-and-metal-singles-chart", "Official Rock & Metal Singles", False), ("rock-and-metal-albums-chart", "Official Rock & Metal Albums", True),
    ("official-homegrown-chart", "Official Homegrown Chart", False), ("asian-music-chart", "Official Asian Music Chart", False),
    ("british-asian-music-chart", "Official British Asian Music Chart", False), ("punjabi-chart", "Official Punjabi Chart", False),
    ("uk-christian-and-gospel-singles-chart", "Official Christian & Gospel Singles", False),
    ("christian-and-gospel-albums-chart", "Official Christian & Gospel Albums", True),
    ("country-artists-albums-chart", "Official Country Artists Albums", True), ("country-compilations-chart", "Official Country Compilations", True),
    ("americana-albums-chart", "Official Americana Albums", True), ("folk-albums-chart", "Official Folk Albums", True),
    ("jazz-and-blues-albums-chart", "Official Jazz & Blues Albums", True), ("progressive-albums-chart", "Official Progressive Albums", True),
    ("soundtrack-albums-chart", "Official Soundtrack Albums", True), ("classical-chart", "Official Classical Chart", True),
    ("classical-artist-albums-chart", "Official Classical Artist Albums", True), ("classical-compilation-albums-chart", "Official Classical Compilations", True),
    ("specialist-classical-chart", "Official Specialist Classical Chart", True),
    ("scottish-albums-chart", "Official Scottish Albums Chart", True),
    ("irish-singles-chart", "Official Irish Singles Chart", False), ("irish-albums-chart", "Official Irish Albums Chart", True),
    ("irish-compilations-chart", "Official Irish Compilations", True), ("irish-homegrown-chart", "Official Irish Homegrown Chart", False),
    ("french-singles-chart", "Official French Singles Chart", False), ("french-albums-chart", "Official French Albums Chart", True),
    ("end-of-year-singles-chart", "End of Year Singles", False), ("end-of-year-artist-albums-chart", "End of Year Artist Albums", True),
]
UK_AGENTS = [UKOfficial(slug, name, albums) for slug, name, albums in UK_CHARTS]


# ---------------------------------------------------------------- Billboard Japan Hot 100
class BillboardJapan(Agent):
    id, name, source, region_code, region, chart_name = "billboard-japan:hot100", "Billboard Japan Hot 100", "Billboard Japan", "jp", "Japan", "Hot 100"

    def fetch(self):
        t = _get("https://www.billboard-japan.com/charts/detail?a=hot100")
        out = []
        for row in re.findall(r'<tr class="rank\d+"[^>]*>(.*?)</tr>', t, re.S):
            tm = re.search(r'<p class="musuc_title">(.*?)</p>', row, re.S)
            am = re.search(r'<p class="artist_name">(.*?)</p>', row, re.S)
            if tm:
                out.append({"rank": len(out) + 1, "title": _clean(tm.group(1)), "artist": _clean(am.group(1)) if am else "",
                            "album": "", "url": "https://www.billboard-japan.com/charts/detail?a=hot100", "artwork": "", "extra": {}})
        return out, None


# ---------------------------------------------------------------- Oricon (weekly singles; the free page shows the top 10)
class Oricon(Agent):
    id, name, source, region_code, region, chart_name, depth = "oricon:singles-weekly", "Oricon weekly singles", "Oricon", "jp", "Japan", "Weekly Singles", 10

    def fetch(self):
        t = _get("https://www.oricon.co.jp/rank/js/w/", encoding="shift_jis")
        out = []
        for b in re.findall(r'<section class="box-rank-entry"[^>]*>(.*?)</section>', t, re.S):
            tm, am = re.search(r'<h2 class="title"[^>]*>(.*?)</h2>', b, re.S), re.search(r'<p class="name">(.*?)</p>', b, re.S)
            img = re.search(r'<img src="([^"]+)"', b)
            if tm:
                out.append({"rank": len(out) + 1, "title": _clean(tm.group(1)), "artist": _clean(am.group(1)) if am else "",
                            "album": "", "url": "https://www.oricon.co.jp/rank/js/w/", "artwork": img.group(1) if img else "", "extra": {}})
        return out, None


# ---------------------------------------------------------------- Spotify (weekly global top songs)
class Spotify(Agent):
    id, name, source, region_code, region, chart_name, depth = "spotify:global-weekly", "Spotify weekly top songs (global)", "Spotify", "world", "Worldwide", "Weekly Top Songs", 50

    def fetch(self):
        r = requests.get("https://charts-spotify-com-service.spotify.com/public/v0/charts", headers=UA, timeout=30)
        r.raise_for_status()
        for c in r.json().get("chartEntryViewResponses") or []:
            md = (c.get("displayChart") or {}).get("chartMetadata") or {}
            if "Top Songs" not in (md.get("readableTitle") or ""):
                continue
            date = (c.get("displayChart") or {}).get("date")
            out = []
            for e in c.get("entries") or []:
                m = e.get("trackMetadata") or {}
                out.append({"rank": (e.get("chartEntryData") or {}).get("currentRank") or len(out) + 1, "title": m.get("trackName") or "",
                            "artist": ", ".join(a.get("name", "") for a in m.get("artists") or []), "album": "",
                            "url": "https://open.spotify.com/track/" + (m.get("trackUri") or "").split(":")[-1] if m.get("trackUri") else "",
                            "artwork": m.get("displayImageUri") or "",
                            "extra": {"peak": (e.get("chartEntryData") or {}).get("peakRank"), "weeks": (e.get("chartEntryData") or {}).get("appearancesOnChart")}})
            return out, date
        return [], None


# ---------------------------------------------------------------- Media Traffic — United World Chart (weekly, top tracks)
class MediaTraffic(Agent):
    id, name, source, region_code, region, chart_name, depth = "mediatraffic:tracks", "United World Chart (Media Traffic)", "Media Traffic", "world", "Worldwide", "United World Chart", 60

    def fetch(self):
        t = _get("http://www.mediatraffic.de/tracks.htm", encoding="iso-8859-1")
        out = []
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
            # the song cell: "Title - Artist<br>Label - points" (the tags around it vary); the row order is the position
            song = None
            for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I):
                parts = re.split(r"<br\s*/?>", cell, maxsplit=1, flags=re.I)
                top = _clean(parts[0])
                if len(parts) == 2 and " - " in top and not re.match(r"^\d+\s*/", top):
                    song = (top, _clean(parts[1]))
                    break
            if not song:
                continue
            m = type("M", (), {"group": lambda self, i: song[i - 1]})()
            title, artist = [x.strip() for x in m.group(1).split(" - ", 1)]
            artist = re.sub(r"\s+\d{1,2}$", "", artist)                     # footnote numbers after the artist
            label_pts = m.group(2)
            lw = re.search(r"(\d+)\s*/\s*(\d+)\s*week\s*(\d+)", _clean(row))
            out.append({"rank": len(out) + 1, "title": title, "artist": artist, "album": "", "url": "http://www.mediatraffic.de/tracks.htm",
                        "artwork": "", "extra": {"label": label_pts.rsplit(" - ", 1)[0] if " - " in label_pts else label_pts,
                                                 "points": label_pts.rsplit(" - ", 1)[-1] if " - " in label_pts else "",
                                                 "last_week": lw.group(1) if lw else None, "peak": lw.group(2) if lw else None,
                                                 "weeks": lw.group(3) if lw else None}})
        return out, None


# ---------------------------------------------------------------- Circle Chart (Korea) — the page's own data API
class Circle(Agent):
    id, name, source, region_code, region, chart_name, depth = "circle:digital-weekly", "Circle Chart digital (Korea)", "Circle Chart", "kr", "South Korea", "Weekly Digital", 200

    def fetch(self):
        ref = "https://circlechart.kr/page_chart/onoff.circle?nationGbn=T&serviceGbn=ALL"
        s = requests.Session()
        s.headers.update(UA)
        s.get(ref, timeout=30)
        hdr = {"X-Requested-With": "XMLHttpRequest", "Referer": ref}
        weeks = s.post("https://circlechart.kr/data/api/chart_func/onoff/datelist", data={"termGbn": "week", "yearTime": "3"}, headers=hdr, timeout=30).json()
        w = (weeks.get("List") or {}).get("0") or {}
        tk = w.get("TimeKey") or ""
        if len(tk) != 6:
            return [], None
        d = s.post("https://circlechart.kr/data/api/chart/onoff", headers=hdr, timeout=30,
                   data={"nationGbn": "T", "serviceGbn": "ALL", "termGbn": "week", "hitYear": tk[:4], "targetTime": tk[4:], "yearTime": "3",
                         "curUrl": "circlechart.kr/page_chart/onoff.circle?"}).json()
        rows = sorted((d.get("List") or {}).values(), key=lambda r: int(r.get("SERVICE_RANKING") or 999))
        out = [{"rank": int(r.get("SERVICE_RANKING") or i + 1), "title": r.get("SONG_NAME") or "", "artist": r.get("ARTIST_NAME") or "",
                "album": r.get("ALBUM_NAME") or "", "url": ref, "artwork": ("https://circlechart.kr" + r["ALBUMIMG"]) if r.get("ALBUMIMG") else "",
                "extra": {"last_week": r.get("PRE_SERVICE_RANKING"), "label": r.get("DE_COMPANY_NAME")}} for i, r in enumerate(rows)]
        end = (w.get("strTimes") or "").split("~")[-1].replace(".", "-")
        return out, end or None


# ---------------------------------------------------------------- IFPI global charts (yearly: top artists, singles, albums)
class IFPI(Agent):
    source, region_code, region = "IFPI", "world", "Worldwide"

    def __init__(self, heading, cid, name, kind):
        self.heading, self.id, self.chart_name, self.kind = heading, cid, name, kind
        self.name = f"IFPI {name}"
        self.depth = 10

    def fetch(self):
        r = requests.get("https://www.ifpi.org/wp-json/wp/v2/pages", params={"slug": "global-charts"}, headers=UA, timeout=30)
        r.raise_for_status()
        pages = r.json()
        if not pages:
            return [], None
        lines = [l.strip() for l in html.unescape(re.sub(r"<[^>]+>", "\n", pages[0]["content"]["rendered"])).split("\n") if l.strip()]
        start = next((i for i, l in enumerate(lines) if self.heading.lower() in l.lower()), None)
        if start is None:
            return [], None
        year = (re.search(r"(20\d\d)", lines[start]) or [None, None])[1]
        out, i = [], start + 1
        while i < len(lines) and len(out) < 10:
            if re.fullmatch(r"\d{1,2}", lines[i]) and int(lines[i]) == len(out) + 1:
                if self.kind == "artist":
                    out.append({"rank": len(out) + 1, "title": "", "artist": lines[i + 1], "album": "", "url": "https://www.ifpi.org/our-industry/global-charts/",
                                "artwork": "", "extra": {"kind": "artist", "year": year}})
                    i += 2
                    continue
                artist, title = lines[i + 1], lines[i + 2]
                streams = lines[i + 3] if i + 3 < len(lines) and re.search(r"\d(\.\d+)?\s*(bn|m|k)\b", lines[i + 3], re.I) else None
                out.append({"rank": len(out) + 1, "title": title, "artist": artist, "album": title if self.kind == "album" else "",
                            "url": "https://www.ifpi.org/our-industry/global-charts/", "artwork": "",
                            "extra": {"kind": self.kind, "year": year, "units": streams}})
                i += 4 if streams else 3
                continue
            if out and not re.fullmatch(r"\d{1,2}", lines[i]):
                if len(out) >= 10 or any(k in lines[i] for k in ("Chart", "IFPI")):
                    break
            i += 1
        return out, f"{year}-12-31" if year else None


# ---------------------------------------------------------------- Shazam — from the CSV you download (shazam.com refuses robots)
class ShazamCSV(Agent):
    """shazam.com turns away every automated request (even a background browser), but its own "Download CSV" button
    works in your browser. This agent reads the newest "Shazam Top 200 … Chart … .csv" for each chart in ~/Downloads
    (global or a country), dates it from the file, and leaves your files where they are."""
    id, name, source = "shazam:global-200", "Shazam Top 200 (from your downloads)", "Shazam"
    FOLDER = os.path.expanduser("~/Downloads")

    def run(self):
        files = glob.glob(os.path.join(self.FOLDER, "Shazam Top * Chart*.csv"))
        if not files:
            raise RuntimeError("no Shazam CSV in ~/Downloads — press 'Download CSV' on https://www.shazam.com/charts/top-200/world")
        newest = {}
        for f in files:                                      # the newest file per chart (Global, Canada, …)
            m = re.search(r"Shazam Top (\d+) (.+?) Chart", os.path.basename(f))
            key = (m.group(1), m.group(2)) if m else ("200", "Global")
            if key not in newest or os.path.getmtime(f) > os.path.getmtime(newest[key]):
                newest[key] = f
        saved = 0
        for (depth, place), f in newest.items():
            entries, date = self.read(f)
            if not entries:
                continue
            code = "world" if place.lower() == "global" else re.sub(r"[^a-z]+", "-", place.lower()).strip("-")
            region = "Worldwide" if code == "world" else place
            store.save(f"shazam:{code}-{depth}", "Shazam", code if len(code) == 2 else ("world" if code == "world" else code),
                     region, f"Top {depth}", date, entries)
            saved += len(entries)
        return saved

    @staticmethod
    def read(path):
        import csv
        with open(path, encoding="utf-8-sig", newline="") as fh:
            lines = fh.read().splitlines()
        date = None
        for l in lines[:4]:
            m = re.search(r"(\d{1,2} [A-Z][a-z]+ \d{4})", l)
            if m:
                date = time.strftime("%Y-%m-%d", time.strptime(m.group(1), "%d %B %Y"))
        start = next((i for i, l in enumerate(lines) if l.lower().startswith("rank,")), None)
        if start is None:
            return [], date
        out = []
        for r in csv.DictReader(lines[start:]):
            try:
                rank = int(r.get("Rank") or 0)
            except ValueError:
                continue
            if rank:
                out.append({"rank": rank, "title": r.get("Title") or "", "artist": r.get("Artist") or "", "album": "",
                            "url": "https://www.shazam.com/charts/top-200/world", "artwork": "", "extra": {"from": os.path.basename(path)}})
        return out, date


# ---------------------------------------------------------------- sites that refuse automated readers (agents ready; they report "blocked")
class Blocked(Agent):
    def __init__(self, cid, name, source, region_code, region, chart_name, url, why):
        self.id, self.name, self.source, self.region_code, self.region, self.chart_name, self.url, self.why = cid, name, source, region_code, region, chart_name, url, why

    def fetch(self):
        r = requests.get(self.url, headers=UA, timeout=30)
        if r.status_code in (403, 405, 429) or r.status_code >= 500 or not r.text.strip():
            raise RuntimeError(f"blocked by the site (HTTP {r.status_code}): {self.why}")
        raise RuntimeError(f"the site answers again (HTTP {r.status_code}) — a reader for its layout is needed")


AGENTS = [
    Billboard("billboard-global-200", "Global 200"),
    Billboard("billboard-global-excl-us", "Global Excl. US"),
    Billboard("billboard-200", "Billboard 200 (albums)", "us", "United States", albums=True),
    *UK_AGENTS,                                            # every Official Charts (UK) music chart
    BillboardJapan(),
    Oricon(),
    Spotify(),
    MediaTraffic(),
    Circle(),
    IFPI("Global Top 10 Single Chart", "ifpi:singles-year", "Global Top 10 Singles (year)", "song"),
    IFPI("Global Top 10 Album Chart", "ifpi:albums-year", "Global Top 10 Albums (year)", "album"),
    IFPI("Top 10 global recording artists", "ifpi:artists-year", "Top 10 Global Recording Artists (year)", "artist"),
    ShazamCSV(),
    Blocked("gfk:single-top100", "Offizielle Deutsche Charts (Germany)", "Offizielle Deutsche Charts", "de", "Germany", "Top 100 Singles",
            "https://www.offiziellecharts.de/charts/single", "offiziellecharts.de is behind a firewall that denies automated requests (HTTP 403)"),
]
