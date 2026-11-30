"""MusicBrainz crawler supervision (B-08). Owned by the server's startup, not by a GET handler:
checks once at startup and then every 60 s; starts ingest/scripts/start_mb_crawler.sh only when the crawler's PID file
doesn't name a live process and songs are still pending."""
import os
import subprocess
import threading
import time


def _pid_alive(pid_file):
    try:
        with open(pid_file) as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def _work_pending(st):
    total, analyzed = st.get("total_songs", 0), st.get("analyzed", 0)
    return (total > 0 and analyzed < total) or st.get("pending", 0) > 0


def check_once(app_dir, logger=None):
    pid_file = os.path.join(app_dir, "mb_crawler.pid")
    if _pid_alive(pid_file):
        return False
    import ingest.musicbrainz.mb_library_crawler as mb_library_crawler
    st = mb_library_crawler.get_crawler_status()
    if st.get("running") or not _work_pending(st):
        return False
    script = os.path.join(app_dir, "ingest", "scripts", "start_mb_crawler.sh")
    if not os.path.exists(script):
        return False
    # the script nohup/setsid's the crawler and returns at once; timeout so a stuck script can't wedge us
    subprocess.run(["/bin/bash", script], cwd=app_dir, timeout=30,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if logger:
        logger.info("Crawler Supervisor: started MusicBrainz crawler")
    return True


def start(app_dir, logger=None, interval=60):
    def loop():
        time.sleep(5)
        while True:
            try:
                check_once(app_dir, logger)
            except Exception as e:
                if logger:
                    logger.error(f"Crawler Supervisor Error: {e}")
            time.sleep(interval)
    t = threading.Thread(target=loop, daemon=True, name="CrawlerSupervisorThread")
    t.start()
    return t
