"""The skip link (WCAG 2.4.1): the first Tab offers to jump past the top bar."""

import pytest
from playwright.sync_api import Page, expect


def _skip(page: Page) -> None:
    link = page.get_by_role("link", name="Skip to content")
    expect(link).not_to_be_in_viewport()

    page.keyboard.press("Tab")

    expect(link).to_be_focused()
    expect(link).to_be_in_viewport()
    page.keyboard.press("Enter")
    page.keyboard.press("Tab")


@pytest.mark.parametrize(
    ("path", "search"),
    [
        ("/", "Search books"),
        ("/catalogue", "Search books"),
        ("/authors/", "Search authors"),
    ],
)
def test_skip_link_leads_to_the_search(
    reader_page: Page, live_server: str, path: str, search: str
):
    """The search sits in the hero, after the top bar: skipping to <main> would miss it."""
    reader_page.goto(f"{live_server}{path}")

    _skip(reader_page)

    expect(reader_page.get_by_label(search)).to_be_focused()


def test_skip_link_leads_to_the_main_content(reader_page: Page, live_server: str):
    reader_page.goto(f"{live_server}/account")

    _skip(reader_page)

    assert reader_page.evaluate("document.activeElement.closest('main') !== null")


def test_no_skip_link_without_a_top_bar(page: Page, live_server: str):
    page.goto(f"{live_server}/login")

    expect(page.get_by_role("link", name="Skip to content")).to_have_count(0)
