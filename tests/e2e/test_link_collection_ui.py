"""An admin links a user to another's collection, and unlinks them, in the user's dialog."""

import pytest
from flask import Flask
from playwright.sync_api import Locator, Page, expect

from bookshelf.db import get_session
from bookshelf.models.books import NewBook, add_book, link_collection
from bookshelf.models.users import User, create_user


@pytest.fixture
def bob(db_app: Flask, user: User, password: str) -> User:
    """Bob owns Emma; `user` owns Dune."""
    with db_app.app_context():
        session = get_session()
        bob = create_user(session, "bob@example.com", password)
        add_book(session, user.id, NewBook("Dune"))
        add_book(session, bob.id, NewBook("Emma"))
    return bob


def _open(page: Page, base_url: str, user: User) -> Locator:
    """The user's dialog, opened from the list."""
    page.goto(f"{base_url}/admin/users")
    page.get_by_role("link", name=user.email).click()
    form = page.get_by_role("form", name="Shared collection")
    expect(form).to_be_visible()
    return form


def test_link_then_unlink(admin_page: Page, live_server: str, user: User, bob: User):
    asked: list[str] = []

    def accept(dialog) -> None:
        asked.append(dialog.message)
        dialog.accept()

    admin_page.on("dialog", accept)
    form = _open(admin_page, live_server, bob)
    form.get_by_label("Link to").select_option(label=user.email)
    form.get_by_role("button", name="Link", exact=True).click()

    expect(admin_page.locator(".flash")).to_contain_text(
        f"User {bob.email} linked to the collection of {user.email}: 1 book added"
    )

    form = _open(admin_page, live_server, bob)
    expect(form).to_contain_text(f"Shared with {user.email}.")
    form.get_by_role("button", name="Unlink").click()

    expect(admin_page.locator(".flash")).to_contain_text(
        f"User {bob.email} unlinked: their collection is now empty."
    )
    assert [message.split("?")[0] for message in asked] == [
        f"Link {bob.email}",
        f"Unlink {bob.email}",
    ]


def test_link_without_a_choice_stays_in_the_dialog(
    admin_page: Page, live_server: str, bob: User
):
    admin_page.on("dialog", lambda dialog: dialog.accept())
    form = _open(admin_page, live_server, bob)
    form.get_by_label("Link to").evaluate("field => field.removeAttribute('required')")

    form.get_by_role("button", name="Link", exact=True).click()

    field = admin_page.get_by_label("Link to")
    expect(field).to_have_attribute("aria-invalid", "true")
    expect(field).to_have_accessible_description("Choose a user.")
    expect(field).to_be_focused()


def test_the_linked_label_names_the_others_in_a_tooltip(
    db_app: Flask, reader_page: Page, live_server: str, user: User, bob: User
):
    with db_app.app_context():
        link_collection(get_session(), user.id, bob.id)
    # A phone's width: the tooltip must not widen the page.
    reader_page.set_viewport_size({"width": 320, "height": 640})
    reader_page.goto(f"{live_server}/")
    label = reader_page.get_by_text("Linked", exact=True)
    tooltip = reader_page.get_by_role("tooltip")
    expect(label).to_have_accessible_description(f"Shared with {bob.email}")
    expect(tooltip).to_be_hidden()

    label.hover()
    expect(tooltip).to_be_visible()
    expect(tooltip).to_have_text(f"Shared with {bob.email}")
    assert reader_page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )
    # It stays while the pointer is on it.
    tooltip.hover()
    expect(tooltip).to_be_visible()

    reader_page.mouse.move(0, 0)
    expect(tooltip).to_be_hidden()

    label.focus()
    expect(tooltip).to_be_visible()
