"""NUL characters, which PostgreSQL refuses in text: a 400, the same on Firebird."""

import pytest
from flask.testing import FlaskClient

from bookshelf import NUL_REFUSED
from bookshelf.models.users import User

HTMX = {"HX-Request": "true"}


@pytest.fixture
def client(db_client: FlaskClient, user: User, password: str) -> FlaskClient:
    rv = db_client.post("/login", data={"email": user.email, "password": password})
    assert rv.status_code == 302
    return db_client


@pytest.mark.parametrize(
    "url",
    [
        "/?q=a%00b",
        "/catalogue?q=a%00b",
        "/authors?q=a%00b",
        "/authors/suggestions?field=surname&q=a%00b",
        "/books/suggestions?field=title&q=a%00b",
        "/publishers/suggestions?q=a%00b",
        "/categories/suggestions?q=a%00b",
        "/catalogue?q=dune&q=a%00b",  # not only a parameter's first value
    ],
)
def test_searches_refuse_nul_characters(client: FlaskClient, url: str):
    rv = client.get(url, follow_redirects=True)

    assert rv.status_code == 400
    assert NUL_REFUSED in rv.get_data(as_text=True)


@pytest.mark.parametrize(
    ("url", "data"),
    [
        ("/books/new", {"title": "Du\0ne", "copies": "1"}),
        ("/account", {"email": "ada@example.com", "name": "A\0da"}),
    ],
    ids=["add-book", "account"],
)
def test_forms_refuse_nul_characters(
    client: FlaskClient, url: str, data: dict[str, str]
):
    rv = client.post(url, data=data, headers=HTMX)

    assert rv.status_code == 400
    assert NUL_REFUSED in rv.get_data(as_text=True)
    assert rv.headers["HX-Retarget"] == "#error-banner"


def test_login_refuses_nul_characters(db_client: FlaskClient):
    rv = db_client.post("/login", data={"email": "a\0@example.com", "password": "x"})

    assert rv.status_code == 400
