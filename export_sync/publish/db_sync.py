#!/usr/bin/env python3
"""Reload the hosted database (cPanel MariaDB) from export_sync/publish/db/library-my-*.sql.gz — run by deploy.py after each publish.

The host only accepts database connections from itself, so the SQL goes up over FTPS into a locked /_import/ folder
with the one-time importer (export_sync/publish/importer/run.php), which is then called over HTTPS until it reports done; it
deletes the chunks, the token, the login copy and itself. Login: ~/.config/cratedigging/publish.env (DB_NAME/DB_USER/DB_PASS).
"""
import ftplib
import json
import html
import glob
import io
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import deploy  # noqa: E402


def _noise_pattern():
    """The app's own ad / station-ID pattern, for the site's radio views (one rule, two places it runs)."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    from ingest.radio.radio_fetch import _NOISE
    return _NOISE.pattern.encode()


def _award_families():
    """The app's award list (name, emoji, region, country) for the site's awards Venn."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    from ingest.awards import awards as aw
    return json.dumps({k: [v[0], v[2], aw.REGION.get(k, "International"), aw.COUNTRY.get(k, "")] for k, v in aw.FAMILIES.items()},
                      ensure_ascii=False).encode()


def _stations_json():
    from ingest.radio.radio_fetch import STATIONS
    return json.dumps({n: {"call": v.get("call") or v.get("station") or "", "country": v.get("country", "CA"), "style": v.get("style", "")} for n, v in STATIONS.items()},
                      ensure_ascii=False).encode()


def install_gateway(env):
    """The read-only charts gateway (/_api/charts.php) the app at home uses while port 3306 is closed."""
    tok = env.get("GATEWAY_TOKEN")
    if not tok:                                          # first time: make one and keep it in publish.env
        tok = secrets.token_hex(32)
        with open(deploy.ENV_FILE, "a") as fh:
            fh.write(f"\n# token for the hosted charts gateway (/_api/charts.php)\nGATEWAY_TOKEN='{tok}'\n")
        os.chmod(deploy.ENV_FILE, 0o600)
    php_cfg = ("<?php return ['db' => " + repr(env["DB_NAME"]) + ", 'user' => " + repr(env["DB_USER"]) +
               ", 'pass' => " + repr(env["DB_PASS"]) + ", 'token' => " + repr(tok) + "];\n")
    f = deploy.connect(env)
    try:
        f.mkd("_api")
    except Exception:
        pass
    for name, data in ((".htaccess", open(os.path.join(HERE, "gateway", ".htaccess"), "rb").read()), ("config.php", php_cfg.encode()),
                       ("charts.php", open(os.path.join(HERE, "gateway", "charts.php"), "rb").read()),
                       ("app.php", open(os.path.join(HERE, "gateway", "app.php"), "rb").read()),
                       ("radio_noise.txt", _noise_pattern()),
                       ("awards_families.json", _award_families()),
                       ("stations.json", _stations_json())):
        f.storbinary(f"STOR _api/{name}", io.BytesIO(data))
    f.quit()
    return tok


def install_cron(env):
    """_cron/: the host cron runner + the app's chart agent code + vendored requests/pymysql + db.ini (never served).
    Uploads only what changed (by size) so a publish stays quick."""
    app = os.path.dirname(os.path.dirname(HERE))
    files = {"_cron/.htaccess": os.path.join(HERE, "host_cron", ".htaccess"),
             "_cron/run_agents.py": os.path.join(HERE, "host_cron", "run_agents.py")}
    for rel in ("config.py", "ingest/__init__.py", "ingest/charts/__init__.py", "ingest/awards/__init__.py", "ingest/radio/__init__.py",
                "ingest/audible/__init__.py", "process/__init__.py",
                "process/dates.py", "process/text_case.py", "process/song_keys.py",
                "ingest/charts/world_charts.py", "ingest/charts/ytmusic_charts.py", "ingest/charts/time_lock.py",
                "ingest/awards/awards.py", "ingest/awards/awards_lists.py", "ingest/radio/radio_fetch.py", "ingest/radio/iheart.py", "ingest/audible/audible_library.py"):
        if not os.path.exists(os.path.join(app, rel)):
            continue
        files["_cron/app/" + rel] = os.path.join(app, rel)
    files["_cron/app/ingest/awards/awards_catalog.json"] = os.path.join(app, "ingest", "awards", "awards_catalog.json")
    for p in glob.glob(os.path.join(app, "ingest", "charts", "chart_agents", "*.py")):
        files["_cron/app/ingest/charts/chart_agents/" + os.path.basename(p)] = p
    lib = os.path.join(HERE, "host_cron", "lib")
    for root, dirs, names in os.walk(lib):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in names:
            files["_cron/lib/" + os.path.relpath(os.path.join(root, n), lib).replace(os.sep, "/")] = os.path.join(root, n)
    ini = "".join(f"{k}={env[k]}\n" for k in ("DB_NAME", "DB_USER", "DB_PASS")).encode()
    f = deploy.connect(env)
    try:
        have = {}
        def listing(d):
            try:
                for name, facts in f.mlsd(d, facts=["type", "size"]):
                    if facts.get("type") == "dir":
                        listing(d + "/" + name)
                    elif facts.get("type") == "file":
                        have[d + "/" + name] = int(facts.get("size", -1))
            except ftplib.error_perm:
                pass
        listing("_cron")
        made = set()
        def mkdirs(path):
            parts = path.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                d = "/".join(parts[:i])
                if d not in made:
                    try:
                        f.mkd(d)
                    except ftplib.error_perm:
                        pass
                    made.add(d)
        sent = 0
        for rel, src in sorted(files.items()):
            if have.get(rel) == os.path.getsize(src):
                continue
            mkdirs(rel)
            with open(src, "rb") as fh:
                f.storbinary(f"STOR {rel}", fh)
            sent += 1
        mkdirs("_cron/db.ini")
        f.storbinary("STOR _cron/db.ini", io.BytesIO(ini))
    finally:
        f.quit()
    return sent


