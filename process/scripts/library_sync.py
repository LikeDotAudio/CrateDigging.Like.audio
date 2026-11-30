#!/usr/bin/env python3
"""
Library Sync (the Work Queue): make the local drive and Google Drive 1:1 in LIBRARY/<Artist>/<Album>/<NN Title>.<ext>.

  python3 process/scripts/library_sync.py plan [--limit N]     # dry run: plan + report, moves nothing
  python3 process/scripts/library_sync.py status
  python3 process/scripts/library_sync.py run --phase local --batch 100   # phase 1: sort this machine (move + archive worse copies)
  python3 process/scripts/library_sync.py run --phase drive --batch 100   # phase 2: upload better copies + sort Google Drive
  python3 process/scripts/library_sync.py worker --phase local            # keep running batches until the phase is done
"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from process import library_sync as ls

ap = argparse.ArgumentParser()
ap.add_argument("cmd", choices=["plan", "status", "run", "worker"])
ap.add_argument("--limit", type=int)
ap.add_argument("--batch", type=int, default=100)
ap.add_argument("--phase", choices=["local", "drive"], default="local")
a = ap.parse_args()
if a.cmd == "plan":
    t = time.time()
    st = ls.build_plan(limit=a.limit)
    print(json.dumps(st, indent=2)); print(f"planned in {time.time() - t:.0f}s")
elif a.cmd == "status":
    print(json.dumps(ls.status(), indent=2))
else:
    while True:
        r = ls.run_batch(a.batch, a.phase)
        print(json.dumps(r, indent=2))
        if a.cmd == "run" or not r.get("songs"):
            break
        time.sleep(30)
