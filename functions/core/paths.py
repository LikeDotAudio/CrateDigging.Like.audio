"""Path containment checks (B-01). Uses realpath + commonpath, never str.startswith."""
import os


def is_under(path, roots):
    """True when realpath(path) is inside one of `roots` (each realpath'd)."""
    try:
        real = os.path.realpath(path)
    except (TypeError, ValueError):
        return False
    for root in roots:
        r = os.path.realpath(root)
        try:
            if os.path.commonpath([real, r]) == r:
                return True
        except ValueError:
            continue
    return False


def safe_path_under(roots, path):
    """realpath(path) if it lies under one of `roots`, else None."""
    return os.path.realpath(path) if path and is_under(path, roots) else None
