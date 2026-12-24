"""Linking a user to another's collection, and unlinking them."""

from uuid import UUID, uuid4

import pytest
from flask import Flask
from raw_db import BACKEND, RawConnection, raw

from bookshelf.config import DatabaseBackend
from bookshelf.db import get_session
from bookshelf.models.books import (
    MAX_COPIES,
    AlreadyLinkedError,
    CopiedCollection,
    NewBook,
    add_book,
    add_to_collection,
    delete_book,
    delete_unused_collections,
    link_collection,
    list_books,
    list_collection,
    remove_from_collection,
    unlink_collection,
)
from bookshelf.models.users import User, create_user, delete_user

# How a link or unlink waits for another of the same collection.
HOLDS = {
    DatabaseBackend.FIREBIRD: "UPDATE COLLECTIONS",
    DatabaseBackend.POSTGRESQL: "FOR UPDATE",
}[BACKEND]


@pytest.fixture
def ann(user: User) -> User:
    return user


@pytest.fixture
def bob(db_app: Flask, password: str) -> User:
    with db_app.app_context():
        return create_user(get_session(), "bob@example.com", password)


@pytest.fixture
def carl(db_app: Flask, password: str) -> User:
    with db_app.app_context():
        return create_user(get_session(), "carl@example.com", password)


@pytest.fixture
def dune(db_app: Flask, ann: User, bob: User) -> UUID:
    """In both collections: Ann's 2 copies, read; Bob's 3, scored 5."""
    with db_app.app_context():
        session = get_session()
        dune = add_book(session, ann.id, NewBook("Dune"), copies=2, read=True)
        assert add_to_collection(session, bob.id, dune, copies=3, score=5)
    return dune


@pytest.fixture
def emma(db_app: Flask, bob: User) -> UUID:
    """In Bob's collection only: 1 copy, read, scored 4."""
    with db_app.app_context():
        return add_book(get_session(), bob.id, NewBook("Emma"), read=True, score=4)


def _link(app: Flask, user: User, target: User) -> CopiedCollection:
    with app.app_context():
        return link_collection(get_session(), user.id, target.id)


def _unlink(app: Flask, user: User) -> bool:
    with app.app_context():
        return unlink_collection(get_session(), user.id)


type _Entry = tuple[str, int | None, bool, int | None]


def _collection(app: Flask, user: User) -> list[_Entry]:
    """The books of the user's collection: title, copies, read and score."""
    with app.app_context():
        books = list_collection(get_session(), user.id).books
    return [(b.title, b.copies, b.read, b.score) for b in books]


def _count(app: Flask, table: str) -> object:
    with app.app_context(), raw(get_session()).cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {table}")
        row = cur.fetchone()
    assert row is not None
    return row[0]


# Linking


def test_link_merges_the_books(db_app, ann, bob, dune, emma):
    linked = _link(db_app, bob, ann)

    assert linked == CopiedCollection(added=1, updated=1, removed=0)
    # The copies added up; each user's read and score as they were.
    assert _collection(db_app, ann) == [
        ("Dune", 5, True, None),
        ("Emma", 1, False, None),
    ]
    assert _collection(db_app, bob) == [("Dune", 5, False, 5), ("Emma", 1, True, 4)]
    assert _count(db_app, "COLLECTIONS") == 1


def test_link_caps_the_copies(db_app, ann, bob):
    with db_app.app_context():
        session = get_session()
        dune = add_book(session, ann.id, NewBook("Dune"), copies=MAX_COPIES - 1)
        add_to_collection(session, bob.id, dune, copies=2)

    _link(db_app, bob, ann)

    assert _collection(db_app, ann) == [("Dune", MAX_COPIES, False, None)]


def test_link_a_third_user(db_app, ann, bob, carl, dune, emma):
    _link(db_app, bob, ann)

    _link(db_app, carl, bob)

    assert [title for title, *_ in _collection(db_app, carl)] == ["Dune", "Emma"]


def test_link_a_user_who_shares_a_collection_is_refused(db_app, ann, bob, carl, dune):
    """The books they share are not theirs alone to take along."""
    _link(db_app, bob, ann)

    for user, target in ((bob, carl), (ann, carl), (bob, ann)):
        with pytest.raises(AlreadyLinkedError):
            _link(db_app, user, target)

    assert [title for title, *_ in _collection(db_app, ann)] == ["Dune"]
    assert _collection(db_app, carl) == []


