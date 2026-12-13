#!/usr/bin/env python3
"""
Deploy the published site (export_sync/publish/out/) to library.like.audio over FTPS.

    python3 export_sync/publish/deploy.py              build (if export_sync/publish/build_snapshot.py exists) + upload what changed
    python3 export_sync/publish/deploy.py --dry-run    show what would be uploaded / removed, change nothing
    python3 export_sync/publish/deploy.py --no-build   upload export_sync/publish/out/ as it is
    python3 export_sync/publish/deploy.py --delete     also remove files this script uploaded before that are gone locally
    python3 export_sync/publish/deploy.py --no-db      skip reloading the hosted database (export_sync/publish/db_sync.py)
    python3 export_sync/publish/deploy.py --parity     afterwards check the site against the app at home, item by item (slow)
    python3 export_sync/publish/deploy.py --wait       if a publish is already running, wait for it instead of taking over

One publish at a time: a new one sees a publish already running (who, since when, at which step) and takes over —
the running one is stopped cleanly (its read-only app and parity check with it; uploads done so far are kept) and the
new one publishes the newer data. --wait queues behind it instead.

Login: ~/.config/cratedigging/publish.env (mode 600, never in the code folder):
    SITE_URL, FTPS_HOST, FTPS_PORT, FTPS_USER, FTPS_PASS, FTPS_DIR

Safety:
  * FTPS only (TLS on the control AND data channel), the server certificate is verified.
  * Only changed files go up (sha1 per file, remembered in ~/.config/cratedigging/publish-state.json).
  * *.db / manifest.json are uploaded under a temporary name and renamed when complete: visitors never see half a file.
  * Anything that looks like a secret is refused (config.py, .env, cookies, rclone.conf, logs, source databases).
  * The host's own files are never touched (.well-known, cgi-bin, .ftpquota).
  * The app's own pages go to /app/ (export_sync/publish/build_app.py), with every menu read-only.
  * Zero audio: any audio file in out/ stops the deploy (songs link to Google Drive and to the local file instead).
"""
import argparse
import ftplib
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
ENV_FILE = os.path.expanduser("~/.config/cratedigging/publish.env")
STATE_FILE = os.path.expanduser("~/.config/cratedigging/publish-state.json")
LOCK_FILE = os.path.expanduser("~/.config/cratedigging/publish.lock")
RUNNING_FILE = os.path.expanduser("~/.config/cratedigging/publish-running.json")   # who holds the lock, since when, at which step
NEVER_TOUCH = (".well-known", "cgi-bin", ".ftpquota", "_api", "_cron")   # host files + the gateway and cron runner db_sync installs
FORBIDDEN = re.compile(r"(^|/)(config\.py|\.env|.*cookies.*|rclone\.conf|.*\.log|.*\.bak.*|publish\.env|.*\.pyc|__pycache__)$", re.I)
ATOMIC = re.compile(r"\.(db|sqlite)$|(^|/)manifest\.json$")
AUDIO = re.compile(r"\.(mp3|m4a|m4b|flac|wav|aiff?|alac|ogg|opus|wma|aac|mp2|ape|dsf|dff|mka|webm|mp4)$", re.I)   # zero audio on the site


def load_env():
    if not os.path.exists(ENV_FILE):
        sys.exit(f"✗ {ENV_FILE} is missing (see export_sync/publish/publish.env.example)")
    if os.stat(ENV_FILE).st_mode & 0o077:
        os.chmod(ENV_FILE, 0o600)                       # keep the login private
    env = {}
    for line in open(ENV_FILE, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if v[:1] in "'\"":
            q = v[0]
            v = v[1:v.index(q, 1)]                       # quoted value: everything up to the closing quote
        else:
            v = v.split("#", 1)[0].strip()
        env[k.strip()] = v
    for k in ("FTPS_HOST", "FTPS_USER", "FTPS_PASS"):
        if not env.get(k):
            sys.exit(f"✗ {k} is not set in {ENV_FILE}")
    return env


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def local_files():
    out = {}
    for root, dirs, files in os.walk(OUT):
        dirs[:] = [d for d in dirs if not d.startswith(".") or d == ".well-known"]
        for f in files:
            p = os.path.join(root, f)
            rel = os.path.relpath(p, OUT).replace(os.sep, "/")
            if rel.split("/")[0] in NEVER_TOUCH:
                continue
            if FORBIDDEN.search(rel):
                sys.exit(f"✗ refusing to publish {rel}: it looks like a secret or a private file")
            if AUDIO.search(rel):
                sys.exit(f"✗ refusing to publish {rel}: no audio is ever stored on the site")
            out[rel] = p
    return out


def connect(env):
    ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=60)
    ftp.connect(env["FTPS_HOST"], int(env.get("FTPS_PORT") or 21))
    ftp.login(env["FTPS_USER"], env["FTPS_PASS"])
    ftp.prot_p()                                         # encrypt the data channel too
    base = env.get("FTPS_DIR") or "/"
    ftp.cwd(base)
    return ftp


