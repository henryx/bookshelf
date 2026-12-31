"""Looking a book up online by its ISBN: Google Books, OPAC SBN (Italian ones), Open Library."""

import html
import logging
import math
import re
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from importlib.metadata import version
from threading import Thread

import requests

from bookshelf.models.books.isbn import isbn_10_of
from bookshelf.models.books.model import Author

GOOGLE_BOOKS_URL = "https://www.googleapis.com/books/v1/volumes"
# The catalogue of the Italian libraries, as its mobile app asks it: without
# credentials, unlike ICCU's API (api.iccu.sbn.it), but undocumented.
OPAC_SBN_URL = "https://opac.sbn.it/opacmobilegw/search.json"
OPEN_LIBRARY_URL = "https://openlibrary.org/api/books"
# Seconds each whole request gets (_get_json): at most four in turn (OPAC SBN
# may take two), within APP_TIMEOUT.
_TIMEOUT = 5
_HEADERS = {"User-Agent": f"Bookshelf/{version('bookshelf')}"}
# Also next to letters: OPAC SBN has "c1950" and "stampa2009".
_YEAR = re.compile(r"(?<!\d)\d{4}(?!\d)")
# The ISBNs of Italian publishers.
_ITALIAN = ("97888", "97912")
# In OPAC SBN: the marks around the words sorting skips, an author's dates,
# and a publication's "place : publisher, year", without a publisher if unknown.
_SBN_MARKS = re.compile(r"[\x80-\x9f]")
_SBN_DATES = re.compile(r"<[^>]*>")
_SBN_PUBLISHER = re.compile(r" : (?!\[?s\.\s?n\.)([^,;]+)", re.IGNORECASE)
# A description's line and paragraph ends, and its other tags.
_BREAK = re.compile(r"<(?:br|/p|/div|/li)\b[^>]*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")
_SPACES = re.compile(r"\s+")

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FoundBook:
    """A book as an online catalogue (`source`) has it; None or () for what it lacks."""

    source: str
    title: str | None
    authors: tuple[Author, ...]
    publisher: str | None
    publication_year: int | None
    plot: str | None
    categories: tuple[str, ...]


class BookLookupError(Exception):
    """A service could not be asked, and no other had the book."""

    def __init__(self, isbn: str, failed: list[str]) -> None:
        super().__init__(
            f"Could not reach {' or '.join(failed)} to look up ISBN {isbn}. "
            "Try again later, or fill in the book yourself."
        )
        self.isbn = isbn


def look_up_isbn(isbn: str, *, google_books_key: str | None = None) -> FoundBook | None:
    """
    The book with this ISBN-13 as Google Books has it, else, an Italian one,
    as OPAC SBN has it, else as Open Library has it; None when none has it.
    Raises BookLookupError when a service could not be asked (unreachable,
    too slow, an error or over its quota) and no other had the book. `google_books_key`: a Google Books API key,
    for more lookups a day than Google allows without one.
    """
    sources: list[tuple[str, Callable[[], FoundBook | None]]] = [
        ("Google Books", lambda: _from_google_books(isbn, google_books_key))
    ]
    if isbn.startswith(_ITALIAN):
        sources.append(("OPAC SBN", lambda: _from_opac_sbn(isbn)))
    sources.append(("Open Library", lambda: _from_open_library(isbn)))
    failed = []
    for source, find in sources:
        try:
            found = find()
        except requests.RequestException:
            logger.warning(
                "Looking up ISBN %s in %s failed", isbn, source, exc_info=True
            )
            failed.append(source)
            continue
        if found is not None:
            return found
    if failed:
        raise BookLookupError(isbn, failed)
    return None


def _from_google_books(isbn: str, key: str | None) -> FoundBook | None:
    # The key in a header: in the URL, a failed request's logged error would show it.
    headers = {"X-goog-api-key": key} if key else {}
    data = _get_json(GOOGLE_BOOKS_URL, {"q": f"isbn:{isbn}"}, headers)
    items = _list(data, "items")
    if not items:
        return None
    info = _member(items[0], "volumeInfo")
    return FoundBook(
        source="Google Books",
        title=_text(info, "title"),
        authors=tuple(_author(name) for name in _texts(info, "authors")),
        publisher=_text(info, "publisher"),
        publication_year=_year(_text(info, "publishedDate")),
        plot=_plain(_text(info, "description")),
        categories=tuple(_texts(info, "categories")),
    )


def _from_opac_sbn(isbn: str) -> FoundBook | None:
    """
    The earliest printing OPAC SBN has with this ISBN. Books published
    before 2007 often have their ISBN-10 only, so that is asked for next.
    """
    for code in (isbn, isbn_10_of(isbn)):
        if code is None:
            continue
        answer = _get_json(OPAC_SBN_URL, {"isbn": code}, {})
        records = [r for r in _list(answer, "briefRecords") if _sbn_title(r)]
        if records:
            return min(
                map(_sbn_book, records),
                key=lambda book: book.publication_year or math.inf,
            )
    return None


