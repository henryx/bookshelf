"""Revision 0008: collections users can share, filled and kept from COLLECTION_BOOKS."""

from collections.abc import Callable, Iterator
from types import ModuleType
from uuid import UUID, uuid4

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from flask import Flask
from raw_db import BACKEND, RawConnection, raw, table_columns

from bookshelf.db import get_engine, get_session
from bookshelf.db.catalog import function_exists, index_exists, trigger_exists
from bookshelf.db.schema import init_db
from bookshelf.db.schema.revisions import MIGRATIONS

REVISION: ModuleType = ScriptDirectory(str(MIGRATIONS)).get_revision("0008").module
CHANGES = REVISION.changes(BACKEND)
TRIGGERS = (
    "TRG_USERS_COLLECTION",
    "TRG_USERS_COLLECTION_DELETED",
    "TRG_COLLECTION_BOOKS",
)

ANN, BOB = uuid4(), uuid4()
DUNE, EMMA = uuid4(), uuid4()


def _run(conn: RawConnection, sql: str, *params: object) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)
    conn.commit()


def _rows(conn: RawConnection, sql: str, *params: object) -> list[tuple]:
    """The rows committed by now, in a transaction of their own."""
    if conn.is_active():
        conn.commit()
    with conn.cursor() as cur:
        cur.execute(sql, params)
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


def _own(
    conn: RawConnection,
    user: UUID,
    book: UUID,
    copies: int = 1,
    read: bool = False,
    score: int | None = None,
) -> None:
    """Add a book to a user's collection as the previous release does."""
    _run(
        conn,
        "INSERT INTO COLLECTION_BOOKS (USER_ID, BOOK_ID, COPIES, IS_READ, SCORE) "
        "VALUES (?, ?, ?, ?, ?)",
        user,
        book,
        copies,
        read,
        score,
    )


def _share(conn: RawConnection) -> None:
    """Move Bob into Ann's collection, as this release will."""
    _run(
        conn,
        "UPDATE USERS SET COLLECTION_ID = "
        "(SELECT a.COLLECTION_ID FROM USERS a WHERE a.ID = ?) WHERE ID = ?",
        ANN,
        BOB,
    )


def _items(conn: RawConnection, user: UUID) -> dict[UUID, int]:
    """The books of the user's collection, with their copies."""
    return {
        book: copies
        for book, copies in _rows(
            conn,
            "SELECT i.BOOK_ID, i.COPIES FROM COLLECTION_ITEMS i "
            "JOIN USERS u ON u.COLLECTION_ID = i.COLLECTION_ID WHERE u.ID = ?",
            user,
        )
    }


def _user_books(conn: RawConnection, user: UUID) -> dict[UUID, tuple[bool, int | None]]:
    """The user's read and score of each book."""
    return {
        book: (read, score)
        for book, read, score in _rows(
            conn,
            "SELECT BOOK_ID, IS_READ, SCORE FROM USER_BOOKS WHERE USER_ID = ?",
            user,
        )
    }


def _run_revision(apply: Callable[[], None]) -> None:
    """Run the revision's upgrade or downgrade as init_db does, then end its work."""
    with (
        get_engine().connect() as conn,
        Operations.context(MigrationContext.configure(conn)),
    ):
        apply()


@pytest.fixture
def v7_conn(
    empty_db_app: Flask, migrations: Callable[..., None]
) -> Iterator[RawConnection]:
    """
    A connection to a database at revision 0007, as the previous release's
    still open during the upgrade: Ann owns Dune (2 copies, read, scored 4)
    and Emma, Bob owns Dune. init_db then knows the revisions up to 0008 only.
    """
    migrations(last="0007")
    with empty_db_app.app_context():
        init_db(get_engine())
        conn = raw(get_session())
        _add_user(conn, ANN, "ann@example.com")
        _add_user(conn, BOB, "bob@example.com")
        for book, title in ((DUNE, "Dune"), (EMMA, "Emma")):
            _run(conn, "INSERT INTO BOOKS (ID, TITLE) VALUES (?, ?)", book, title)
        _own(conn, ANN, DUNE, copies=2, read=True, score=4)
        _own(conn, ANN, EMMA)
        _own(conn, BOB, DUNE)
        migrations(last="0008")
        yield conn


