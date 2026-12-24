"""Sessions: a login's cookies work until it is logged out or 30 days old."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from flask import Flask
from flask.testing import FlaskClient
from raw_db import RawConnection, raw

from bookshelf.db import get_session
from bookshelf.models.users import (
    SESSION_LIFETIME,
    User,
    end_session,
    find_by_session_id,
    start_session,
)

COOKIES = ("remember_token", "session")


def _login(app: Flask, user: User, password: str) -> FlaskClient:
    client = app.test_client()
    rv = client.post("/login", data={"email": user.email, "password": password})
    assert rv.status_code == 302
    return client


def _copy(app: Flask, client: FlaskClient, name: str) -> FlaskClient:
    """Another browser, holding a copy of only `client`'s cookie `name`."""
    cookie = client.get_cookie(name)
    assert cookie is not None
    copy = app.test_client()
    copy.set_cookie(name, cookie.value)
    return copy


def _logged_in(client: FlaskClient) -> bool:
    return client.get("/").status_code == 200


def _age_sessions(app: Flask, age: timedelta) -> None:
    created_at = datetime.now(UTC).replace(tzinfo=None) - age
    with app.app_context():
        session = get_session()
        with raw(session).cursor() as cur:
            cur.execute("UPDATE USER_SESSIONS SET CREATED_AT = ?", (created_at,))
        session.commit()


def _sessions(app: Flask) -> object:
    with app.app_context(), raw(get_session()).cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM USER_SESSIONS")
        row = cur.fetchone()
    assert row is not None
    return row[0]


@pytest.mark.parametrize("cookie", COOKIES)
def test_logging_out_revokes_a_copied_cookie(
    db_app: Flask, user: User, password: str, cookie: str
):
    client = _login(db_app, user, password)
    before = _copy(db_app, client, cookie)
    after = _copy(db_app, client, cookie)
    assert _logged_in(before)

    client.post("/logout")

    assert not _logged_in(before)
    assert not _logged_in(after)
    assert _sessions(db_app) == 0


def test_logging_out_leaves_other_devices_logged_in(
    db_app: Flask, user: User, password: str
):
    phone = _login(db_app, user, password)
    laptop = _login(db_app, user, password)

    phone.post("/logout")

    assert not _logged_in(phone)
    assert _logged_in(laptop)


@pytest.mark.parametrize("cookie", COOKIES)
def test_a_cookie_stops_working_after_the_lifetime(
    db_app: Flask, user: User, password: str, cookie: str
):
    """Whatever the browser does: it only drops the cookie it was given."""
    copy = _copy(db_app, _login(db_app, user, password), cookie)

    _age_sessions(db_app, SESSION_LIFETIME - timedelta(minutes=5))
    assert _logged_in(copy)

    _age_sessions(db_app, SESSION_LIFETIME)
    assert not _logged_in(copy)


def test_logging_in_deletes_the_users_expired_sessions(
    db_app: Flask, user: User, password: str
):
    _login(db_app, user, password)
    _age_sessions(db_app, SESSION_LIFETIME)

    client = _login(db_app, user, password)

    assert _sessions(db_app) == 1
    assert _logged_in(client)


def test_a_session_id_from_before_sessions_were_kept_finds_nobody(
    db_app: Flask, user: User
):
    with db_app.app_context():
        session = get_session()
        session_id = start_session(session, user).get_id()
        old, _, _ = session_id.rpartition(":")

        assert find_by_session_id(session, session_id) == user
        assert find_by_session_id(session, old) is None


def test_a_user_without_a_session_has_no_session_id(user: User):
    with pytest.raises(ValueError, match="no session"):
        user.get_id()


def test_ending_a_session_being_ended(
    db_app: Flask,
    user: User,
    other_conn: RawConnection,
    race: Callable[..., object],
):
    """Two logouts at once: the second waits, then finds nothing left to do."""
    with db_app.app_context():
        started = start_session(get_session(), user)
    with other_conn.cursor() as cur:
        cur.execute("DELETE FROM USER_SESSIONS")

    race(lambda session: end_session(session, started), "DELETE FROM USER_SESSIONS")

    assert _sessions(db_app) == 0
