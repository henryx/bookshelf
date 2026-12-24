"""Sessions: the logins still open, one per browser logged in."""

import hmac
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, Delete, delete, insert, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from bookshelf.db import (
    execute_change,
    is_concurrent_delete,
    is_update_conflict,
    read_committed,
)
from bookshelf.db.orm import UserRow, UserSessionRow
from bookshelf.models.users.listing import fetch_user
from bookshelf.models.users.model import User

# How long a login lasts. Checked here: the cookies' own expiry only tells the
# browser when to drop them, and a copy of one need not.
SESSION_LIFETIME = timedelta(days=30)

logger = logging.getLogger(__name__)


def start_session(session: Session, user: User) -> User:
    """
    Open a session for a user who just logged in, and return them with it.
    Their expired sessions are deleted, so no other clean-up is needed.
    """
    _delete_sessions(
        session,
        UserSessionRow.user_id == user.id,
        UserSessionRow.created_at <= _oldest(),
    )
    session_id = uuid4()
    execute_change(
        session,
        insert(UserSessionRow).values(
            id=session_id, user_id=user.id, created_at=_now()
        ),
    )
    session.commit()
    return replace(user, session_id=session_id)


def end_session(session: Session, user: User) -> None:
    """End the session `user` was loaded by: every copy of its cookies stops working."""
    if user.session_id is not None:
        _delete_sessions(session, UserSessionRow.id == user.session_id)


def find_by_session_id(session: Session, session_id: str) -> User | None:
    """
    The user a session ID (User.get_id) belongs to, with their session. None
    if it is malformed, ended, expired or stale (the password changed since it
    was issued), or from a release that kept no sessions.
    """
    try:
        raw_user_id, _, raw_id = session_id.split(":")
        user_id, row_id = UUID(raw_user_id), UUID(raw_id)
    except ValueError:
        return None
    found = fetch_user(
        session,
        select(UserRow)
        .join(UserSessionRow, UserSessionRow.user_id == UserRow.id)
        .where(
            UserRow.id == user_id,
            UserSessionRow.id == row_id,
            UserSessionRow.created_at > _oldest(),
        ),
    )
    if found is None:
        return None
    user = replace(found, session_id=row_id)
    return user if hmac.compare_digest(user.get_id(), session_id) else None


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _oldest() -> datetime:
    """Sessions started by this time have expired."""
    return _now() - SESSION_LIFETIME


def _delete_sessions(session: Session, *conditions: ColumnElement[bool]) -> None:
    """
    Delete the sessions, in a read committed transaction of its own. When
    another request deletes one meanwhile, Firebird reports a conflict once
    that is committed: run once more, it finds the session gone.
    """
    statement = delete(UserSessionRow).where(*conditions)
    try:
        _run(session, statement)
    except DBAPIError as e:
        if not (is_update_conflict(e) or is_concurrent_delete(e)):
            raise
        logger.info("Deleting sessions again after a concurrent delete")
        _run(session, statement)


def _run(session: Session, statement: Delete) -> None:
    with read_committed(session):
        execute_change(session, statement)
        session.commit()
