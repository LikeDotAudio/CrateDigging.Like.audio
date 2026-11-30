"""
Chart agents — one small agent per chart site, all saving into World Charts (charts.db → the hosted database → the site).

Each agent knows one site: how to fetch it, how to read it, and what to call the chart. world_charts.refresh_all runs
them (daily, gently: one site at a time, ~2 s apart), then builds the 🌐 World Composite (composite.py).

Agents (no login, no key):
  Billboard (Global 200, Global Excl. US, Billboard 200), UK Official Charts (Singles, Albums), Billboard Japan Hot 100,
  Oricon (weekly singles, top 10 free), Spotify (weekly global top songs), Media Traffic (United World Chart),
  Circle Chart Korea (its page's own data API), IFPI (yearly top 10 singles, albums, artists),
  Shazam (reads the CSVs you download from shazam.com into ~/Downloads — the site refuses robots),
  plus the existing Apple Music, YouTube Music, Deezer, Billboard Hot 100 and CBC Music Top 20 fetchers.
  Offizielle Deutsche Charts: the agent exists but the site's firewall answers 403 to every automated request;
  it reports "blocked" each run and says so the day the site answers again.
"""
import time

from . import sites

AGENTS = sites.AGENTS                  # [Agent, …]
_status = {"running": False, "done": [], "errors": []}


def run_all(log=None):
    """Every agent once, one site at a time. Returns {agent id: entries saved | error}."""
    out = {}
    for a in AGENTS:
        try:
            n = a.run()
            out[a.id] = n
            if log:
                log(f"✓ {a.name}: {n}")
        except Exception as e:
            out[a.id] = f"error: {str(e)[:120]}"
            if log:
                log(f"✗ {a.name}: {e}")
        time.sleep(2)                  # gentle: one site at a time
    try:
        from . import composite
        out["composite"] = composite.build()
    except Exception as e:
        out["composite"] = f"error: {e}"
    return out
