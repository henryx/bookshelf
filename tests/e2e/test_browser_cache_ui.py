"""What the browser shows again from its cache: never a private page after a
logout, nor a list's fragment, fetched by htmx, instead of its page."""

import pytest
from flask import Flask
from playwright.sync_api import BrowserType, Page, expect

from bookshelf.db import get_session
from bookshelf.models.books import NewBook, add_book
from bookshelf.models.users import User


@pytest.fixture
def books(db_app: Flask, user: User) -> None:
    """Two pages of books in the reader's collection."""
    with db_app.app_context():
        for n in range(11):
            add_book(get_session(), user.id, NewBook(f"Book {n:02}"))


def _log_out_and_go_back(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}/catalogue")
    expect(page.get_by_text("Book 00")).to_be_visible()
    page.locator("details.avatar summary").click()
    page.get_by_role("button", name="Log out").click()
    expect(page).to_have_url(f"{base_url}/login")

    page.go_back()

    expect(page.get_by_label("Password")).to_be_visible()
    expect(page.get_by_text("Book 00")).to_have_count(0)


def test_going_back_after_a_logout_shows_no_private_page(
    reader_page: Page, live_server: str, books: None
):
    _log_out_and_go_back(reader_page, live_server)


@pytest.mark.skip_browser("firefox")
def test_going_back_after_a_logout_with_the_back_forward_cache(
    browser_type: BrowserType, live_server: str, books: None, user: User, password: str
):
    """
    Chrome keeps whole pages in memory to go back to. Playwright turns that
    off, and its headless shell lacks it: this is the full Chromium.
    """
    browser = browser_type.launch(
        channel="chromium", ignore_default_args=["--disable-back-forward-cache"]
    )
    page = browser.new_page()
    page.goto(f"{live_server}/login")
    page.get_by_label("Email").fill(user.email)
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page).to_have_url(f"{live_server}/")

    _log_out_and_go_back(page, live_server)
    browser.close()


def test_going_back_to_a_list_changed_by_htmx_shows_its_page(
    reader_page: Page, live_server: str, books: None
):
    reader_page.goto(f"{live_server}/catalogue")
    reader_page.get_by_role("link", name="Next").click()
    expect(reader_page).to_have_url(f"{live_server}/catalogue?page=2")
    expect(reader_page.get_by_text("Book 10")).to_be_visible()
    reader_page.goto(f"{live_server}/account")

    reader_page.go_back()

    expect(reader_page).to_have_url(f"{live_server}/catalogue?page=2")
    expect(reader_page.get_by_text("Book 10")).to_be_visible()
    expect(reader_page.get_by_label("Search books")).to_be_visible()