@pytest.fixture
def v8_conn(v7_conn: RawConnection) -> RawConnection:
    """v7_conn, once init_db has upgraded its database."""
    init_db(get_engine())
    return v7_conn


# Filling the new tables


def test_each_user_gets_a_collection_of_their_own(v8_conn: RawConnection):
    collections = _rows(v8_conn, "SELECT COLLECTION_ID FROM USERS")

    assert None not in {collection for (collection,) in collections}
    assert len(set(collections)) == 2
    assert _items(v8_conn, ANN) == {DUNE: 2, EMMA: 1}
    assert _items(v8_conn, BOB) == {DUNE: 1}


def test_read_and_score_are_kept_per_user(v8_conn: RawConnection):
    assert _user_books(v8_conn, ANN) == {DUNE: (True, 4), EMMA: (False, None)}
    assert _user_books(v8_conn, BOB) == {DUNE: (False, None)}


# The previous release's writes after the upgrade


def test_a_new_user_gets_a_collection(v8_conn: RawConnection):
    user = uuid4()
    _add_user(v8_conn, user, "new@example.com")
    _own(v8_conn, user, EMMA, copies=3, read=True, score=5)

    assert _items(v8_conn, user) == {EMMA: 3}
    assert _user_books(v8_conn, user) == {EMMA: (True, 5)}


def test_a_book_added_is_copied(v8_conn: RawConnection):
    _own(v8_conn, BOB, EMMA, copies=3, read=True, score=5)

    assert _items(v8_conn, BOB) == {DUNE: 1, EMMA: 3}
    assert _user_books(v8_conn, BOB)[EMMA] == (True, 5)
    assert _items(v8_conn, ANN)[EMMA] == 1


def test_a_book_already_in_the_new_tables_is_overwritten(v8_conn: RawConnection):
    """Added by this release, then by the previous one, which does not see it."""
    _run(
        v8_conn,
        "INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID, COPIES) "
        "SELECT u.COLLECTION_ID, b.ID, 7 FROM USERS u CROSS JOIN BOOKS b "
        "WHERE u.ID = ? AND b.ID = ?",
        BOB,
        EMMA,
    )

    _own(v8_conn, BOB, EMMA, copies=3)

    assert _items(v8_conn, BOB)[EMMA] == 3


def test_changes_are_copied(v8_conn: RawConnection):
    _run(
        v8_conn,
        "UPDATE COLLECTION_BOOKS SET COPIES = 5, IS_READ = FALSE, SCORE = NULL "
        "WHERE USER_ID = ? AND BOOK_ID = ?",
        ANN,
        DUNE,
    )

    assert _items(v8_conn, ANN)[DUNE] == 5
    assert _user_books(v8_conn, ANN)[DUNE] == (False, None)
    assert _items(v8_conn, BOB)[DUNE] == 1


def test_an_update_copies_only_what_it_changes(v8_conn: RawConnection):
    """Copies set meanwhile in the new tables stay."""
    _run(v8_conn, "UPDATE COLLECTION_ITEMS SET COPIES = 9 WHERE BOOK_ID = ?", DUNE)

    _run(v8_conn, "UPDATE COLLECTION_BOOKS SET SCORE = 1 WHERE USER_ID = ?", ANN)

    assert _items(v8_conn, ANN)[DUNE] == 9
    assert _user_books(v8_conn, ANN)[DUNE] == (True, 1)


def test_an_update_brings_back_no_removed_book(v8_conn: RawConnection):
    _run(v8_conn, "DELETE FROM COLLECTION_ITEMS WHERE BOOK_ID = ?", DUNE)
    _run(v8_conn, "DELETE FROM USER_BOOKS WHERE BOOK_ID = ?", DUNE)

    _run(
        v8_conn,
        "UPDATE COLLECTION_BOOKS SET COPIES = 5, SCORE = 1 WHERE USER_ID = ?",
        ANN,
    )

    assert DUNE not in _items(v8_conn, ANN)
    assert DUNE not in _user_books(v8_conn, ANN)


