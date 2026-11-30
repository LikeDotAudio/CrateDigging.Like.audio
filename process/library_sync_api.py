"""Website control for Library Sync (the Work Queue tab): plan, run batches, run the worker, watch progress."""
import glob
import json
import os
import threading
import time

from flask import Blueprint, jsonify, request, send_file

from process import library_sync as ls

bp = Blueprint("library_sync", __name__)
_plan_state = {"running": False, "stats": None, "finished_at": None, "error": None}
_worker = {"running": False, "phase": "", "batch": 100, "stop": False}


def _pending():
    with ls.db() as c:
        local = c.execute("""SELECT count(*) FROM plan WHERE status = 'planned'
                             AND (actions LIKE '%move_local%' OR actions LIKE '%archive_local%')""").fetchone()[0]
        drive = c.execute("""SELECT count(*) FROM plan WHERE status IN ('planned', 'local_done')
                             AND (actions LIKE '%move_drive%' OR actions LIKE '%upload%' OR actions LIKE '%archive_drive%')""").fetchone()[0]
        # (Drive-only songs stay 'planned' until phase 2 does them)
    return {"local": local, "drive": drive}


@bp.route("/api/sync/status")
def sync_status():
    reports = sorted(glob.glob(os.path.join(ls.REPORTS, "library_sync_plan_*.csv")))
    return jsonify({"counts": ls.status(), "pending": _pending(), "run": {k: v for k, v in ls._run_state.items() if k != "log"},
                    "log": ls._run_state["log"][-40:], "plan": _plan_state, "worker": _worker,
                    "report": os.path.basename(reports[-1]) if reports else None,
                    "roots": {"local": ls.LOCAL_ROOT, "drive": f"{ls.DRIVE_REMOTE}/{ls.DRIVE_TARGET}"}})


@bp.route("/api/sync/plan", methods=["POST"])
def sync_plan():
    if _plan_state["running"] or ls._run_state["running"]:
        return jsonify({"started": False, "reason": "busy"})

    def run():
        _plan_state.update(running=True, error=None)
        try:
            _plan_state["stats"] = ls.build_plan(log=ls._log)
        except Exception as e:
            _plan_state["error"] = str(e)
        finally:
            _plan_state.update(running=False, finished_at=time.time())
    threading.Thread(target=run, daemon=True).start()
    return jsonify({"started": True})


@bp.route("/api/sync/run", methods=["POST"])
def sync_run():
    d = request.get_json(silent=True) or {}
    phase = d.get("phase", "local")
    if phase not in ("local", "drive"):
        return jsonify({"error": "phase must be local or drive"}), 400
    if ls._run_state["running"] or _worker["running"]:
        return jsonify({"started": False, "reason": "a batch is already running"})
    n = max(1, min(5000, int(d.get("batch", 100))))
    threading.Thread(target=ls.run_batch, args=(n, phase), daemon=True).start()
    return jsonify({"started": True, "phase": phase, "batch": n})


@bp.route("/api/sync/worker", methods=["POST"])
def sync_worker():
    """Start / stop continuous batches for one phase (stops by itself when the phase is finished)."""
    d = request.get_json(silent=True) or {}
    if d.get("action") == "stop":
        _worker["stop"] = True
        ls._run_state["stop"] = True
        return jsonify({"stopping": True})
    if _worker["running"] or ls._run_state["running"]:
        return jsonify({"started": False, "reason": "already running"})
    phase = d.get("phase", "local")
    batch = max(10, min(1000, int(d.get("batch", 100))))
    _worker.update(running=True, phase=phase, batch=batch, stop=False)

    def loop():
        try:
            if phase == "drive":
                ls.sidecar_backfill(log=ls._log)            # songs sorted earlier get their sidecars first
            while not _worker["stop"]:
                r = ls.run_batch(batch, phase)
                if not r.get("songs"):
                    ls._log(f"worker: {phase} phase finished")
                    break
                time.sleep(5 if phase == "local" else 20)       # Drive: give the API room between batches
        finally:
            _worker.update(running=False, stop=False)
    threading.Thread(target=loop, daemon=True).start()
    return jsonify({"started": True, "phase": phase, "batch": batch})


