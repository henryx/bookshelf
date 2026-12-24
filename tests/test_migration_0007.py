"""Revision 0007: USER_SESSIONS, the logins still open."""

from collections.abc import Callable, Iterator
from datetime import datetime
from types import ModuleType
from uuid import uuid4

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from flask import Flask
from raw_db import BACKEND, RawConnection, raw, table_columns, table_constraints

from bookshelf.config import DatabaseBackend
from bookshelf.db import get_engine, get_session
from bookshelf.db.catalog import index_exists
from bookshelf.db.schema import init_db
from bookshelf.db.schema.revisions import MIGRATIONS

REVISION: ModuleType = ScriptDirectory(str(MIGRATIONS)).get_revision("0007").module
CHANGES = REVISION.CHANGES + (
    REVISION.POSTGRESQL_CHANGES if BACKEND is DatabaseBackend.POSTGRESQL else []
)

USER_ID = uuid4()
COLUMNS = ["ID", "USER_ID", "CREATED_AT"]


@pytest.fixture
def v6_conn(
    empty_db_app: Flask, migrations: Callable[..., None]
) -> Iterator[RawConnection]:
    """
    A connection to a database at revision 0006, holding a user, as the
    previous release's still open during the upgrade; init_db then knows the
    revisions up to 0007 only.
    """
    migrations(last="0006")
    with empty_db_app.app_context():
        init_db(get_engine())
        conn = raw(get_session())
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO USERS (ID, EMAIL, PASSWORD_HASH) VALUES (?, ?, 'hash')",
                (USER_ID, "reader@example.com"),
            )
        conn.commit()
        migrations(last="0007")
        yield conn


def _refresh(conn: RawConnection) -> None:
    """End `conn`'s transaction, if any: its next one sees what others did."""
    if conn.is_active():
        conn.commit()


def _run_revision(apply: Callable[[], None]) -> None:
    """Run the revision's upgrade or downgrade as init_db does, then end its work."""
    with (
        get_engine().connect() as conn,
        Operations.context(MigrationContext.configure(conn)),
    ):
        apply()


def _count(conn: RawConnection, table: str) -> object:
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {table}")
        row = cur.fetchone()
    assert row is not None
    return row[0]


def test_upgrade_adds_the_table(v6_conn: RawConnection):
    init_db(get_engine())
    _refresh(v6_conn)

    assert table_columns(v6_conn, "USER_SESSIONS") == COLUMNS
    assert table_constraints(v6_conn, "USER_SESSIONS") == {
        "PK_USER_SESSIONS",
        "FK_USER_SESSIONS_USER",
    }
    assert _count(v6_conn, "USERS") == 1


def test_deleting_a_user_deletes_their_sessions(v6_conn: RawConnection):
    init_db(get_engine())
    _refresh(v6_conn)
    with v6_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO USER_SESSIONS (ID, USER_ID, CREATED_AT) VALUES (?, ?, ?)",
            (uuid4(), USER_ID, datetime(2026, 12, 23)),
        )
        cur.execute("DELETE FROM USERS")

    assert _count(v6_conn, "USER_SESSIONS") == 0


@pytest.mark.postgresql
def test_postgresql_indexes_the_users(v6_conn: RawConnection):
    init_db(get_engine())

    with get_engine().connect() as conn:
        assert index_exists(conn, "IDX_USER_SESSIONS_USER")


@pytest.mark.parametrize("applied", range(len(CHANGES) + 1))
def test_rollback_after_failing_at_each_change(v6_conn: RawConnection, applied: int):
    """`upgrade` stopped after `applied` changes: downgrade restores revision 0006."""
    with get_engine().connect() as conn:
        for change in CHANGES[:applied]:
            change.apply(conn)

    _run_revision(REVISION.downgrade)
    _run_revision(REVISION.downgrade)  # a second time changes nothing more
    _refresh(v6_conn)

    assert table_columns(v6_conn, "USER_SESSIONS") == []
    assert _count(v6_conn, "USERS") == 1


def test_upgrade_runs_again(v6_conn: RawConnection):
    _run_revision(REVISION.upgrade)
    _run_revision(REVISION.upgrade)
    _refresh(v6_conn)

    assert table_columns(v6_conn, "USER_SESSIONS") == COLUMNS
