"""The rows of a user's collection: its books, and the user's own read and score of them."""

from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    SmallInteger,
    and_,
    exists,
    insert,
    literal,
    select,
    update,
)
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased
from sqlalchemy.sql.selectable import ScalarSelect

from bookshelf.db import execute_change
from bookshelf.db.orm import CollectionItemRow, UserBookRow, UserRow, UUIDType
from bookshelf.db.sql import least
from bookshelf.models.books.model import MAX_COPIES

__all__ = [
    "add_copies",
    "add_missing_books",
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


def add_copies(session: Session, from_id: UUID, to_id: UUID) -> int:
    """
    Add the copies a collection has of each book to those another has, up to
    MAX_COPIES; how many books both have.
    """
    source = aliased(CollectionItemRow)
    target = CollectionItemRow
    both = (source.collection_id == from_id) & (source.book_id == target.book_id)
    copies = select(source.copies).where(both).scalar_subquery()
    return execute_change(
        session,
        update(target)
        .where(target.collection_id == to_id, exists().where(both))
        .values(
            copies=least(target.copies + copies, literal(MAX_COPIES, SmallInteger))
        ),
    ).rowcount


def add_missing_books(session: Session, from_id: UUID, to_id: UUID) -> int:
    """Add a collection's books that another lacks, with their copies; how many."""
    source = aliased(CollectionItemRow)
    owned = aliased(CollectionItemRow)
    return execute_change(
        session,
        insert(CollectionItemRow).from_select(
            ["collection_id", "book_id", "copies"],
            select(literal(to_id, UUIDType), source.book_id, source.copies).where(
                source.collection_id == from_id,
                ~exists().where(
                    owned.collection_id == to_id, owned.book_id == source.book_id
                ),
            ),
        ),
    ).rowcount
