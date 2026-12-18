"""A form swapped in with field errors moves to its first invalid field (js/errors.js),
so a screen reader reads it with its errors (WCAG 4.1.3)."""

from playwright.sync_api import Page, expect


def test_first_invalid_field_is_focused(
    reader_page: Page, live_server: str, password: str
):
    reader_page.goto(f"{live_server}/account")
    reader_page.get_by_label("Current password").fill(password)
    reader_page.get_by_label("New password", exact=True).fill("a-new-password")
    reader_page.get_by_label("Confirm new password").fill("another-password")

    reader_page.get_by_role("button", name="Save").click()

    confirm = reader_page.get_by_label("Confirm new password")
    expect(confirm).to_have_attribute("aria-invalid", "true")
    expect(confirm).to_be_focused()
    expect(confirm).to_have_accessible_description("Passwords must match")


def test_login_errors_take_focus_from_autofocus(page: Page, live_server: str):
    """The email has autofocus; an error on the password still takes the focus."""
    page.goto(f"{live_server}/login")
    page.get_by_label("Email").fill("nobody@example.com")
    page.get_by_label("Password").fill("x")
    page.evaluate("document.getElementById('password').value = ''")
    page.evaluate("document.getElementById('password').removeAttribute('required')")

    page.get_by_role("button", name="Log in").click()

    expect(page.get_by_label("Password")).to_be_focused()
