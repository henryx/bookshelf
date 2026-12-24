import logging
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient

from bookshelf.db import get_session
from bookshelf.models.users import Role, User, create_user, find_by_email
from bookshelf.setup_token import setup_token

HTMX = {"HX-Request": "true"}
# The token of test.env's APP_SECRET_KEY.
TOKEN = setup_token("test-secret-key")
ADMIN = {
    "setup_token": TOKEN,
    "email": " Admin@Example.com ",
    "password": "s3cret-password",
    "confirm": "s3cret-password",
}


@pytest.fixture
def setup_complete() -> None:
    """Override conftest's: these tests need the real first-run check."""


def _admin(app: Flask, email: str = "admin@example.com") -> User | None:
    with app.app_context():
        return find_by_email(get_session(), email)


def test_empty_database_redirects_to_setup(empty_db_app: Flask):
    rv = empty_db_app.test_client().get("/")

    assert rv.status_code == 302
    assert rv.headers["Location"] == "/setup"


def test_htmx_request_redirects_to_setup_via_header(empty_db_app: Flask):
    rv = empty_db_app.test_client().get("/login", headers=HTMX)

    assert rv.status_code == 204
    assert rv.headers["HX-Redirect"] == "/setup"


def test_static_files_are_served_during_setup(empty_db_app: Flask):
    rv = empty_db_app.test_client().get("/static/style.css")

    assert rv.status_code == 200


@pytest.mark.parametrize("path", ["/sw.js", "/offline"])
def test_pwa_files_are_served_during_setup(empty_db_app: Flask, path: str):
    """The service worker installs, with its offline page, before setup is done."""
    rv = empty_db_app.test_client().get(path)

    assert rv.status_code == 200


def test_setup_page_shows_form(empty_db_app: Flask):
    rv = empty_db_app.test_client().get("/setup")
    html = rv.get_data(as_text=True)

    assert rv.status_code == 200
    assert 'name="setup_token"' in html
    assert 'name="email"' in html
    assert 'name="confirm"' in html


def test_setup_ignores_login_cookies_from_an_earlier_database(empty_db_app: Flask):
    """A browser logged in before the database was emptied still sees the wizard."""
    client = empty_db_app.test_client()
    session_id = f"{uuid4()}:stale"
    with client.session_transaction() as session:
        session["_user_id"] = session_id
    client.set_cookie("remember_token", f"{session_id}|stale")

    page = client.get("/setup")
    setup = client.post("/setup", data=ADMIN)

    assert page.status_code == 200
    assert 'name="email"' in page.get_data(as_text=True)
    assert setup.status_code == 302
    assert _admin(empty_db_app) is not None


def test_setup_creates_schema_and_admin_and_logs_in(empty_db_app: Flask):
    client = empty_db_app.test_client()

    rv = client.post("/setup", data=ADMIN)

    assert rv.status_code == 302
    assert rv.headers["Location"] == "/"
    admin = _admin(empty_db_app)
    assert admin is not None
    assert admin.role is Role.ADMIN
    main = client.get("/")
    assert main.status_code == 200
    assert "admin@example.com" in main.get_data(as_text=True)


def test_htmx_setup_redirects_via_header(empty_db_app: Flask):
    rv = empty_db_app.test_client().post("/setup", data=ADMIN, headers=HTMX)

    assert rv.status_code == 204
    assert rv.headers["HX-Redirect"] == "/"


def test_setup_page_is_gone_once_done(empty_db_app: Flask):
    client = empty_db_app.test_client()
    client.post("/setup", data=ADMIN)

    rv = empty_db_app.test_client().get("/setup")

    assert rv.status_code == 404


def test_setup_rejects_mismatched_passwords(empty_db_app: Flask):
    client = empty_db_app.test_client()

    rv = client.post("/setup", data={**ADMIN, "confirm": "other"})

    assert rv.status_code == 200
    assert "Passwords must match" in rv.get_data(as_text=True)
    assert client.get("/").headers["Location"] == "/setup"


def test_setup_rejects_invalid_email(empty_db_app: Flask):
    client = empty_db_app.test_client()

    rv = client.post("/setup", data={**ADMIN, "email": "admin@bookshelf.local"})

    assert rv.status_code == 200
    assert 'class="error"' in rv.get_data(as_text=True)
    assert client.get("/").headers["Location"] == "/setup"


def test_htmx_invalid_setup_returns_partial(empty_db_app: Flask):
    rv = empty_db_app.test_client().post(
        "/setup", data={**ADMIN, "confirm": "other"}, headers=HTMX
    )
    html = rv.get_data(as_text=True)

    assert rv.status_code == 200
    assert "<html" not in html
    assert "Passwords must match" in html


