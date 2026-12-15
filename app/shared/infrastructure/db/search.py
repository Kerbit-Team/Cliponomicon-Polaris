"""Text searches that answer the same on every engine (B-096)."""

from sqlalchemy import ColumnElement, String, literal
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement


class _Plain(FunctionElement):
    """A text ready to be compared with ``ILIKE``, without accents where the engine would mind them."""

    type = String()
    inherit_cache = True


@compiles(_Plain)
def _as_it_is(element, compiler, **kw) -> str:
    return compiler.process(element.clauses, **kw)


@compiles(_Plain, "postgresql")
def _without_accents(element, compiler, **kw) -> str:
    return f'unaccent({compiler.process(element.clauses, **kw)} COLLATE "default")'


def matches_text(column, pattern: str, *, escape: str | None = None) -> ColumnElement[bool]:
    """``column`` is like ``pattern`` (with its ``%``), whatever the case and the accents.

    Why it exists:
        The default collations of MySQL and MariaDB ignore case and accents:
        «cancion» finds «Canción». PostgreSQL needs ``unaccent``, and refuses
        ``ILIKE`` on a column with the collation of ``UniqueName``, so it is
        compared with the collation of the database.
    """
    return _Plain(column).ilike(_Plain(literal(pattern, String())), escape=escape)
