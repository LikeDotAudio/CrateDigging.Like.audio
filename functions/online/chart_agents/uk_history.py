"""
Official Charts (UK) history: every week of every music chart, back to the chart's first week (1952 for the Singles
Chart). Saved as uk:<slug>:<YYYY-MM-DD> in charts.db; publish appends them to the hosted chart archive once (past weeks
never change). Resumable: each chart continues below the earliest week already saved. Gentle: one page every 1.5 s.

  python3 -m functions.online.chart_agents.uk_history            # all charts (Singles and Albums first)
  python3 -m functions.online.chart_agents.uk_history singles-chart albums-chart
"""
import datetime
import json
import os
import sys
import time

from functions.online import world_charts as wc
from . import sites, store

GAP = 1.5
LOG = os.path.join(os.path.dirname(wc.DB_PATH), "uk_history.json")


def _earliest(slug):
    with wc._db() as c:
        r = c.execute("SELECT MIN(chart_date) FROM charts WHERE chart_id LIKE ?", (f"uk:{slug}:%",)).fetchone()
    return r[0] if r and r[0] else None


def backfill(agent, status, max_weeks=None):
    first = _earliest(agent.slug)
    day = (datetime.date.fromisoformat(first) - datetime.timedelta(days=1)) if first else datetime.date.today()
    n = 0
    while max_weeks is None or n < max_weeks:
        try:
            entries, week = agent.fetch_week(day.strftime("%Y%m%d"))
        except Exception as e:
            status["errors"].append(f"{agent.slug} {day}: {str(e)[:100]}")
            time.sleep(20)
            if len([x for x in status["errors"] if x.startswith(agent.slug)]) > 20:
                break
            continue
        if not week or not entries:
            status["done"][agent.slug] = {"weeks": status["done"].get(agent.slug, {}).get("weeks", 0) + n, "first": _earliest(agent.slug), "complete": True}
            break
        store.save(f"{agent.id}:{week}", agent.source, agent.region_code, agent.region, f"{agent.chart_name} (week of {week})", week, entries)
        n += 1
        status["now"] = f"{agent.slug} {week}"
        if n % 25 == 0:
            json.dump(status, open(LOG, "w"), indent=1)
        nxt = datetime.date.fromisoformat(week) - datetime.timedelta(days=1)
        if nxt >= day:                                     # no progress (a redirect loop): stop this chart
            break
        day = nxt
        time.sleep(GAP)
    return n


def main(slugs=None):
    status = json.load(open(LOG)) if os.path.exists(LOG) else {}
    status.setdefault("done", {}); status["errors"] = []; status["started"] = time.strftime("%Y-%m-%d %H:%M")
    agents = [a for a in sites.UK_AGENTS if not slugs or a.slug in slugs]
    for a in agents:
        if status["done"].get(a.slug, {}).get("complete") and not slugs:
            continue
        n = backfill(a, status)
        print(f"✓ {a.slug}: {n} weeks (back to {_earliest(a.slug)})", flush=True)
        json.dump(status, open(LOG, "w"), indent=1)
    status["now"] = None; status["finished"] = time.strftime("%Y-%m-%d %H:%M")
    json.dump(status, open(LOG, "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1:] or None)