def main():
    env = deploy.load_env()
    if not env.get("DB_NAME"):
        print("· no hosted database in publish.env — skipped")
        return 0
    chunks = sorted(glob.glob(os.path.join(HERE, "db", "library-my-*.sql.gz")))
    if not chunks:
        print("✗ no database chunks — run build_db.py first")
        return 1
    f = deploy.connect(env)
    try:
        f.mkd("_import")
    except Exception:
        pass
    # don't load while the host cron is saving charts: pause it, and wait for a run already going
    f.storbinary("STOR _cron/pause.flag", io.BytesIO(str(time.time()).encode()))
    for _ in range(240):                                 # up to an hour: never reload under a running host job
        try:
            if "running.lock" not in [n for n, _ in f.mlsd("_cron")]:
                break
        except ftplib.error_perm:
            break
        print("· waiting for the host's chart run to finish…")
        time.sleep(15)
    token = secrets.token_hex(24)
    ini = f'DB_NAME = "{env["DB_NAME"]}"\nDB_USER = "{env["DB_USER"]}"\nDB_PASS = "{env["DB_PASS"]}"\n'
    for name, data in ((".htaccess", open(os.path.join(HERE, "importer", ".htaccess"), "rb").read()), ("db.ini", ini.encode()),
                       ("token.txt", token.encode()), ("run.php", open(os.path.join(HERE, "importer", "run.php"), "rb").read())):
        f.storbinary(f"STOR _import/{name}", io.BytesIO(data))
    for p in chunks:
        with open(p, "rb") as fh:
            f.storbinary(f"STOR _import/{os.path.basename(p)}", fh)
    f.quit()
    url = f"{(env.get('SITE_URL') or 'https://library.like.audio').rstrip('/')}/_import/run.php?token={token}"
    t0 = time.time()
    for _ in range(len(chunks) + 5):
        try:
            out = urllib.request.urlopen(url, timeout=90).read().decode()
        except urllib.error.HTTPError as e:
            out = e.read().decode(errors="ignore")
        msg = re.sub(r"<[^>]+>", "", out).strip()
        if msg.startswith("✗") or "forbidden" in msg:
            print("✗ database import:", html.unescape(msg)[:300])
            return 1
        if "finished" in msg:
            print(f"✓ hosted database reloaded ({len(chunks)} chunks, {time.time() - t0:.0f} s)")
            pend = os.path.join(HERE, "db", "history-pending.json")      # appended chart history is now on the host
            if os.path.exists(pend):
                st = os.path.expanduser("~/.config/cratedigging/history-uploaded.json")
                had = set(json.load(open(st))) if os.path.exists(st) else set()
                new = json.load(open(pend))
                json.dump(sorted(had | set(new)), open(st, "w"))
                os.remove(pend)
                print(f"✓ chart history: {len(new):,} past charts added to the archive (never reloaded again)")
            install_gateway(env)
            print("✓ charts gateway installed (/_api/charts.php)")
            print(f"✓ cron runner installed (_cron/, {install_cron(env)} files updated)")
            try:                                          # the app reads the fresh copy
                urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:33333/api/hosted/forget", method="POST"), timeout=5)
            except Exception:
                pass
            f = deploy.connect(env)
            try:
                f.delete("_cron/pause.flag")
            except Exception:
                pass
            try:
                f.delete("_import/.htaccess"); f.rmd("_import")
            except Exception:
                pass
            f.quit()
            return 0
        time.sleep(1)
    print("✗ database import did not finish")
    return 1


if __name__ == "__main__":
    sys.exit(main())
