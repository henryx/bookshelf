"""
A field's errors are tied to it (WCAG 1.3.1, 4.1.3): each error has an id its
field's aria-describedby names, and the field is aria-invalid, in every form.
"""

from html.parser import HTMLParser
from uuid import UUID

import pytest
from flask import Flask
from flask.testing import FlaskClient

from bookshelf.db import get_session
from bookshelf.models.authors import list_authors
from bookshelf.models.books import Author, NewBook, add_book
from bookshelf.models.users import Role, User, create_user
from bookshelf.setup_token import setup_token

HTMX = {"HX-Request": "true"}
CONTROLS = {"input", "select", "textarea"}


class _Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, {k: v or "" for k, v in attrs}))


def _assert_errors_tied(html: str, count: int) -> None:
    """The page has `count` field errors, each described to a control marked invalid."""
    parser = _Tags()
    parser.feed(html)
    errors = [
        attrs
        for tag, attrs in parser.tags
        if tag == "p"
        and "error" in attrs.get("class", "").split()
        and attrs.get("role") != "alert"
    ]
    assert len(errors) == count, errors
    for error in errors:
        assert error.get("id"), error
        described = [
            (tag, attrs)
            for tag, attrs in parser.tags
            if error["id"] in attrs.get("aria-describedby", "").split()
        ]
        assert described, error
        controls = [attrs for tag, attrs in described if tag in CONTROLS]
        assert controls or described[0][0] == "fieldset", error
        for attrs in controls:
            assert attrs.get("aria-invalid") == "true", attrs
    ids = [attrs["id"] for _, attrs in parser.tags if "id" in attrs]
    assert len(ids) == len(set(ids)), "duplicate ids"


def _logged_in(client: FlaskClient, email: str, password: str) -> FlaskClient:
    rv = client.post("/login", data={"email": email, "password": password})
    assert rv.status_code == 302
    return client


@pytest.fixture
def reader(db_client: FlaskClient, user: User, password: str) -> FlaskClient:
    return _logged_in(db_client, user.email, password)


@pytest.fixture
def admin(db_app: Flask, db_client: FlaskClient, password: str) -> FlaskClient:
    with db_app.app_context():
        create_user(get_session(), "boss@example.com", password, role=Role.ADMIN)
    return _logged_in(db_client, "boss@example.com", password)


@pytest.fixture
def dune(db_app: Flask, user: User) -> UUID:
    with db_app.app_context():
        return add_book(
            get_session(),
            user.id,
            NewBook("Dune", authors=(Author("Frank", "Herbert"),)),
        )


@pytest.mark.parametrize("headers", [{}, HTMX])
def test_login(db_client: FlaskClient, headers: dict[str, str]):
    rv = db_client.post(
        "/login", data={"email": "not an email", "password": ""}, headers=headers
    )
    _assert_errors_tied(rv.get_data(as_text=True), 2)


def test_setup(empty_db_app: Flask, monkeypatch: pytest.MonkeyPatch):
    # The wizard, which conftest's setup_complete skips.
    monkeypatch.setattr("bookshelf.routes.setup.setup_needed", lambda _conn: True)
    rv = empty_db_app.test_client().post(
        "/setup",
        data={
            "setup_token": setup_token("test-secret-key"),
            "email": "x",
            "password": "short",
            "confirm": "other",
        },
        headers=HTMX,
    )
    _assert_errors_tied(rv.get_data(as_text=True), 3)


def test_account(reader: FlaskClient):
    rv = reader.post(
        "/account",
        data={
            "name": "x" * 200,
            "current_password": "wrong",
            "password": "a-new-password",
            "confirm": "another-password",
        },
        headers=HTMX,
    )
    _assert_errors_tied(rv.get_data(as_text=True), 2)


@pytest.mark.parametrize("headers", [{}, HTMX])
def test_add_book(reader: FlaskClient, headers: dict[str, str]):
    rv = reader.post(
        "/books/new",
        data={
            "title": "",
            "authors-0-name": "x" * 200,
            "authors-0-surname": "Herbert",
            "categories-0": "x" * 100,
            "copies": "1",
        },
        headers=headers,
    )
    _assert_errors_tied(rv.get_data(as_text=True), 3)


def test_edit_book(reader: FlaskClient, dune: UUID):
    rv = reader.post(
        f"/books/{dune}",
        data={
            "authors-0-name": "Frank",
            "authors-0-surname": "x" * 200,
            "publication_year": "soon",
            "copies": "1",
        },
        headers=HTMX,
    )
    _assert_errors_tied(
        rv.get_data(as_text=True), 3
    )  # The year's two errors among them


def test_create_user(admin: FlaskClient):
    rv = admin.post(
        "/admin/users",
        data={
            "email": "x",
            "auth_method": "LOCAL",
            "password": "a-new-password",
            "confirm": "other",
        },
        headers=HTMX,
    )
    _assert_errors_tied(rv.get_data(as_text=True), 2)


def test_edit_user(admin: FlaskClient, user: User):
    rv = admin.post(
        f"/admin/users/{user.id}",
        data={
            "role": "NOBODY",
            "auth_method": "LOCAL",
            "password": "a-new-password",
            "confirm": "other",
        },
        headers=HTMX,
    )
    _assert_errors_tied(rv.get_data(as_text=True), 2)


def test_copy_collection(admin: FlaskClient, user: User):
    rv = admin.post(
        f"/admin/users/{user.id}/copy-collection",
        data={"target": "", "mode": "NEITHER"},
        headers=HTMX,
    )
    _assert_errors_tied(rv.get_data(as_text=True), 2)


def test_link_collection(admin: FlaskClient, user: User):
    rv = admin.post(
        f"/admin/users/{user.id}/link-collection", data={"target": ""}, headers=HTMX
    )
    _assert_errors_tied(rv.get_data(as_text=True), 1)


def test_rename_author(reader: FlaskClient, db_app: Flask, dune: UUID):
    with db_app.app_context():
        (entry,) = list_authors(get_session(), "Herbert").authors
    rv = reader.post(
        f"/authors/{entry.id}", data={"name": "Frank", "surname": ""}, headers=HTMX
    )
    _assert_errors_tied(rv.get_data(as_text=True), 1)