def test_link_a_user_to_themselves_is_refused(db_app, ann, dune):
    with pytest.raises(AlreadyLinkedError):
        _link(db_app, ann, ann)

    assert _collection(db_app, ann) == [("Dune", 2, True, None)]


def test_link_an_unknown_user_is_refused(db_app, ann, dune):
    with db_app.app_context():
        with pytest.raises(ValueError, match="No such user"):
            link_collection(get_session(), ann.id, uuid4())
        with pytest.raises(ValueError, match="No such user"):
            unlink_collection(get_session(), uuid4())

    assert _collection(db_app, ann) == [("Dune", 2, True, None)]


# Unlinking


def test_unlink_starts_an_empty_collection(db_app, ann, bob, dune, emma):
    _link(db_app, bob, ann)

    assert _unlink(db_app, bob)

    assert _collection(db_app, bob) == []
    # The books stay with the others, Bob's among them.
    assert _collection(db_app, ann) == [
        ("Dune", 5, True, None),
        ("Emma", 1, False, None),
    ]
    with db_app.app_context():
        medians = {b.title: b.scores for b in list_books(get_session(), ann.id).books}
    assert medians == {"Dune": 0, "Emma": 0}


def test_an_unlinked_user_adds_books_of_their_own(db_app, ann, bob, dune):
    _link(db_app, bob, ann)
    _unlink(db_app, bob)

    with db_app.app_context():
        assert add_to_collection(get_session(), bob.id, dune)

    assert _collection(db_app, bob) == [("Dune", 1, False, None)]
    assert _collection(db_app, ann) == [("Dune", 5, True, None)]


def test_the_last_user_keeps_the_collection(db_app, ann, bob, dune):
    _link(db_app, bob, ann)
    _unlink(db_app, ann)

    assert not _unlink(db_app, bob)

    assert _collection(db_app, bob) == [("Dune", 5, False, 5)]
    assert _collection(db_app, ann) == []


def test_an_unlinked_user_can_be_linked_again(db_app, ann, bob, carl, dune):
    _link(db_app, bob, ann)
    _unlink(db_app, bob)

    _link(db_app, bob, carl)

    assert _count(db_app, "COLLECTIONS") == 2


def test_deleting_an_unlinked_user_deletes_their_collection(db_app, ann, bob, dune):
    _link(db_app, bob, ann)
    _unlink(db_app, bob)

    with db_app.app_context():
        delete_user(get_session(), bob)

    assert _count(db_app, "COLLECTIONS") == 1


# Collections left with no user


@pytest.fixture
def unused(db_app: Flask, dune: UUID, emma: UUID) -> UUID:
    """A collection no user has, with Emma in it."""
    collection = uuid4()
    with db_app.app_context():
        conn = raw(get_session())
        _run(conn, "INSERT INTO COLLECTIONS (ID) VALUES (?)", collection)
        _run(
            conn,
            "INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID) VALUES (?, ?)",
            collection,
            emma,
        )
        conn.commit()
    return collection


def test_init_db_deletes_a_collection_with_no_user(db_app, ann, bob, emma, unused):
    rv = db_app.test_cli_runner().invoke(args=["init-db"])

    assert rv.exit_code == 0, rv.output
    assert _count(db_app, "COLLECTIONS") == 2
    assert _collection(db_app, ann) == [("Dune", 2, True, None)]
    assert _collection(db_app, bob) == [("Dune", 3, False, 5), ("Emma", 1, True, 4)]
    with db_app.app_context():
        session = get_session()
        assert delete_unused_collections(session) == 0
        remove_from_collection(session, bob.id, emma)
        delete_book(session, emma)


def test_a_collection_given_to_a_user_meanwhile_is_kept(
    db_app, carl, unused, other_conn, race
):
    _run(other_conn, "UPDATE USERS SET COLLECTION_ID = ? WHERE ID = ?", unused, carl.id)

    # Carl's old collection still looks used: left for the next run.
    assert race(delete_unused_collections, "DELETE FROM COLLECTIONS") == 0

    assert _collection(db_app, carl) == [("Emma", 1, False, None)]


# At the same moment as another change, not yet committed (other_conn's)


