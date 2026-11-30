"""Server logging (B-11): drop werkzeug access lines for polling endpoints; optional rotating file handler."""
import logging
import logging.handlers
import os

POLLING_PATHS = (
    "/api/live_activity", "/api/covers/status", "/api/library/counts", "/api/summary",
    "/api/musicbrainz/crawler_status", "/api/discoveries", "/api/download_cart", "/api/crates",
    "/api/status", "/static/",
)


class PollingPathFilter(logging.Filter):
    """Drops werkzeug request lines ('... "GET /path HTTP/1.1" 200 -') for the polling paths."""

    def __init__(self, paths=POLLING_PATHS):
        super().__init__()
        self.paths = tuple(paths)

    def filter(self, record):
        try:
            msg = record.getMessage()
        except Exception:
            return True
        i = msg.find('"GET ')
        if i < 0:
            return True                # only GET polling lines are dropped; POSTs and errors stay
        path = msg[i + 5:].split(" ", 1)[0]
        return not any(path.startswith(p) for p in self.paths)


def quiet_polling_access_logs(paths=POLLING_PATHS):
    lg = logging.getLogger("werkzeug")
    if not any(isinstance(f, PollingPathFilter) for f in lg.filters):
        lg.addFilter(PollingPathFilter(paths))


def add_rotating_file_handler(path, max_bytes=5 * 1024 * 1024, backups=3, logger_names=("", "werkzeug")):
    """Attach a RotatingFileHandler to the given loggers (root by default). Returns the handler."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    h = logging.handlers.RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backups)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    for n in logger_names:
        logging.getLogger(n).addHandler(h)
    return h


def configure_server_logging(level=logging.INFO):
    """Called once by the server entry point (replaces the basicConfig modules used to run at import time).
    stdout/stderr still go wherever the launcher redirects them (logs/web_app.log); set CRATE_LOG_FILE to also
    write a rotating log (5 MB x 3)."""
    if not logging.getLogger().handlers:
        logging.basicConfig(level=level, format="%(asctime)s [%(levelname)s] %(message)s")
    quiet_polling_access_logs()
    path = os.environ.get("CRATE_LOG_FILE")
    if path:
        add_rotating_file_handler(path)