def test_schema_without_admin_redirects_to_setup(db_client: FlaskClient, user: User):
    rv = db_client.get("/login")

    assert rv.status_code == 302
    assert rv.headers["Location"] == "/setup"


def test_setup_rejects_email_of_existing_user(db_client: FlaskClient, user: User):
    rv = db_client.post("/setup", data={**ADMIN, "email": user.email})

    assert rv.status_code == 200
    assert "already exists" in rv.get_data(as_text=True)
    assert db_client.get("/").headers["Location"] == "/setup"


def test_setup_refused_when_admin_created_meanwhile(
    db_client: FlaskClient, db_app: Flask, monkeypatch: pytest.MonkeyPatch
):
    """Another visitor finished setup after this request passed the check."""
    monkeypatch.setattr("bookshelf.routes.setup.setup_needed", lambda _conn: True)
    with db_app.app_context():
        create_user(
            get_session(), "first@example.com", "admin-password", role=Role.ADMIN
        )

    rv = db_client.post("/setup", data=ADMIN)

    assert rv.status_code == 302
    assert rv.headers["Location"] == "/login"
    assert _admin(db_app) is None


def test_app_with_admin_skips_setup(db_client: FlaskClient, db_app: Flask):
    with db_app.app_context():
        create_user(
            get_session(), "admin@example.com", "admin-password", role=Role.ADMIN
        )

    assert db_client.get("/login").status_code == 200
    assert db_client.get("/setup").status_code == 404


def test_setup_rejects_short_password(empty_db_app: Flask):
    client = empty_db_app.test_client()

    rv = client.post("/setup", data={**ADMIN, "password": "short", "confirm": "short"})

    assert rv.status_code == 200
    assert "at least 12 characters" in rv.get_data(as_text=True)
    assert client.get("/").headers["Location"] == "/setup"


def test_setup_uses_configured_min_length(empty_db_app: Flask):
    empty_db_app.config["MIN_PASSWORD_LENGTH"] = 20
    client = empty_db_app.test_client()

    rv = client.post(
        "/setup", data={**ADMIN, "password": "x" * 19, "confirm": "x" * 19}
    )

    assert rv.status_code == 200
    assert "at least 20 characters" in rv.get_data(as_text=True)
    assert client.get("/").headers["Location"] == "/setup"


def test_setup_page_notes_configured_min_length(empty_db_app: Flask):
    empty_db_app.config["MIN_PASSWORD_LENGTH"] = 20

    html = empty_db_app.test_client().get("/setup").get_data(as_text=True)

    assert 'id="password-hint"' in html
    assert "At least 20 characters." in html
    assert 'aria-describedby="password-hint"' in html


def test_setup_token_is_derived_from_the_secret_key():
    """Every worker and pod sharing the secret key asks for the same token."""
    assert setup_token("test-secret-key") == TOKEN
    assert setup_token("another-secret-key") != TOKEN


@pytest.mark.parametrize("token", ["", "wrong-token", TOKEN[:-1]])
def test_setup_rejects_wrong_token(empty_db_app: Flask, token: str):
    client = empty_db_app.test_client()

    rv = client.post("/setup", data={**ADMIN, "setup_token": token})

    assert rv.status_code == 200
    assert 'class="error"' in rv.get_data(as_text=True)
    assert client.get("/").headers["Location"] == "/setup"


def test_only_first_wrong_token_logs_a_warning(empty_db_app: Flask, caplog):
    """Guessing cannot flood the log: the default level leaves DEBUG out."""
    client = empty_db_app.test_client()

    for _ in range(3):
        client.post("/setup", data={**ADMIN, "setup_token": "wrong-token"})

    levels = [
        record.levelno
        for record in caplog.records
        if record.getMessage().startswith("Wrong setup token from 127.0.0.1")
    ]
    assert levels == [logging.WARNING, logging.DEBUG, logging.DEBUG]


def test_setup_token_ignores_case_spaces_and_dashes(empty_db_app: Flask):
    typed = f"  {TOKEN.lower().replace('-', ' ')} "

    rv = empty_db_app.test_client().post("/setup", data={**ADMIN, "setup_token": typed})

    assert rv.status_code == 302
    assert _admin(empty_db_app) is not None


def test_setup_page_logs_token_once(empty_db_app: Flask, caplog):
    client = empty_db_app.test_client()

    client.get("/setup")
    client.get("/setup")

    logged = [m for m in caplog.messages if TOKEN in m]
    assert len(logged) == 1


def test_setup_token_command_prints_token(empty_db_app: Flask):
    rv = empty_db_app.test_cli_runner().invoke(args=["setup-token"])

    assert rv.exit_code == 0, rv.output
    assert TOKEN in rv.output
