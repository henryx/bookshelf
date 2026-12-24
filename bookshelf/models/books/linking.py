"""Linking users to one collection, and unlinking them."""

import logging
from uuid import UUID, uuid4

from sqlalchemy import delete, exists, func, insert, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from bookshelf.config import DatabaseBackend
from bookshelf.db import (
    backend_of,
    execute_change,
    is_foreign_key_violation,
    is_unique_violation,
    is_update_conflict,
    read_committed,
    retry_after_concurrent_change,
    try_change,
)
from bookshelf.db.orm import CollectionItemRow, CollectionRow, UserBookRow, UserRow
from bookshelf.models.books.entries import (
    add_copies,
    add_missing_books,
    collection_of,
)
from bookshelf.models.books.model import AlreadyLinkedError, CopiedCollection

__all__ = ["delete_unused_collections", "link_collection", "unlink_collection"]

logger = logging.getLogger(__name__)


def link_collection(
    session: Session, user_id: UUID, target_id: UUID
) -> CopiedCollection:
    """
    Make the user share the collection of the user `target_id`. The books
    of their own are merged into it (of a book in both, the copies are added
    up, to MAX_COPIES at most) and their old collection is deleted; they keep
    their read and score. AlreadyLinkedError, changing nothing, when they
    share a collection already, this one or another: its books are not theirs
    alone to take along. ValueError for an unknown user.

    One read committed transaction of its own: all of it or nothing. A book
    added to their old collection, or removed from it, at the same moment
    ends up in the new one, or not: what is not committed yet is waited for,
    and the link run again if Firebird refuses it.
    """

    def link() -> CopiedCollection:
        with read_committed(session):
            from_id = session.scalar(select(collection_of(user_id)))
            to_id = session.scalar(select(collection_of(target_id)))
            if from_id is None or to_id is None:
                raise ValueError("No such user.")
            _hold(session, from_id, to_id)
            if from_id == to_id or _members(session, from_id) > 1:
                raise AlreadyLinkedError
            # Hold its books too: nobody changes or removes them meanwhile.
            execute_change(
                session,
                update(CollectionItemRow)
                .where(CollectionItemRow.collection_id == from_id)
                .values(copies=CollectionItemRow.copies),
            )
            updated = add_copies(session, from_id, to_id)
            added = add_missing_books(session, from_id, to_id)
            _move(session, user_id, to_id)
            # Its COLLECTION_ITEMS rows go with it (ON DELETE CASCADE).
            execute_change(
                session, delete(CollectionRow).where(CollectionRow.id == from_id)
            )
            session.commit()
        return CopiedCollection(added=added, updated=updated, removed=0)

    return retry_after_concurrent_change(link, also=_is_meanwhile)


def unlink_collection(session: Session, user_id: UUID) -> bool:
    """
    Give the user a collection of their own, empty, in place of the one they
    share, whose books stay with the others; their read and score of them are
    deleted. False, changing nothing, when they share it with nobody: the
    last user of a collection keeps it. ValueError for an unknown user.

    One read committed transaction of its own, as link_collection.
    """

    def unlink() -> bool:
        with read_committed(session):
            from_id = session.scalar(select(collection_of(user_id)))
            if from_id is None:
                raise ValueError("No such user.")
            # Two users leaving at once: the second sees they are the last.
            _hold(session, from_id)
            if _members(session, from_id) < 2:
                return False
            own_id = uuid4()
            execute_change(session, insert(CollectionRow).values(id=own_id))
            _move(session, user_id, own_id)
            execute_change(
                session, delete(UserBookRow).where(UserBookRow.user_id == user_id)
            )
            session.commit()
        return True

    return retry_after_concurrent_change(unlink, also=_is_meanwhile)


def delete_unused_collections(session: Session) -> int:
    """
    Delete the collections no user has, and return how many: one can be left
    when its last two users leave at the same instant, and its books could
    then not be deleted from the catalogue. One given to a user at this
    moment is kept: the database refuses to delete it.
    """
    unused = ~exists().where(UserRow.collection_id == CollectionRow.id)
    deleted = 0
    with read_committed(session):
        for collection_id in session.scalars(
            select(CollectionRow.id).where(unused)
        ).all():
            try:
                deleted += try_change(
                    session,
                    # Its COLLECTION_ITEMS rows go with it (ON DELETE CASCADE).
                    delete(CollectionRow).where(
                        CollectionRow.id == collection_id, unused
                    ),
                ).rowcount
            except DBAPIError as e:
                if not is_foreign_key_violation(e) and not is_update_conflict(e):
                    raise
                logger.info("Collection %s changed meanwhile: kept", collection_id)
        session.commit()
    return deleted


def _is_meanwhile(error: BaseException) -> bool:
    """
    Someone added a book to a collection, or a user, while it was being
    linked: only then can a key be violated here.
    """
    return is_unique_violation(error) or is_foreign_key_violation(error)


def _hold(session: Session, *collection_ids: UUID) -> None:
    """
    Keep other links and unlinks of these collections waiting until this
    transaction ends and, on PostgreSQL, whoever adds a book to them.
    """
    held = CollectionRow.id.in_(collection_ids)
    match backend_of(session):
        case DatabaseBackend.POSTGRESQL:
            session.execute(
                select(CollectionRow.id)
                .where(held)
                .order_by(CollectionRow.id)
                .with_for_update()
            ).all()
        case DatabaseBackend.FIREBIRD:
            execute_change(
                session,
                update(CollectionRow)
                .where(held)
                .values(created_at=CollectionRow.created_at),
            )


def _members(session: Session, collection_id: UUID) -> int:
    return (
        session.scalar(
            select(func.count()).where(UserRow.collection_id == collection_id)
        )
        or 0
    )


def _move(session: Session, user_id: UUID, collection_id: UUID) -> None:
    execute_change(
        session,
        update(UserRow)
        .where(UserRow.id == user_id)
        .values(collection_id=collection_id),
    )
