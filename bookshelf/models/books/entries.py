"""The rows of a user's collection: its books, and the user's own read and score of them."""

from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, insert, select, update
from sqlalchemy.orm import InstrumentedAttribute, Session
from sqlalchemy.sql.selectable import ScalarSelect

from bookshelf.db import execute_change
from bookshelf.db.orm import CollectionItemRow, UserBookRow, UserRow

__all__ = [
    "collection_of",
    "in_collection",
    "members",
    "save_user_book",
    "users_own",
]


def collection_of(user_id: UUID) -> ScalarSelect[UUID | None]:
    """The user's collection, which others may share."""
    return select(UserRow.collection_id).where(UserRow.id == user_id).scalar_subquery()


def in_collection(user_id: UUID) -> ColumnElement[bool]:
    """The CollectionItemRow is of the user's collection."""
    return CollectionItemRow.collection_id == collection_of(user_id)


def users_own(
    user_id: UUID, book_id: ColumnElement[UUID] | InstrumentedAttribute[UUID]
) -> ColumnElement[bool]:
    """
    The UserBookRow is the user's of the book. To be outer joined: a user who
    has neither read nor scored a book of their collection may have none.
    """
    return and_(UserBookRow.book_id == book_id, UserBookRow.user_id == user_id)


def members(collection_id: ColumnElement[UUID | None]) -> Select[UUID]:
    """The IDs of the users who share a collection."""
    return select(UserRow.id).where(UserRow.collection_id == collection_id)


def save_user_book(
    session: Session, user_id: UUID, book_id: UUID, **values: bool | int | None
) -> None:
    """
    Set the user's is_read or score, or both, of a book in their collection.
    The caller holds the book's CollectionItemRow, so that nobody else adds the same
    row, or removes the book, meanwhile.
    """
    changed = execute_change(
        session,
        update(UserBookRow)
        .where(UserBookRow.user_id == user_id, UserBookRow.book_id == book_id)
        .values(**values),
    )
    if changed.rowcount == 0:
        execute_change(
            session,
            insert(UserBookRow).values(user_id=user_id, book_id=book_id, **values),
        )
