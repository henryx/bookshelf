"""Revision 0009: COLLECTION_BOOKS emptied, USERS.COLLECTION_ID NOT NULL, BOOK_MATCHES."""

from collections.abc import Callable, Iterator
from types import ModuleType
from uuid import UUID, uuid4

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from flask import Flask
from raw_db import BACKEND, RawConnection, raw

from bookshelf.db import get_engine, get_session
from bookshelf.db.catalog import (
    column_nullable,
    function_exists,
    table_exists,
    trigger_exists,
)
from bookshelf.db.schema import init_db
from bookshelf.db.schema.revisions import MIGRATIONS

REVISION: ModuleType = ScriptDirectory(str(MIGRATIONS)).get_revision("0009").module
CHANGES = REVISION.changes(BACKEND)

ANN, BOB = uuid4(), uuid4()
DUNE = uuid4()


def _run(conn: RawConnection, sql: str, *params: object) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)
    conn.commit()


def _rows(conn: RawConnection, sql: str) -> list[tuple]:
    """The rows committed by now, in a transaction of their own."""
    if conn.is_active():
        conn.commit()
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = [tuple(row) for row in cur.fetchall()]
    conn.commit()
    return rows


def _add_user(conn: RawConnection, user: UUID, email: str) -> None:
    _run(
        conn,
        "INSERT INTO USERS (ID, EMAIL, PASSWORD_HASH) VALUES (?, ?, 'hash')",
        user,
        email,
    )


def _nullable() -> bool:
    with get_engine().connect() as conn:
        return column_nullable(conn, "USERS", "COLLECTION_ID")


def _run_revision(apply: Callable[[], None]) -> None:
    """Run the revision's upgrade or downgrade as init_db does, then end its work."""
    with (
        get_engine().connect() as conn,
        Operations.context(MigrationContext.configure(conn)),
    ):
        apply()


def _check_collections_kept(conn: RawConnection) -> None:
    items = _rows(conn, "SELECT COLLECTION_ID, BOOK_ID, COPIES FROM COLLECTION_ITEMS")
    assert items == [(ANN, DUNE, 2)]
    assert _rows(conn, "SELECT USER_ID, BOOK_ID, IS_READ, SCORE FROM USER_BOOKS") == [
        (ANN, DUNE, True, 4)
    ]


@pytest.fixture
def v8_conn(
    empty_db_app: Flask, migrations: Callable[..., None]
) -> Iterator[RawConnection]:
    """
    A connection to a database at revision 0008, as the previous release's
    still open during the upgrade: Ann owns Dune (2 copies, read, scored 4),
    in COLLECTION_BOOKS too, and Bob nothing. init_db then knows the
    revisions up to 0009 only.
    """
    migrations(last="0008")
    with empty_db_app.app_context():
        init_db(get_engine())
        conn = raw(get_session())
        _add_user(conn, ANN, "ann@example.com")
        _add_user(conn, BOB, "bob@example.com")
        _run(conn, "INSERT INTO BOOKS (ID, TITLE) VALUES (?, 'Dune')", DUNE)
        _run(
            conn,
            "INSERT INTO COLLECTION_BOOKS (USER_ID, BOOK_ID, COPIES, IS_READ, SCORE) "
            "VALUES (?, ?, 2, TRUE, 4)",
            ANN,
            DUNE,
        )
        migrations(last="0009")
        yield conn


def test_upgrade_empties_the_old_table_only(v8_conn: RawConnection):
    init_db(get_engine())

    assert _rows(v8_conn, "SELECT BOOK_ID FROM COLLECTION_BOOKS") == []
    _check_collections_kept(v8_conn)
    with get_engine().connect() as conn:
        assert not trigger_exists(conn, "TRG_COLLECTION_BOOKS")
        assert not function_exists(conn, "TRG_COLLECTION_BOOKS")


def test_every_user_must_have_a_collection(v8_conn: RawConnection):
    init_db(get_engine())

    assert not _nullable()
    # The previous release names none for a new user: the trigger still does.
    new = uuid4()
    _add_user(v8_conn, new, "new@example.com")
    assert (new,) in _rows(v8_conn, "SELECT COLLECTION_ID FROM USERS")


def test_a_user_without_a_collection_is_given_one(v8_conn: RawConnection):
    _run(v8_conn, "UPDATE USERS SET COLLECTION_ID = NULL WHERE ID = ?", BOB)
    _run(v8_conn, "DELETE FROM COLLECTIONS WHERE ID = ?", BOB)

    init_db(get_engine())

    assert sorted(_rows(v8_conn, "SELECT COLLECTION_ID FROM USERS")) == sorted(
        [(ANN,), (BOB,)]
    )


@pytest.mark.postgresql
def test_postgresql_loses_book_matches(v8_conn: RawConnection):
    """Made here as 1.7.0 and 1.8.0 do: this release's init_db no longer makes it."""
    _run(
        v8_conn,
        "CREATE FUNCTION BOOK_MATCHES (P_BOOK_ID UUID, P_BOOK_TITLE VARCHAR, "
        "P_BOOK_ISBN VARCHAR(18), P_SEARCH_TEXT VARCHAR, P_ISBN_TEXT VARCHAR, "
        "P_ISBN_13_TEXT VARCHAR, P_AUTHOR_FILTER UUID) RETURNS BOOLEAN "
        "LANGUAGE SQL STABLE AS $$ SELECT SEARCH_MATCHES(P_BOOK_TITLE, P_SEARCH_TEXT) $$",
    )

    init_db(get_engine())

    with get_engine().connect() as conn:
        assert not function_exists(conn, "BOOK_MATCHES")
        assert function_exists(conn, "MATCHING_BOOKS")


@pytest.mark.firebird
def test_firebird_keeps_book_matches(v8_conn: RawConnection):
    init_db(get_engine())

    with get_engine().connect() as conn:
        assert function_exists(conn, "BOOK_MATCHES")


def test_the_previous_release_still_deletes_a_book(v8_conn: RawConnection):
    """Its delete_book deletes the book's rows from the old table first."""
    init_db(get_engine())
    _run(v8_conn, "DELETE FROM COLLECTION_ITEMS WHERE BOOK_ID = ?", DUNE)

    _run(v8_conn, "DELETE FROM COLLECTION_BOOKS WHERE BOOK_ID = ?", DUNE)
    _run(v8_conn, "DELETE FROM BOOKS WHERE ID = ?", DUNE)

    assert _rows(v8_conn, "SELECT ID FROM BOOKS") == []


@pytest.mark.parametrize("applied", range(len(CHANGES) + 1))
def test_rollback_after_failing_at_each_change(v8_conn: RawConnection, applied: int):
    """
    `upgrade` stopped after `applied` changes: downgrade leaves what the
    previous release works with, and the upgrade runs again.
    """
    with get_engine().connect() as conn:
        for change in CHANGES[:applied]:
            change.apply(conn)

    _run_revision(REVISION.downgrade)
    _run_revision(REVISION.downgrade)  # a second time changes nothing more

    assert _nullable()
    _check_collections_kept(v8_conn)
    with get_engine().connect() as conn:
        assert table_exists(conn, "COLLECTION_BOOKS")

    _run_revision(REVISION.upgrade)
    _run_revision(REVISION.upgrade)

    assert not _nullable()
    _check_collections_kept(v8_conn)
