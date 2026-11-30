#!/usr/bin/env python3
"""Small shared date helpers: meteorological season and ISO date normalisation."""

from datetime import date, datetime
from email.utils import parsedate_to_datetime
from typing import Optional, Union

_SEASON_BY_MONTH = {
    12: "Winter", 1: "Winter", 2: "Winter",
    3: "Spring", 4: "Spring", 5: "Spring",
    6: "Summer", 7: "Summer", 8: "Summer",
    9: "Fall", 10: "Fall", 11: "Fall",
}


def season_for_date(d: Optional[Union[date, datetime]]) -> Optional[str]:
    """Winter Dec-Feb, Spring Mar-May, Summer Jun-Aug, Fall Sep-Nov; None for no date."""
    if not d:
        return None
    return _SEASON_BY_MONTH[d.month]


def to_iso_date(value) -> Optional[str]:
    """
    Normalises a date-ish value to 'YYYY-MM-DD'. Accepts date/datetime, ISO strings
    ('2026-11-29', '2026-11-29T10:00:00Z') and RFC-822 strings
    ('Sun, 29 Nov 2026 10:00:00 -0000', as served by Apple's RSS). Returns None if unparseable.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    s = str(value).strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except (TypeError, ValueError, IndexError):
        pass
    for fmt in ("%d %b %Y", "%b %d, %Y", "%B %d, %Y", "%Y%m%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None
