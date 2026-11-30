"""Time lock for radio playlogs and charts.

The past is locked: anything before this year (CBC playlogs, CBC Top 20, Billboard Hot 100) is never fetched from
the network again, and any finished day / week already in the database is never fetched again either.
Only the current year's new days / weeks are captured.
"""
from datetime import date, datetime


def _as_date(d):
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    s = str(d).replace("-", "")[:8]
    return datetime.strptime(s, "%Y%m%d").date()


def before_this_year(d):
    return _as_date(d).year < date.today().year


def locked(d, already_in_db):
    """True = do not fetch. Past years always; past days of this year once they're in the DB."""
    d = _as_date(d)
    if d.year < date.today().year:
        return True
    return bool(already_in_db) and d < date.today()