def test_a_book_removed_is_removed(v8_conn: RawConnection):
    _run(
        v8_conn,
        "DELETE FROM COLLECTION_BOOKS WHERE USER_ID = ? AND BOOK_ID = ?",
        ANN,
        DUNE,
    )

    assert _items(v8_conn, ANN) == {EMMA: 1}
    assert _user_books(v8_conn, ANN) == {EMMA: (False, None)}
    assert _items(v8_conn, BOB) == {DUNE: 1}


# Shared collections


def test_a_book_removed_from_a_shared_collection_is_removed_for_all(
    v8_conn: RawConnection,
):
    _share(v8_conn)

    _run(
        v8_conn,
        "DELETE FROM COLLECTION_BOOKS WHERE USER_ID = ? AND BOOK_ID = ?",
        ANN,
        DUNE,
    )

    assert _items(v8_conn, BOB) == {EMMA: 1}
    assert DUNE not in _user_books(v8_conn, BOB)


def test_deleting_a_member_keeps_the_shared_books(v8_conn: RawConnection):
    """Their COLLECTION_BOOKS rows go too, but not the books the others share."""
    _share(v8_conn)

    _run(v8_conn, "DELETE FROM USERS WHERE ID = ?", ANN)

    assert _items(v8_conn, BOB) == {DUNE: 2, EMMA: 1}
    assert _user_books(v8_conn, ANN) == {}
    assert _user_books(v8_conn, BOB) == {DUNE: (False, None)}


def test_deleting_the_last_member_deletes_the_collection(v8_conn: RawConnection):
    _run(v8_conn, "DELETE FROM USERS WHERE ID = ?", ANN)

    assert _rows(v8_conn, "SELECT ID FROM COLLECTIONS") == [(BOB,)]
    assert _rows(v8_conn, "SELECT BOOK_ID FROM COLLECTION_ITEMS") == [(DUNE,)]
    # In nobody's collection any more: it can be deleted.
    _run(v8_conn, "DELETE FROM BOOKS WHERE ID = ?", EMMA)


def test_deleting_every_user_deletes_every_collection(v8_conn: RawConnection):
    _share(v8_conn)

    _run(v8_conn, "DELETE FROM USERS")

    # Bob's own collection was left without users by _share, not by a deletion.
    assert _rows(v8_conn, "SELECT ID FROM COLLECTIONS") == [(BOB,)]


# Running it


@pytest.mark.postgresql
def test_postgresql_indexes_the_foreign_keys(v8_conn: RawConnection):
    with get_engine().connect() as conn:
        for index in (
            "IDX_USERS_COLLECTION",
            "IDX_COLLECTION_ITEMS_BOOK",
            "IDX_USER_BOOKS_BOOK",
        ):
            assert index_exists(conn, index)


@pytest.mark.parametrize("applied", range(len(CHANGES) + 1))
def test_rollback_after_failing_at_each_change(v7_conn: RawConnection, applied: int):
    """`upgrade` stopped after `applied` changes: downgrade restores revision 0007."""
    users = table_columns(v7_conn, "USERS")
    owned = _rows(v7_conn, "SELECT * FROM COLLECTION_BOOKS ORDER BY USER_ID, BOOK_ID")
    with get_engine().connect() as conn:
        for change in CHANGES[:applied]:
            change.apply(conn)

    _run_revision(REVISION.downgrade)
    _run_revision(REVISION.downgrade)  # a second time changes nothing more

    with get_engine().connect() as conn:
        for trigger in TRIGGERS:
            assert not trigger_exists(conn, trigger)
            assert not function_exists(conn, trigger)
    for table in ("COLLECTIONS", "COLLECTION_ITEMS", "USER_BOOKS"):
        assert table_columns(v7_conn, table) == []
    assert table_columns(v7_conn, "USERS") == users
    assert (
        _rows(v7_conn, "SELECT * FROM COLLECTION_BOOKS ORDER BY USER_ID, BOOK_ID")
        == owned
    )
    # Its writes still work, with no trigger left behind.
    _own(v7_conn, BOB, EMMA)


def test_upgrade_runs_again(v7_conn: RawConnection):
    _run_revision(REVISION.upgrade)
    _run_revision(REVISION.upgrade)

    assert _items(v7_conn, ANN) == {DUNE: 2, EMMA: 1}
    assert _user_books(v7_conn, ANN) == {DUNE: (True, 4), EMMA: (False, None)}