def ensure_dir(ftp, rel_dir, made):
    if not rel_dir or rel_dir in made:
        return
    parts = rel_dir.split("/")
    for i in range(1, len(parts) + 1):
        d = "/".join(parts[:i])
        if d in made:
            continue
        try:
            ftp.mkd(d)
        except ftplib.error_perm:
            pass                                         # already there
        made.add(d)


def upload(ftp, rel, path, made):
    ensure_dir(ftp, os.path.dirname(rel), made)
    target = rel + ".uploading" if ATOMIC.search(rel) else rel
    with open(path, "rb") as fh:
        ftp.storbinary(f"STOR {target}", fh, blocksize=1 << 16)
    if target != rel:
        try:
            ftp.delete(rel)
        except ftplib.error_perm:
            pass
        ftp.rename(target, rel)


def stage(step):
    """Note the step this publish is at, for a publish started meanwhile."""
    try:
        info = json.load(open(RUNNING_FILE)) if os.path.exists(RUNNING_FILE) else {}
        if info.get("pid") != os.getpid():
            info = {"pid": os.getpid(), "started": time.time()}
        info["step"] = step
        json.dump(info, open(RUNNING_FILE, "w"))
    except Exception:
        pass


def take_lock(wait=False):
    """One publish at a time. Another running → say who and where, then take over (stop it cleanly) or, with
    --wait, queue behind it."""
    import fcntl
    import signal
    lock = open(LOCK_FILE, "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        try:
            info = json.load(open(RUNNING_FILE))
        except Exception:
            info = {}
        pid = info.get("pid")
        since = time.strftime("%H:%M", time.localtime(info["started"])) if info.get("started") else "?"
        print(f"· another publish is running (pid {pid or '?'}, since {since}, at: {info.get('step') or '?'})", flush=True)
        if wait or not pid:
            print("  waiting for it to finish…", flush=True)
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            print("  taking over: stopping it (uploads it finished are kept), this one publishes the newer data", flush=True)
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            t0 = time.time()
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.time() - t0 > 60:
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    time.sleep(1)
            print("  ✓ took over", flush=True)
    stage("starting")
    return lock


def main():
    ap = argparse.ArgumentParser(description="Deploy export_sync/publish/out/ to library.like.audio over FTPS")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--delete", action="store_true", help="remove remote files this script uploaded before that are gone locally")
    ap.add_argument("--force", action="store_true", help="upload everything, not only changes")
    ap.add_argument("--no-db", action="store_true", help="don't reload the hosted database")
    ap.add_argument("--parity", action="store_true", help="afterwards, check the site against the app at home item by item (slow: ~2,000 requests)")
    ap.add_argument("--wait", action="store_true", help="queue behind a publish that is already running instead of taking over")
    a = ap.parse_args()
    lock = take_lock(a.wait)                                 # one publish at a time (the scheduler and a manual run must not mix)
    import signal
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("✗ stopped: a newer publish took over"))   # → the cleanup below runs
    try:
        publish(a)
    finally:
        if _ro[0]:
            _ro[0].terminate()
        try:
            if json.load(open(RUNNING_FILE)).get("pid") == os.getpid():
                os.remove(RUNNING_FILE)
        except Exception:
            pass


_ro = [None]


