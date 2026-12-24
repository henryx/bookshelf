"""Revision 0010: COLLECTION_BOOKS dropped."""

from collections.abc import Callable, Iterator
from types import ModuleType
from uuid import uuid4

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from flask import Flask
from raw_db import RawConnection, raw, table_columns

from bookshelf.db import get_engine, get_session
from bookshelf.db.schema import init_db
from bookshelf.db.schema.revisions import MIGRATIONS

REVISION: ModuleType = ScriptDirectory(str(MIGRATIONS)).get_revision("0010").module

ANN, DUNE = uuid4(), uuid4()


def _run(conn: RawConnection, sql: str, *params: object) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)
    conn.commit()


def _count(conn: RawConnection, table: str) -> object:
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {table}")
        row = cur.fetchone()
    conn.commit()
    assert row is not None
    return row[0]


def _run_revision(apply: Callable[[], None]) -> None:
    """Run the revision's upgrade or downgrade as init_db does, then end its work."""
    with (
        get_engine().connect() as conn,
        Operations.context(MigrationContext.configure(conn)),
    ):
        apply()


@pytest.fixture
def v9_conn(
    empty_db_app: Flask, migrations: Callable[..., None]
) -> Iterator[RawConnection]:
    """
    A connection to a database at revision 0009, as the previous release's
    still open during the upgrade: Ann has Dune in her collection. init_db
    then knows the revisions up to 0010 only.
    """
    migrations(last="0009")
    with empty_db_app.app_context():
        init_db(get_engine())
        conn = raw(get_session())
        _run(
            conn,
            "INSERT INTO USERS (ID, EMAIL, PASSWORD_HASH) "
            "VALUES (?, 'ann@example.com', 'hash')",
            ANN,
        )
        _run(conn, "INSERT INTO BOOKS (ID, TITLE) VALUES (?, 'Dune')", DUNE)
        _run(
            conn,
            "INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID) "
            "SELECT COLLECTION_ID, ? FROM USERS",
            DUNE,
        )
        assert table_columns(conn, "COLLECTION_BOOKS")
        conn.commit()
        migrations(last="0010")
        yield conn


def test_upgrade_drops_the_table_only(v9_conn: RawConnection):
    init_db(get_engine())

    assert table_columns(v9_conn, "COLLECTION_BOOKS") == []
    assert _count(v9_conn, "COLLECTION_ITEMS") == 1


def test_the_previous_release_still_deletes_users_and_books(v9_conn: RawConnection):
    """COLLECTION_BOOKS had foreign keys to both."""
    init_db(get_engine())

    _run(v9_conn, "DELETE FROM USERS WHERE ID = ?", ANN)
    _run(v9_conn, "DELETE FROM BOOKS WHERE ID = ?", DUNE)

    assert _count(v9_conn, "COLLECTIONS") == 0
    assert _count(v9_conn, "BOOKS") == 0


def test_upgrade_and_downgrade_run_again(v9_conn: RawConnection):
    """After a crash too: downgrade, which leaves the table dropped, then upgrade."""
    for apply in (REVISION.downgrade, REVISION.upgrade, REVISION.upgrade):
        _run_revision(apply)
    for apply in (REVISION.downgrade, REVISION.downgrade, REVISION.upgrade):
        _run_revision(apply)

    assert table_columns(v9_conn, "COLLECTION_BOOKS") == []
    assert _count(v9_conn, "COLLECTION_ITEMS") == 1
