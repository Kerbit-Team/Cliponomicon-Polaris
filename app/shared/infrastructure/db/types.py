from datetime import UTC, datetime

from sqlalchemy import DateTime, String
from sqlalchemy.dialects import mysql

# DATETIME(6) in MySQL and MariaDB (microseconds), plain DateTime elsewhere (B-125).
# Rows of the same second keep their real order when sorted by date.
PreciseDateTime = DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


# A name of up to 100 characters that cannot be repeated with other case or accents: «Ana», «ana» and «Aná» are the same
# one. MySQL and MariaDB compare so by default; PostgreSQL needs this collation, which a migration creates (B-096).
UniqueName = String(100).with_variant(String(100, collation="polaris_names"), "postgresql")


def utc_now() -> datetime:
    """Now in naive UTC, as the DATETIME columns store it.

    Why it exists:
        A database default (``CURRENT_TIMESTAMP``) has no fractions of a second
        unless written per engine (``CURRENT_TIMESTAMP(6)`` in MySQL), so the
        precise columns get their value from the code, which works on every
        engine (B-096).
    """
    return datetime.now(UTC).replace(tzinfo=None)
