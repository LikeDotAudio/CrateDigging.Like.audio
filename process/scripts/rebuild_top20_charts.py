#!/usr/bin/env python3
"""Rebuild the CBC Music Top 20 weekly charts (World Charts) from every episode; playlogs are not touched."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from ingest.charts import world_charts as wc
eps = wc.cbc_top20_episodes(all_pages=True)
ok = fail = 0
for i, ep in enumerate(eps):
    if (ep.get("trackCount") or 0) < 5:
        continue
    try:
        wc.fetch_cbc_top20(ep["episodeDateId"], make_current=(i == 0)); ok += 1
    except Exception as e:
        fail += 1; print("fail", ep["episodeDateId"], e)
    time.sleep(0.2)
print(f"done: {ok} weekly charts, {fail} failed, of {len(eps)} episodes")
