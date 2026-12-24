"""A collection two users share: the same books, each with their own read and score."""

from uuid import UUID

import pytest
from flask import Flask
from raw_db import RawConnection, raw

from bookshelf.db import get_session
from bookshelf.models.books import (
    CopyMode,
    NewBook,
    add_book,
    add_to_collection,
    copy_collection,
    delete_book,
    find_book,
    find_book_details,
    list_books,
    list_collection,
    remove_from_collection,
    set_copies,
    set_read,
    set_score,
)
from bookshelf.models.collection_csv import export_collection, import_collection
from bookshelf.models.users import User, create_user


@pytest.fixture
def ann(user: User) -> User:
    return user


@pytest.fixture
def bob(db_app: Flask, ann: User, password: str) -> User:
    """A user who shares Ann's collection."""
    with db_app.app_context():
        session = get_session()
        bob = create_user(session, "bob@example.com", password)
        with raw(session).cursor() as cur:
            cur.execute(
                "UPDATE USERS SET COLLECTION_ID = "
                "(SELECT a.COLLECTION_ID FROM USERS a WHERE a.ID = ?) WHERE ID = ?",
                (ann.id, bob.id),
            )
        session.commit()
    return bob


@pytest.fixture
def carl(db_app: Flask, password: str) -> User:
    """A user with a collection of their own."""
    with db_app.app_context():
        return create_user(get_session(), "carl@example.com", password)


@pytest.fixture
def dune(db_app: Flask, ann: User, bob: User) -> UUID:
    """Added by Ann to the collection she shares with Bob: read, scored 4."""
    with db_app.app_context():
        return add_book(
            get_session(), ann.id, NewBook("Dune"), copies=2, read=True, score=4
        )


type _Entry = tuple[str, int | None, bool, int | None]


def _collection(app: Flask, user: User) -> list[_Entry]:
    """The books of the user's collection: title, copies, read and score."""
    with app.app_context():
        books = list_collection(get_session(), user.id).books
    return [(b.title, b.copies, b.read, b.score) for b in books]


def test_a_book_is_everyones_and_its_read_and_score_each_users(db_app, ann, bob, dune):
    assert _collection(db_app, ann) == [("Dune", 2, True, 4)]
    assert _collection(db_app, bob) == [("Dune", 2, False, None)]
    with db_app.app_context():
        found = find_book(get_session(), bob.id, dune)
        (listed,) = list_books(get_session(), bob.id).books
    assert found is not None
    assert (found.copies, found.read, found.score) == (2, False, None)
    assert (listed.copies, listed.read, listed.score) == (2, False, None)


def test_a_book_already_added_by_another_is_there(db_app, bob, dune):
    with db_app.app_context():
        assert not add_to_collection(get_session(), bob.id, dune, read=True)

    assert _collection(db_app, bob) == [("Dune", 2, False, None)]


def test_copies_are_everyones(db_app, ann, bob, dune):
    with db_app.app_context():
        assert set_copies(get_session(), bob.id, dune, 5)

    assert _collection(db_app, ann) == [("Dune", 5, True, 4)]


def test_read_and_score_of_a_book_another_added(db_app, ann, bob, dune):
    with db_app.app_context():
        assert set_score(get_session(), bob.id, dune, 1)
        assert set_read(get_session(), bob.id, dune, read=True)

    assert _collection(db_app, bob) == [("Dune", 2, True, 1)]
    assert _collection(db_app, ann) == [("Dune", 2, True, 4)]


def test_two_users_change_a_book_at_the_same_moment(
    db_app, ann, bob, dune, other_conn: RawConnection, race
):
    """Ann's change, not yet committed, holds the book: Bob's waits, then goes on."""
    with other_conn.cursor() as cur:
        cur.execute("UPDATE COLLECTION_ITEMS SET COPIES = 3 WHERE BOOK_ID = ?", (dune,))

    assert race(
        lambda session: set_read(session, bob.id, dune, read=True),
        "UPDATE COLLECTION_ITEMS",
    )
    assert _collection(db_app, bob) == [("Dune", 3, True, None)]


def test_the_median_counts_each_user_once(db_app, ann, bob, dune):
    with db_app.app_context():
        set_score(get_session(), bob.id, dune, 1)
        (book,) = list_books(get_session(), ann.id).books

    assert (book.median_score, book.scores) == (2.5, 2)


