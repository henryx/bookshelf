"""Linking and unlinking users in the admin area, and who shares a collection on its page."""

import re
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient

from bookshelf.db import get_session
from bookshelf.models.authors import list_authors
from bookshelf.models.books import (
    Author,
    NewBook,
    add_book,
    link_collection,
    list_collection,
    unlink_collection,
)
from bookshelf.models.users import (
    Role,
    User,
    create_user,
    delete_user,
    linked_user_ids,
    list_sharers,
    list_users,
)

HTMX = {"HX-Request": "true"}


@pytest.fixture
def ann(db_app: Flask, user: User) -> User:
    """`user`, who owns Dune (2 copies)."""
    with db_app.app_context():
        add_book(get_session(), user.id, NewBook("Dune"), copies=2)
    return user


@pytest.fixture
def bob(db_app: Flask, password: str) -> User:
    """Owns Emma."""
    with db_app.app_context():
        session = get_session()
        bob = create_user(
            session, "bob@example.com", password, name="Bob", surname="Smith"
        )
        add_book(session, bob.id, NewBook("Emma"))
    return bob


@pytest.fixture
def linked(db_app: Flask, ann: User, bob: User) -> None:
    """Bob shares Ann's collection."""
    with db_app.app_context():
        link_collection(get_session(), bob.id, ann.id)


@pytest.fixture
def admin(db_client: FlaskClient, db_app: Flask, password: str) -> FlaskClient:
    with db_app.app_context():
        boss = create_user(get_session(), "boss@example.com", password, role=Role.ADMIN)
    db_client.post("/login", data={"email": boss.email, "password": password})
    return db_client


def _details(user: User) -> str:
    return f"/admin/users/{user.id}"


def _link(client: FlaskClient, user: User, target: object, **kw):
    return client.post(
        f"{_details(user)}/link-collection", data={"target": str(target)}, **kw
    )


def _titles(app: Flask, user: User) -> list[str]:
    with app.app_context():
        return [b.title for b in list_collection(get_session(), user.id).books]


def _form(html: str, form_id: str) -> str:
    found = re.search(rf'<form id="{form_id}".*?</form>', html, re.DOTALL)
    assert found is not None
    return found[0]


def _label_near(html: str, text: str, tag: str) -> bool:
    """Whether the `tag` element holding `text` also has the "Linked" label."""
    found = [
        e for e in re.findall(rf"<{tag}>.*?</{tag}>", html, re.DOTALL) if text in e
    ]
    assert len(found) == 1
    return '<span class="linked-label">Linked</span>' in found[0]


def _tooltip(html: str, title: str) -> str:
    """The text of the tooltip on the "Linked" label beside the page's title."""
    (heading,) = [e for e in re.findall(r"<h2>.*?</h2>", html, re.DOTALL) if title in e]
    label = re.search(r'<span class="linked-label"[^>]*>Linked</span>', heading)
    assert label is not None
    assert 'tabindex="0"' in label[0]
    assert 'aria-describedby="linked-with"' in label[0]
    tooltip = re.search(r'<span id="linked-with"[^>]*>(.*?)</span>', heading, re.DOTALL)
    assert tooltip is not None
    return " ".join(tooltip[1].split())


# Model


def test_linked_user_ids(db_app, admin, ann, bob, linked):
    with db_app.app_context():
        assert linked_user_ids(get_session()) == {ann.id, bob.id}

        unlink_collection(get_session(), bob.id)

        assert linked_user_ids(get_session()) == set()


def test_list_sharers(db_app, ann, bob, linked):
    with db_app.app_context():
        assert [u.email for u in list_sharers(get_session(), ann.id)] == [bob.email]
        assert [u.email for u in list_sharers(get_session(), bob.id)] == [ann.email]
        unlink_collection(get_session(), bob.id)
        assert list_sharers(get_session(), ann.id) == []


# The details


def test_details_offer_linking_to_another_user(admin, ann, bob):
    form = _form(
        admin.get(_details(bob), headers=HTMX).get_data(as_text=True),
        "link-collection-form",
    )

    assert f'hx-post="{_details(bob)}/link-collection"' in form
    assert f'value="{ann.id}"' in form
    assert f'value="{bob.id}"' not in form
    assert "Unlink" not in form


def test_details_of_a_user_who_shares_offer_only_unlinking(admin, ann, bob, linked):
    html = admin.get(_details(bob), headers=HTMX).get_data(as_text=True)
    form = _form(html, "link-collection-form")

    assert f"Shared with {ann.email}." in form
    assert f'hx-post="{_details(bob)}/unlink-collection"' in form
    assert "<select" not in form
    # Nor copying to a user of the same collection.
    assert f'value="{ann.id}"' not in _form(html, "copy-collection-form")


def test_the_users_table_labels_linked_users(admin, ann, bob, linked):
    html = admin.get("/admin/users").get_data(as_text=True)

    assert _label_near(html, ann.email, "tr")
    assert _label_near(html, bob.email, "tr")
    assert not _label_near(html, "boss@example.com", "tr")


# Linking


@pytest.mark.parametrize("headers", [HTMX, {}], ids=["htmx", "plain"])
def test_link(admin, db_app, ann, bob, headers):
    rv = _link(admin, bob, ann.id, headers=headers)

    if headers:
        assert rv.status_code == 204
        assert rv.headers["HX-Redirect"] == "/admin/users"
    else:
        assert rv.status_code == 302
        assert rv.headers["Location"] == "/admin/users"
    assert _titles(db_app, ann) == _titles(db_app, bob) == ["Dune", "Emma"]
    page = admin.get("/admin/users").get_data(as_text=True)
    assert (
        f"User {bob.email} linked to the collection of {ann.email}: "
        "1 book added, 0 with more copies." in page
    )


