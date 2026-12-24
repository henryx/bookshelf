"""Logging the browser in and out: its cookies and the session they name."""

from flask_login import current_user, login_user, logout_user

from bookshelf.db import get_session
from bookshelf.models.users import User, end_session, start_session

__all__ = ["log_in", "log_out"]


def log_in(user: User) -> None:
    """Log the browser in as `user`, in a new session kept by its cookies."""
    login_user(start_session(get_session(), user), remember=True)


def log_out() -> None:
    """
    End the current session, then drop the browser's cookies: in this order,
    so a logout that fails shows an error rather than leaving it open unseen.
    """
    user: User = current_user._get_current_object()
    end_session(get_session(), user)
    logout_user()