def _sbn_book(record: object) -> FoundBook:
    # No plot in this catalogue, nor categories; other authors than the main
    # one are only in the title's credits and in the full record.
    author = _tidy(_SBN_DATES.sub("", _text(record, "autorePrincipale") or ""))
    publication = _text(record, "pubblicazione") or ""
    publisher = _SBN_PUBLISHER.search(publication)
    return FoundBook(
        source="OPAC SBN",
        title=_sbn_title(record),
        authors=(_sbn_author(author),) if author else (),
        publisher=_tidy(publisher[1].strip("[] ")) if publisher else None,
        publication_year=_year(publication),
        plot=None,
        categories=(),
    )


def _sbn_title(record: object) -> str | None:
    """The title without its credits: "Title : subtitle / credits"."""
    text = _SBN_MARKS.sub("", _text(record, "titolo") or "")
    return _tidy(text.partition(" / ")[0].replace(" : ", ": "))


def _sbn_author(text: str) -> Author:
    """A person has a comma ("Orwell, George"); any other name is kept whole."""
    return _author(text) if "," in text else Author("", text)


def _from_open_library(isbn: str) -> FoundBook | None:
    params = {"bibkeys": f"ISBN:{isbn}", "jscmd": "data", "format": "json"}
    book = _member(_get_json(OPEN_LIBRARY_URL, params, {}), f"ISBN:{isbn}")
    if not isinstance(book, dict):
        return None
    publishers = _names(book, "publishers")
    # No plot in this API; its subjects ("Large type books") are no categories.
    return FoundBook(
        source="Open Library",
        title=_text(book, "title"),
        authors=tuple(_author(name) for name in _names(book, "authors")),
        publisher=publishers[0] if publishers else None,
        publication_year=_year(_text(book, "publish_date")),
        plot=None,
        categories=(),
    )


def _get_json(url: str, params: dict[str, str], headers: dict[str, str]) -> object:
    """
    The JSON answer; requests.RequestException when there is none within
    _TIMEOUT. requests' own timeout starts again at each address, redirect and
    read, so the request runs in a thread, left behind when its time is up.
    """
    answer: Future[object] = Future()

    def ask() -> None:
        try:
            response = requests.get(
                url, params=params, headers={**_HEADERS, **headers}, timeout=_TIMEOUT
            )
            response.raise_for_status()
            answer.set_result(response.json())
        except BaseException as e:  # noqa: BLE001 - answer.result() raises it again
            answer.set_exception(e)

    # A daemon: one left behind does not hold up the worker's exit.
    Thread(target=ask, name="book-lookup", daemon=True).start()
    try:
        return answer.result(timeout=_TIMEOUT)
    except TimeoutError as e:
        raise requests.Timeout(f"No whole answer in {_TIMEOUT} seconds") from e


def _member(data: object, key: str) -> object:
    return data.get(key) if isinstance(data, dict) else None


def _list(data: object, key: str) -> list[object]:
    value = _member(data, key)
    return value if isinstance(value, list) else []


def _tidy(value: object) -> str | None:
    """A text with its spaces tidied; None for a blank one or no text."""
    if not isinstance(value, str):
        return None
    return _SPACES.sub(" ", value).strip() or None


def _text(data: object, key: str) -> str | None:
    return _tidy(_member(data, key))


def _texts(data: object, key: str) -> list[str]:
    """A list of texts, the blank ones left out."""
    return [text for value in _list(data, key) if (text := _tidy(value))]


def _names(data: object, key: str) -> list[str]:
    """The names of a list of {"name": ...} (Open Library's authors, publishers)."""
    return [name for entry in _list(data, key) if (name := _text(entry, "name"))]


def _author(text: str) -> Author:
    """
    "Name Surname" split at the last space, or "Surname, Name"; one word is
    a surname (an author known by one name).
    """
    if "," in text:
        surname, _, name = text.partition(",")
        return Author(name.strip(), surname.strip())
    name, _, surname = text.rpartition(" ")
    return Author(name, surname)


def _year(date: str | None) -> int | None:
    """The year of a date given as "1965", "1965-08-01" or "August 1965"."""
    found = _YEAR.search(date or "")
    return int(found[0]) if found else None


def _plain(text: str | None) -> str | None:
    """
    A description without its HTML (Google Books' may have some), one line
    per paragraph.
    """
    if text is None:
        return None
    plain = html.unescape(_TAG.sub("", _BREAK.sub("\n", text)))
    return "\n".join(line for line in map(_tidy, plain.splitlines()) if line) or None