def _run(conn: RawConnection, sql: str, *params: object) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)


def _collection_id(conn: RawConnection, user: User) -> object:
    with conn.cursor() as cur:
        cur.execute("SELECT COLLECTION_ID FROM USERS WHERE ID = ?", (user.id,))
        row = cur.fetchone()
    assert row is not None
    return row[0]


def _link_uncommitted(conn: RawConnection, user: User, target: User) -> None:
    """What linking a user without books does."""
    old, new = _collection_id(conn, user), _collection_id(conn, target)
    _run(conn, "UPDATE USERS SET COLLECTION_ID = ? WHERE ID = ?", new, user.id)
    _run(conn, "DELETE FROM COLLECTIONS WHERE ID = ?", old)


def test_link_while_the_user_adds_a_book(db_app, ann, bob, dune, other_conn, race):
    """The book is not lost with their old collection."""
    with db_app.app_context():
        session = get_session()
        ulysses = add_book(session, ann.id, NewBook("Ulysses"))
        remove_from_collection(session, ann.id, ulysses)
    _run(
        other_conn,
        "INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID) VALUES (?, ?)",
        _collection_id(other_conn, bob),
        ulysses,
    )
    waits_on = {
        DatabaseBackend.FIREBIRD: "DELETE FROM COLLECTIONS",
        DatabaseBackend.POSTGRESQL: HOLDS,
    }[BACKEND]

    race(lambda session: link_collection(session, bob.id, ann.id), waits_on)

    assert [title for title, *_ in _collection(db_app, ann)] == ["Dune", "Ulysses"]


def test_link_while_the_user_removes_a_book(
    db_app, ann, bob, dune, emma, other_conn, race
):
    """The book does not come back with the merge."""
    _run(other_conn, "DELETE FROM COLLECTION_ITEMS WHERE BOOK_ID = ?", emma)

    race(
        lambda session: link_collection(session, bob.id, ann.id),
        "UPDATE COLLECTION_ITEMS",
    )

    assert [title for title, *_ in _collection(db_app, ann)] == ["Dune"]


def test_link_while_the_same_book_is_added_to_the_target(
    db_app, ann, bob, emma, other_conn, race
):
    _run(
        other_conn,
        "INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID, COPIES) "
        "VALUES (?, ?, 2)",
        _collection_id(other_conn, ann),
        emma,
    )
    waits_on = {
        DatabaseBackend.FIREBIRD: "INSERT INTO COLLECTION_ITEMS",
        DatabaseBackend.POSTGRESQL: HOLDS,
    }[BACKEND]

    race(lambda session: link_collection(session, bob.id, ann.id), waits_on)

    assert _collection(db_app, ann) == [("Emma", 3, False, None)]


def test_add_to_the_collection_while_being_linked(
    db_app, ann, bob, carl, emma, other_conn, race
):
    _link_uncommitted(other_conn, carl, ann)

    assert race(
        lambda session: add_to_collection(session, carl.id, emma),
        "INSERT INTO COLLECTION_ITEMS",
    )

    assert _collection(db_app, ann) == [("Emma", 1, False, None)]


def test_add_a_new_book_while_being_linked(db_app, ann, carl, other_conn, race):
    _link_uncommitted(other_conn, carl, ann)

    race(
        lambda session: add_book(session, carl.id, NewBook("Ulysses")),
        "INSERT INTO COLLECTION_ITEMS",
    )

    assert _collection(db_app, ann) == [("Ulysses", 1, False, None)]


def test_the_last_two_users_leave_at_once(db_app, ann, bob, dune, other_conn, race):
    """One of them keeps the collection: its books are never left to nobody."""
    _link(db_app, bob, ann)
    own = uuid4()
    _run(
        other_conn,
        "UPDATE COLLECTIONS SET CREATED_AT = CREATED_AT WHERE ID = ?",
        _collection_id(other_conn, bob),
    )
    _run(other_conn, "INSERT INTO COLLECTIONS (ID) VALUES (?)", own)
    _run(other_conn, "UPDATE USERS SET COLLECTION_ID = ? WHERE ID = ?", own, bob.id)

    left = race(lambda session: unlink_collection(session, ann.id), HOLDS)

    assert left is False
    assert _collection(db_app, ann) == [("Dune", 5, True, None)]