def test_a_shared_collection_counts_once(db_app, dune):
    with db_app.app_context():
        details = find_book_details(get_session(), dune)

    assert details is not None and details.collections == 1


def test_removing_a_book_removes_it_for_everyone(db_app, ann, bob, dune):
    with db_app.app_context():
        session = get_session()
        set_score(session, bob.id, dune, 1)
        assert remove_from_collection(session, bob.id, dune)
        assert _collection(db_app, ann) == []
        assert add_to_collection(session, bob.id, dune)

    # Added again, it starts unread and unscored for both.
    assert _collection(db_app, ann) == [("Dune", 1, False, None)]
    assert _collection(db_app, bob) == [("Dune", 1, False, None)]


def test_removing_a_book_leaves_other_collections_alone(db_app, bob, carl, dune):
    with db_app.app_context():
        session = get_session()
        add_to_collection(session, carl.id, dune, score=5)
        remove_from_collection(session, bob.id, dune)

    assert _collection(db_app, carl) == [("Dune", 1, False, 5)]


def test_export_has_the_exporters_read_and_score(db_app, ann, bob, dune):
    with db_app.app_context():
        anns = export_collection(get_session(), ann.id)
        bobs = export_collection(get_session(), bob.id)

    assert anns.splitlines()[1] == "Dune,,,,,,,,,2,yes,4"
    assert bobs.splitlines()[1] == "Dune,,,,,,,,,2,no,"


def test_import_sets_the_importers_read_and_score(db_app, ann, bob):
    with db_app.app_context():
        import_collection(
            get_session(), bob.id, "title,copies,read,score\nEmma,3,yes,5\n"
        )

    assert _collection(db_app, bob) == [("Emma", 3, True, 5)]
    assert _collection(db_app, ann) == [("Emma", 3, False, None)]


@pytest.mark.parametrize("mode", list(CopyMode))
def test_copying_between_users_of_one_collection_is_refused(
    db_app, ann, bob, dune, mode
):
    with db_app.app_context(), pytest.raises(ValueError, match="own"):
        copy_collection(get_session(), ann.id, bob.id, mode)

    assert _collection(db_app, ann) == [("Dune", 2, True, 4)]


def test_copying_into_a_shared_collection(db_app, ann, bob, carl, dune):
    with db_app.app_context():
        add_book(get_session(), carl.id, NewBook("Emma"), read=True, score=5)
        copy_collection(get_session(), carl.id, bob.id, CopyMode.KEEP)

    assert _collection(db_app, ann) == [
        ("Dune", 2, True, 4),
        ("Emma", 1, False, None),
    ]


def test_replacing_a_shared_collection_clears_everyones_read_and_score(
    db_app, ann, bob, carl, dune
):
    with db_app.app_context():
        add_to_collection(get_session(), carl.id, dune, copies=7)
        copy_collection(get_session(), carl.id, bob.id, CopyMode.REPLACE)

    assert _collection(db_app, ann) == [("Dune", 7, False, None)]


# Rows left in COLLECTION_BOOKS by releases before 1.8.0


@pytest.fixture
def old_book(db_app: Flask, carl: User) -> UUID:
    """A book added to Carl's collection by the previous release."""
    with db_app.app_context():
        session = get_session()
        emma = add_book(session, carl.id, NewBook("Emma"))
        remove_from_collection(session, carl.id, emma)
        with raw(session).cursor() as cur:
            cur.execute(
                "INSERT INTO COLLECTION_BOOKS (USER_ID, BOOK_ID, COPIES) "
                "VALUES (?, ?, 3)",
                (carl.id, emma),
            )
        session.commit()
    return emma


def test_a_book_added_by_the_previous_release_is_there(db_app, carl, old_book):
    assert _collection(db_app, carl) == [("Emma", 3, False, None)]


def test_a_book_the_previous_release_added_can_be_deleted_once_removed(
    db_app, carl, old_book
):
    with db_app.app_context():
        session = get_session()
        remove_from_collection(session, carl.id, old_book)
        delete_book(session, old_book)

        assert find_book_details(session, old_book) is None