@bp.route("/api/sync/rows")
def sync_rows():
    st, q = request.args.get("status", ""), request.args.get("q", "").strip().lower()
    sql, args = "SELECT id, artist, album, title, target_rel, winner_side, status, error, tie, actions, updated_at FROM plan", []
    where = []
    if st:
        where.append("status = ?"); args.append(st)
    if q:
        where.append("(lower(artist) LIKE ? OR lower(title) LIKE ? OR lower(album) LIKE ?)"); args += [f"%{q}%"] * 3
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY updated_at DESC LIMIT 300"
    with ls.db() as c:
        rows = [dict(r) for r in c.execute(sql, args)]
    for r in rows:
        r["ops"] = sorted({a["op"] for a in json.loads(r.pop("actions") or "[]")})
    return jsonify({"rows": rows})


@bp.route("/api/sync/report")
def sync_report():
    reports = sorted(glob.glob(os.path.join(ls.REPORTS, "library_sync_plan_*.csv")))
    if not reports:
        return jsonify({"error": "no plan yet"}), 404
    return send_file(reports[-1], as_attachment=True)


# ---- ③ Push to Drive: the cloud migration (export_sync/cloud_migrate.py) ----
@bp.route("/api/cloud/status")
def cloud_status():
    from export_sync import cloud_migrate as cm
    return jsonify(cm.summary())


@bp.route("/api/cloud/scan", methods=["POST"])
def cloud_scan():
    from export_sync import cloud_migrate as cm
    d = request.get_json(silent=True) or {}
    if cm.state["scanning"] or cm.state["indexing"]:
        return jsonify({"started": False, "reason": "already scanning"})

    def go():
        try:
            if d.get("reindex"):
                cm.refresh_drive_index()
            cm.scan()
        except Exception as e:
            cm._log(f"scan failed: {e}")
    threading.Thread(target=go, daemon=True).start()
    return jsonify({"started": True})


@bp.route("/api/cloud/worker", methods=["POST"])
def cloud_worker():
    from export_sync import cloud_migrate as cm
    d = request.get_json(silent=True) or {}
    if d.get("action") == "stop":
        cm.state["stop"] = True
        return jsonify({"stopping": True})
    return jsonify({"started": cm.worker()})


@bp.route("/api/cloud/rows")
def cloud_rows():
    from export_sync import cloud_migrate as cm
    return jsonify({"rows": cm.rows(request.args.get("state", ""), request.args.get("q", "").strip())})


@bp.route("/api/sync/all", methods=["POST"])
def sync_everything():
    """① sort local to the end → ② sort Drive to the end, with ③ the push worker running alongside (it follows the sort)."""
    from export_sync import cloud_migrate as cm
    if _worker["running"] or ls._run_state["running"]:
        return jsonify({"started": False, "reason": "a sort is already running"})
    _worker.update(running=True, phase="all", batch=100, stop=False)

    cm.worker()                    # ③ runs alongside: songs whose Drive copy still waits for ② are skipped until it's sorted

    def go():
        try:
            for phase in ("local", "drive"):
                _worker["phase"] = phase
                if phase == "drive":
                    ls.sidecar_backfill(log=ls._log)
                while not _worker["stop"]:
                    r = ls.run_batch(100, phase)
                    if not r.get("songs"):
                        ls._log(f"all: {phase} sort finished")
                        break
                    time.sleep(5 if phase == "local" else 20)
                if _worker["stop"]:
                    return
        finally:
            _worker.update(running=False, stop=False)
    threading.Thread(target=go, daemon=True).start()
    return jsonify({"started": True})
