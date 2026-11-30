"""Cheap log tails (B-08): seek to the end and read only the last ~64 KB instead of the whole file."""
import os


def tail_lines(path, n=15, max_bytes=64 * 1024):
    """Last `n` non-empty, stripped lines of `path` ([] if missing/unreadable)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", errors="ignore").splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]          # first line is probably cut in half
    return [l.strip() for l in lines if l.strip()][-n:]
