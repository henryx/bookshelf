"""Revision 0006: PostgreSQL's indexes on foreign keys, which Firebird makes itself."""

from collections.abc import Callable, Iterator
from types import ModuleType

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from flask import Flask
from raw_db import BACKEND, RawConnection, raw

from bookshelf.config import DatabaseBackend
from bookshelf.db import get_engine, get_session
from bookshelf.db.schema import init_db
from bookshelf.db.schema.revisions import MIGRATIONS

REVISION: ModuleType = ScriptDirectory(str(MIGRATIONS)).get_revision("0006").module

# The tables whose foreign key columns the revision indexes on PostgreSQL.
TABLES = ("BOOK_AUTHORS", "COLLECTION_BOOKS", "LOGIN_FAILURES")
# The indexes it adds, and their columns.
NEW_INDEXES = {
    "IDX_BOOK_AUTHORS_AUTHOR": ["AUTHOR_ID"],
    "IDX_COLLECTION_BOOKS_BOOK": ["BOOK_ID"],
    "IDX_LOGIN_FAILURES_USER": ["ID"],
}

_INDEXES = {
    DatabaseBackend.FIREBIRD: (
        "SELECT TRIM(i.RDB$INDEX_NAME), TRIM(s.RDB$FIELD_NAME) FROM RDB$INDICES i "
        "JOIN RDB$INDEX_SEGMENTS s ON s.RDB$INDEX_NAME = i.RDB$INDEX_NAME "
        "WHERE i.RDB$RELATION_NAME = ? ORDER BY 1, s.RDB$FIELD_POSITION"
    ),
    DatabaseBackend.POSTGRESQL: (
        "SELECT UPPER(i.relname), UPPER(a.attname) FROM pg_catalog.pg_index x "
        "JOIN pg_catalog.pg_class i ON i.oid = x.indexrelid "
        "JOIN pg_catalog.pg_class t ON t.oid = x.indrelid "
        "CROSS JOIN LATERAL UNNEST(x.indkey) WITH ORDINALITY AS k(attnum, n) "
        "JOIN pg_catalog.pg_attribute a "
        "ON a.attrelid = x.indrelid AND a.attnum = k.attnum "
        "WHERE t.relnamespace = current_schema()::regnamespace "
        "AND t.relname = LOWER(?) ORDER BY 1, k.n"
    ),
}


def _indexes(conn: RawConnection) -> dict[str, list[str]]:
    """Every index of TABLES (keys' included), with its columns in order."""
    found: dict[str, list[str]] = {}
    with conn.cursor() as cur:
        for table in TABLES:
            cur.execute(_INDEXES[BACKEND], (table,))
            for index, column in cur.fetchall():
                found.setdefault(str(index), []).append(str(column))
    conn.commit()
    return found


@pytest.fixture
def v5_conn(
    empty_db_app: Flask, migrations: Callable[..., None]
) -> Iterator[RawConnection]:
    """
    A connection to a database at revision 0005; init_db then knows the
    revisions up to 0006 only, so later ones do not change what these tests see.
    """
    migrations(last="0005")
    with empty_db_app.app_context():
        init_db(get_engine())
        conn = raw(get_session())
        migrations(last="0006")
        yield conn


def _run_revision(apply: Callable[[], None]) -> None:
    """Run the revision's upgrade or downgrade as init_db does, then end its work."""
    with (
        get_engine().connect() as conn,
        Operations.context(MigrationContext.configure(conn)),
    ):
        apply()


@pytest.mark.postgresql
def test_upgrade_indexes_the_foreign_keys(v5_conn: RawConnection):
    before = _indexes(v5_conn)
    assert not NEW_INDEXES.keys() & before.keys()

    init_db(get_engine())

    assert _indexes(v5_conn) == before | NEW_INDEXES


@pytest.mark.postgresql
@pytest.mark.parametrize("applied", range(len(REVISION.CHANGES) + 1))
def test_rollback_after_failing_at_each_change(v5_conn: RawConnection, applied: int):
    """`upgrade` stopped after `applied` changes: downgrade restores revision 0005."""
    before = _indexes(v5_conn)
    with get_engine().connect() as conn:
        for change in REVISION.CHANGES[:applied]:
            change.apply(conn)

    _run_revision(REVISION.downgrade)
    _run_revision(REVISION.downgrade)  # a second time changes nothing more

    assert _indexes(v5_conn) == before


@pytest.mark.postgresql
def test_upgrade_runs_again(v5_conn: RawConnection):
    before = _indexes(v5_conn)

    _run_revision(REVISION.upgrade)
    _run_revision(REVISION.upgrade)

    assert _indexes(v5_conn) == before | NEW_INDEXES


@pytest.mark.firebird
def test_firebird_is_left_as_it_is(v5_conn: RawConnection):
    """Firebird indexes every foreign key itself: the revision adds nothing."""
    before = _indexes(v5_conn)
    assert ["AUTHOR_ID"] in before.values()
    assert ["BOOK_ID"] in before.values()

    init_db(get_engine())
    _run_revision(REVISION.downgrade)

    assert _indexes(v5_conn) == before