@pytest.mark.parametrize("headers", [HTMX, {}], ids=["htmx", "plain"])
@pytest.mark.parametrize("target", ["", "self", "unknown"])
def test_link_refuses_an_invalid_target(admin, db_app, bob, target, headers):
    chosen = {"self": bob.id, "unknown": uuid4()}.get(target, "")

    rv = _link(admin, bob, chosen, headers=headers)
    html = rv.get_data(as_text=True)

    assert rv.status_code == 200
    assert 'class="error"' in _form(html, "link-collection-form")
    assert ("<html" in html) is not bool(headers)
    assert _titles(db_app, bob) == ["Emma"]


def test_link_to_a_user_deleted_meanwhile(admin, db_app, ann, bob, monkeypatch):
    def listed_then_deleted(session):
        users = list_users(session)
        delete_user(session, ann)
        return users

    monkeypatch.setattr("bookshelf.routes.admin.list_users", listed_then_deleted)

    rv = _link(admin, bob, ann.id, headers=HTMX)

    assert "That user no longer exists." in rv.get_data(as_text=True)
    assert _titles(db_app, bob) == ["Emma"]


def test_link_a_user_linked_meanwhile(admin, db_app, ann, bob, linked):
    """The form was shown before: now it says who they share with."""
    rv = _link(admin, bob, ann.id, headers=HTMX)
    html = rv.get_data(as_text=True)

    assert "This user already shares a collection: unlink them first." in html
    assert f"Shared with {ann.email}." in html
    assert "/unlink-collection" in html


# Unlinking


@pytest.mark.parametrize("headers", [HTMX, {}], ids=["htmx", "plain"])
def test_unlink(admin, db_app, ann, bob, linked, headers):
    rv = admin.post(f"{_details(bob)}/unlink-collection", headers=headers)

    assert rv.status_code == (204 if headers else 302)
    assert _titles(db_app, bob) == []
    assert _titles(db_app, ann) == ["Dune", "Emma"]
    page = admin.get("/admin/users").get_data(as_text=True)
    assert f"User {bob.email} unlinked: their collection is now empty." in page


def test_unlink_a_user_who_shares_with_nobody(admin, db_app, bob):
    admin.post(f"{_details(bob)}/unlink-collection")

    assert _titles(db_app, bob) == ["Emma"]
    page = admin.get("/admin/users").get_data(as_text=True)
    assert f"User {bob.email} shares their collection with nobody." in page


@pytest.mark.parametrize("action", ["link-collection", "unlink-collection"])
def test_only_admins_link_and_unlink(
    db_client, db_app, ann, bob, linked, password, action
):
    db_client.post("/login", data={"email": ann.email, "password": password})

    rv = db_client.post(f"{_details(bob)}/{action}", data={"target": str(ann.id)})

    assert rv.status_code == 403
    assert _titles(db_app, bob) == ["Dune", "Emma"]


@pytest.mark.parametrize("action", ["link-collection", "unlink-collection"])
def test_link_and_unlink_an_unknown_user(admin, action):
    rv = admin.post(f"/admin/users/{uuid4()}/{action}", data={"target": ""})

    assert rv.status_code == 404


# Copying


def test_copy_to_a_user_of_the_same_collection_is_refused(
    admin, db_app, ann, bob, linked
):
    rv = admin.post(
        f"{_details(ann)}/copy-collection",
        data={"target": str(bob.id), "mode": "REPLACE"},
        headers=HTMX,
    )

    assert rv.status_code == 200
    assert 'class="error"' in rv.get_data(as_text=True)
    assert _titles(db_app, ann) == ["Dune", "Emma"]


# The collection page


def test_the_collection_names_who_shares_it(db_client, ann, bob, linked, password):
    db_client.post("/login", data={"email": ann.email, "password": password})

    html = db_client.get("/").get_data(as_text=True)

    assert _tooltip(html, "Your collection") == "Shared with Bob Smith"
    assert "you see the same books" not in html


def test_the_collection_names_everyone_who_shares_it(
    db_app, db_client, ann, bob, linked, password
):
    """By email, those without a name."""
    with db_app.app_context():
        session = get_session()
        carl = create_user(session, "carl@example.com", password)
        link_collection(session, carl.id, ann.id)
    db_client.post("/login", data={"email": ann.email, "password": password})

    html = db_client.get("/").get_data(as_text=True)

    names = _tooltip(html, "Your collection").removeprefix("Shared with ")
    assert sorted(names.split(", ")) == ["Bob Smith", "carl@example.com"]


def test_an_authors_books_in_a_shared_collection_have_the_label(
    db_app, db_client, ann, bob, linked, password
):
    with db_app.app_context():
        session = get_session()
        book = NewBook("Persuasion", authors=(Author("Jane", "Austen"),))
        add_book(session, ann.id, book)
        (jane,) = list_authors(session, "austen").authors
    db_client.post("/login", data={"email": ann.email, "password": password})

    html = db_client.get(f"/?author={jane.id}").get_data(as_text=True)

    assert _tooltip(html, "Your books by Jane Austen") == "Shared with Bob Smith"


def test_a_personal_collection_names_nobody(db_client, ann, bob, password):
    db_client.post("/login", data={"email": ann.email, "password": password})

    html = db_client.get("/").get_data(as_text=True)

    assert "Shared with" not in html
    assert "linked-label" not in html