def publish(a):
    env = load_env()
    app_build = os.path.join(HERE, "build_app.py")            # the app itself (/app/): every menu, read-only
    ro = None
    if not a.no_build and os.path.exists(app_build):
        # a fresh read-only, frozen copy of the app for this publish: the build and the parity check see the same library
        import socket
        old = subprocess.run(["ss", "-ltnp"], capture_output=True, text=True).stdout
        for line in old.splitlines():
            if ":33444 " in line and "pid=" in line:
                os.kill(int(line.split("pid=")[1].split(",")[0]), 15)
                time.sleep(3)
        sys.path.insert(0, HERE)
        import build_app
        try:
            os.remove(os.path.join(HERE, "work", "library-frozen.pkl"))   # this publish takes a new snapshot of the library
        except FileNotFoundError:
            pass
        ro = _ro[0] = build_app.ensure_readonly_app()
        os.environ["CRATE_KEEP_READONLY"] = "1"
    if not a.no_build and os.path.exists(app_build):
        stage("recording the app")
        print("🔨 recording the app (every menu, read-only)…", flush=True)
        r = subprocess.run([sys.executable, app_build], cwd=os.path.dirname(os.path.dirname(HERE)))
        if r.returncode:
            sys.exit("✗ app build failed — nothing uploaded")
    build = os.path.join(HERE, "build_snapshot.py")
    if not a.no_build and os.path.exists(build):
        stage("building the snapshot")
        print("🔨 building the snapshot…", flush=True)
        r = subprocess.run([sys.executable, build], cwd=os.path.dirname(os.path.dirname(HERE)))
        if r.returncode:
            sys.exit("✗ build failed — nothing uploaded")
    files = local_files()
    if not files:
        sys.exit(f"✗ nothing to publish in {OUT}")
    state = json.load(open(STATE_FILE)) if os.path.exists(STATE_FILE) else {}
    sums = {rel: sha1(p) for rel, p in files.items()}
    changed = [rel for rel in sorted(files) if a.force or state.get(rel) != sums[rel]]
    changed.sort(key=lambda r: (1 if r.endswith("manifest.json") else 0, r))   # the manifest goes last
    gone = [rel for rel in state if rel not in files] if a.delete else []
    size = sum(os.path.getsize(files[r]) for r in changed)
    print(f"📦 {len(files)} files · {len(changed)} changed ({size / 1e6:.1f} MB) · {len(gone)} to remove · → {env['FTPS_HOST']}{env.get('FTPS_DIR') or '/'}")
    if a.dry_run:
        for r in changed[:200]:
            print("  ↑", r)
        for r in gone:
            print("  ✕", r)
        return
    t0 = time.time()
    stage(f"uploading {len(changed)} files")
    ftp = connect(env)
    made = set()
    try:
        for i, rel in enumerate(changed, 1):
            upload(ftp, rel, files[rel], made)
            state[rel] = sums[rel]
            if i % 25 == 0 or i == len(changed):
                json.dump(state, open(STATE_FILE, "w"))  # progress survives an interruption
                print(f"  ↑ {i}/{len(changed)}", flush=True)
        for rel in gone:
            if rel.split("/")[0] in NEVER_TOUCH:
                continue
            try:
                ftp.delete(rel)
            except ftplib.error_perm:
                pass
            state.pop(rel, None)
    finally:
        json.dump(state, open(STATE_FILE, "w"))
        try:
            ftp.quit()
        except Exception:
            pass
    os.chmod(STATE_FILE, 0o600)
    print(f"✓ uploaded {len(changed)} files in {time.time() - t0:.1f} s")
    if not a.no_db and (changed or a.force):               # the hosted database gets the same data
        stage("reloading the hosted database")
        subprocess.run([sys.executable, os.path.join(HERE, "db_sync.py")])
    url = (env.get("SITE_URL") or "").rstrip("/")
    if url:
        try:
            with urllib.request.urlopen(urllib.request.Request(url + "/", headers={"User-Agent": "CrateDigging-deploy"}), timeout=20) as r:
                print(f"🌐 {url}/ answers HTTP {r.status}")
        except Exception as e:
            print(f"⚠ {url}/ did not answer cleanly: {e}")
    if a.parity and not a.no_build:                          # on request: prove it, the site against the app at home, item by item
        stage("parity check")
        print("🔍 parity check (the site vs the app at home)…", flush=True)
        subprocess.run([sys.executable, os.path.join(HERE, "parity.py"), "--quick"], cwd=os.path.dirname(os.path.dirname(HERE)))


if __name__ == "__main__":
    main()
