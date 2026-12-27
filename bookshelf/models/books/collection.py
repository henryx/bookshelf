"""A user's collection: adding a catalogue book, copies, read, score, removing."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    delete,
    insert,
    literal,
    select,
    update,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from bookshelf.db import (
    execute_change,
    is_collection_gone,
    is_foreign_key_violation,
    is_unique_violation,
    read_committed,
    retry_after_concurrent_change,
    try_change,
)
from bookshelf.db.orm import CollectionItemRow, UserBookRow, UUIDType
from bookshelf.models.books.entries import (
    add_copies,
    add_missing_books,
    collection_of,
    in_collection,
    members,
    save_user_book,
)
from bookshelf.models.books.model import (
    MAX_SCORE,
    CopiedCollection,
    CopyMode,
    UnknownBookError,
)


def add_to_collection(
    session: Session,
    user_id: UUID,
    book_id: UUID,
    copies: int = 1,
    *,
    read: bool = False,
    score: int | None = None,
) -> bool:
    """
    Add a catalogue book to the user's collection with `copies` copies,
    marked as `read` or not, with the user's `score` (or none).
    False, changing nothing, when it is already there; UnknownBookError when
    the catalogue has no such book.
    """

    def change() -> bool:
        try:
            try_change(
                session,
                insert(CollectionItemRow).values(
                    collection_id=collection_of(user_id), book_id=book_id, copies=copies
                ),
            )
        except DBAPIError as e:
            if is_unique_violation(e):
                return False
            if is_foreign_key_violation(e) and not is_collection_gone(e):
                raise UnknownBookError(book_id) from e
            raise
        save_user_book(session, user_id, book_id, is_read=read, score=score)
        return True

    return _change_entry(session, change)


def set_copies(session: Session, user_id: UUID, book_id: UUID, copies: int) -> bool:
    """
    Set how many copies of a book the user's collection has, for everyone
    sharing it; False if it is not there.
    """

    def change() -> bool:
        changed = execute_change(
            session,
            update(CollectionItemRow)
            .where(_entry(user_id, book_id))
            .values(copies=copies),
        )
        return changed.rowcount > 0

    return _change_entry(session, change)


def set_read(session: Session, user_id: UUID, book_id: UUID, *, read: bool) -> bool:
    """Mark a book in the user's collection as read or not; False if it is not there."""
    return _change_user_book(session, user_id, book_id, is_read=read)


def set_score(
    session: Session, user_id: UUID, book_id: UUID, score: int | None
) -> bool:
    """
    Set the user's score of a book in their collection, 1 to MAX_SCORE, or
    clear it (None); False if it is not in their collection. ValueError for
    a score out of range.
    """
    if score is not None and not 1 <= score <= MAX_SCORE:
        raise ValueError(f"A score is from 1 to {MAX_SCORE}, not {score}.")
    return _change_user_book(session, user_id, book_id, score=score)


def _change_user_book(
    session: Session, user_id: UUID, book_id: UUID, **values: bool | int | None
) -> bool:
    """
    save_user_book, holding the book's entry (updated, unchanged) so that
    it cannot leave the collection meanwhile; False if it is not there.
    """

    def change() -> bool:
        held = execute_change(
            session,
            update(CollectionItemRow)
            .where(_entry(user_id, book_id))
            .values(copies=CollectionItemRow.copies),
        )
        if held.rowcount == 0:
            return False
        save_user_book(session, user_id, book_id, **values)
        return True

    return _change_entry(session, change)


def remove_from_collection(session: Session, user_id: UUID, book_id: UUID) -> bool:
    """
    Remove a book from the user's collection, with the read and score of
    everyone sharing it, leaving it in the catalogue. False if it was not there.
    """

    def change() -> bool:
        removed = execute_change(
            session, delete(CollectionItemRow).where(_entry(user_id, book_id))
        )
        if removed.rowcount == 0:
            return False
        execute_change(
            session,
            delete(UserBookRow).where(
                UserBookRow.book_id == book_id,
                UserBookRow.user_id.in_(members(collection_of(user_id))),
            ),
        )
        return True

    return _change_entry(session, change)


def _entry(user_id: UUID, book_id: UUID) -> ColumnElement[bool]:
    return in_collection(user_id) & (CollectionItemRow.book_id == book_id)


def copy_collection(
    session: Session, source_id: UUID, target_id: UUID, mode: CopyMode
) -> CopiedCollection:
    """
    Copy the books of one user's collection, with their copies, into
    another's, for everyone sharing it; `mode` says what happens to the books
    the target already has. Copied books start unread and without a score
    (both are each user's own); the books the target keeps keep the target's.
    The source's collection is unchanged. ValueError when both users have the
    same collection.

    One read committed transaction of its own, as in _change_entry: all of it
    or nothing, and run again when a target entry it adds copies to is being
    removed meanwhile, or a book it copies is being added to the target.
    """

    def copy() -> CopiedCollection:
        removed = updated = 0
        with read_committed(session):
            from_id = session.scalar(select(collection_of(source_id)))
            to_id = session.scalar(select(collection_of(target_id)))
            if from_id is None or to_id is None:
                raise ValueError("No such user.")
            if from_id == to_id:
                raise ValueError("A collection cannot be copied to its own user.")
            match mode:
                case CopyMode.REPLACE:
                    removed = execute_change(
                        session,
                        delete(CollectionItemRow).where(
                            CollectionItemRow.collection_id == to_id
                        ),
                    ).rowcount
                    execute_change(
                        session,
                        delete(UserBookRow).where(
                            UserBookRow.user_id.in_(members(literal(to_id, UUIDType)))
                        ),
                    )
                case CopyMode.ADD:
                    updated = add_copies(session, from_id, to_id)
                case CopyMode.KEEP:
                    pass
            added = add_missing_books(session, from_id, to_id)
            session.commit()
        return CopiedCollection(added=added, updated=updated, removed=removed)

    # The only key a copy can violate is that of a book added meanwhile.
    return retry_after_concurrent_change(copy, also=is_unique_violation)


def _change_entry(session: Session, change: Callable[[], bool]) -> bool:
    """
    Run `change`, which changes one book of a user's collection and says
    whether it was there; False if not, even when it is being removed at this
    moment.

    The transaction is its own and read committed, as in update_book, so it
    sees an entry removed since the request's transaction began; the request
    then reads the change. Run again if the user is linked to another
    collection meanwhile, it changes that one.
    """

    def run() -> bool:
        with read_committed(session):
            changed = change()
            session.commit()
        return changed

    return retry_after_concurrent_change(run)
