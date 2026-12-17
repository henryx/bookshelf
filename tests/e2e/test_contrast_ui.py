"""Controls stand out from the page in both themes (WCAG 1.4.11: 3:1 for controls)."""

from typing import Literal
from uuid import UUID

import pytest
from flask import Flask
from playwright.sync_api import Page, expect

from bookshelf.db import get_session
from bookshelf.models.books import NewBook, add_book
from bookshelf.models.users import User

type Scheme = Literal["light", "dark"]

# window.contrast(a, b): the WCAG contrast ratio of two CSS colors.
_CONTRAST = """
() => {
  const rgb = (color) => {
    const probe = document.createElement("i");
    probe.style.color = color;
    document.body.append(probe);
    const parsed = getComputedStyle(probe).color.match(/[\\d.]+/g).map(Number);
    probe.remove();
    return parsed;
  };
  const luminance = (color) => {
    const [r, g, b] = rgb(color).map((v) => {
      const c = v / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  window.contrast = (a, b) => {
    const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
  };
}
"""


def _open(page: Page, url: str, scheme: Scheme) -> None:
    page.emulate_media(color_scheme=scheme)
    page.goto(url)
    page.evaluate(_CONTRAST)


def _variable(page: Page, name: str) -> str:
    return page.evaluate(
        "(name) => getComputedStyle(document.documentElement).getPropertyValue(name)",
        name,
    )


def _contrast(page: Page, a: str, b: str) -> float:
    return page.evaluate("([a, b]) => window.contrast(a, b)", [a, b])


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_field_borders_have_3_to_1_contrast(
    page: Page, live_server: str, scheme: Scheme
):
    _open(page, f"{live_server}/login", scheme)
    fields = page.evaluate("""
      () => [...document.querySelectorAll("input:not([type=hidden]), select, textarea")]
        .map((field) => {
          const style = getComputedStyle(field);
          const paper = getComputedStyle(document.documentElement).getPropertyValue("--paper");
          return {
            name: field.name,
            page: window.contrast(style.borderTopColor, paper),
            field: window.contrast(style.borderTopColor, style.backgroundColor),
          };
        })
    """)
    assert fields
    for field in fields:
        assert field["page"] >= 3, field
        assert field["field"] >= 3, field


@pytest.fixture
def dune(db_app: Flask, user: User) -> UUID:
    """An unscored book in the reader's collection."""
    with db_app.app_context():
        return add_book(get_session(), user.id, NewBook("Dune"))


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_unscored_stars_have_3_to_1_contrast(
    reader_page: Page, live_server: str, dune, scheme: Scheme
):
    _open(reader_page, f"{live_server}/", scheme)
    star = reader_page.get_by_role("button", name="1 of 5 stars for Dune")
    expect(star).to_be_visible()
    off = star.evaluate("(star) => getComputedStyle(star).color")
    on = _variable(reader_page, "--star-on")

    for background in ("--paper", "--paper-raised"):
        assert _contrast(reader_page, off, _variable(reader_page, background)) >= 3
    # Still clearly fainter than a scored star.
    assert _contrast(reader_page, on, off) >= 2
