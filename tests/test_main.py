"""The main page: the book list with search, sorting and pages."""

import re
from collections.abc import Iterator
from datetime import date
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from raw_db import raw
from sqlalchemy import Connection, Engine, event

from bookshelf.db import get_session
from bookshelf.models.books import (
    PAGE_SIZE,
    PAGE_SIZES,
    Sort,
    list_books,
    list_collection,
)
from bookshelf.models.users import User

HTMX = {"HX-Request": "true"}


@pytest.fixture
def client(db_client: FlaskClient, user: User, password: str) -> FlaskClient:
    rv = db_client.post("/login", data={"email": user.email, "password": password})
    assert rv.status_code == 302
    return db_client


def _add_book(
    app: Flask,
    title: str,
    authors: tuple[str, ...] = (),
    *,
    isbn: str | None = None,
    year: int | None = None,
    added: date | None = None,
) -> None:
    with app.app_context():
        session = get_session()
        book_id = uuid4()
        with raw(session).cursor() as cur:
            cur.execute(
                "INSERT INTO BOOKS (ID, TITLE, ISBN, PUBLICATION_YEAR, CREATED_AT) "
                "VALUES (?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))",
                (book_id, title, isbn, year, added),
            )
            for order, full_name in enumerate(authors, start=1):
                # "Terry Pratchett": name "Terry", surname "Pratchett".
                name, _, surname = full_name.rpartition(" ")
                cur.execute(
                    "SELECT ID FROM AUTHORS WHERE NAME = ? AND SURNAME = ?",
                    (name, surname),
                )
                row = cur.fetchone()
                author_id = row[0] if row else uuid4()
                if row is None:
                    cur.execute(
                        "INSERT INTO AUTHORS (ID, NAME, SURNAME) VALUES (?, ?, ?)",
                        (author_id, name, surname),
                    )
                cur.execute(
                    "INSERT INTO BOOK_AUTHORS (BOOK_ID, AUTHOR_ID, SORT_ORDER) "
                    "VALUES (?, ?, ?)",
                    (book_id, author_id, order),
                )
        session.commit()


def _titles(html: str) -> list[str]:
    return re.findall(r'<a class="book-title"[^>]*>([^<]*)</a>', html)


def test_main_page_lists_books_with_authors_and_year(db_app, client):
    _add_book(db_app, "Good Omens", ("Terry Pratchett", "Neil Gaiman"), year=1990)

    html = client.get("/catalogue").get_data(as_text=True)

    assert "<html" in html
    assert _titles(html) == ["Good Omens"]
    authors = re.search(r'<span class="book-authors">(.*?)</span>', html)
    assert authors is not None
    assert re.sub(r"<[^>]+>", "", authors.group(1)) == "Terry Pratchett, Neil Gaiman"
    assert "1990" in html
    assert 'name="q"' in html
    assert "hx-indicator" in html


def test_main_page_without_books_says_so(client):
    html = client.get("/catalogue").get_data(as_text=True)

    assert _titles(html) == []
    assert "No books in the library yet." in html


def test_books_sorted_by_title_ignoring_case_by_default(db_app, client):
    for title in ("dune", "Emma", "Anathem"):
        _add_book(db_app, title)

    html = client.get("/catalogue").get_data(as_text=True)

    assert _titles(html) == ["Anathem", "dune", "Emma"]


def test_books_sorted_by_first_author_without_authors_last(db_app, client):
    """By surname, then name, ignoring case."""
    _add_book(db_app, "A", ("Zadie Smith",))
    _add_book(db_app, "B")
    _add_book(db_app, "C", ("ann Leckie", "Zadie Smith"))
    _add_book(db_app, "D", ("Banks",))
    _add_book(db_app, "E", ("Adam Smith",))

    html = client.get("/catalogue?sort=author").get_data(as_text=True)

    assert _titles(html) == ["D", "C", "E", "A", "B"]


def test_books_sorted_by_date_added_newest_first(db_app, client):
    _add_book(db_app, "Old", added=date(2020, 1, 1))
    _add_book(db_app, "New", added=date(2024, 1, 1))
    _add_book(db_app, "Middle", added=date(2022, 1, 1))

    html = client.get("/catalogue?sort=added").get_data(as_text=True)

    assert _titles(html) == ["New", "Middle", "Old"]


def test_unknown_sort_falls_back_to_title(db_app, client):
    _add_book(db_app, "B")
    _add_book(db_app, "A")

    rv = client.get("/catalogue?sort=nonsense")

    assert rv.status_code == 200
    assert _titles(rv.get_data(as_text=True)) == ["A", "B"]


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("dune", ["Dune"]),  # title, ignoring case
        ("HERBERT", ["Dune"]),  # author's surname, ignoring case
        ("frank", ["Dune"]),  # author's name
        ("Frank Herbert", ["Dune"]),  # author's name and surname
        ("leckie", ["Ancillary Justice"]),  # second author
        ("978-0-441", ["Dune"]),  # ISBN, hyphens ignored
        ("0441172717", ["Dune"]),  # ISBN-10 of the stored ISBN-13
        ("9780441172", ["Dune"]),  # first 10 digits of the ISBN-13, as typed
        ("  Justice ", ["Ancillary Justice"]),  # spaces around ignored
        ("nothing like this", []),
    ],
)
def test_search_matches_title_author_or_isbn(db_app, client, search, expected):
    _add_book(db_app, "Dune", ("Frank Herbert",), isbn="9780441172719")
    _add_book(db_app, "Ancillary Justice", ("Someone", "Ann Leckie"))

    html = client.get("/catalogue", query_string={"q": search}).get_data(as_text=True)

    assert _titles(html) == expected


@pytest.mark.firebird
def test_search_finds_text_inside_words(db_app, client):
    """Firebird: the title or an author's name contains the text, as typed."""
    _add_book(db_app, "Dune", ("Frank Herbert",))

    html = client.get("/catalogue", query_string={"q": "une"}).get_data(as_text=True)

    assert _titles(html) == ["Dune"]


@pytest.mark.postgresql
@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("herbert dune", ["Dune"]),  # words of the title and authors, any order
        ("dun herb", ["Dune"]),  # starts of words
        ("runs", ["The Running Man"]),  # stemmed: run
        ("the", ["Dune", "The Running Man"]),  # only a stop word: every book
        ("une", []),  # not inside a word
        ("dune king", []),  # every word must match
    ],
)
def test_search_matches_words(db_app, client, search, expected):
    """PostgreSQL: a full-text search of the title and authors, stemmed."""
    _add_book(db_app, "Dune", ("Frank Herbert",))
    _add_book(db_app, "The Running Man", ("Stephen King",))

    html = client.get("/catalogue", query_string={"q": search}).get_data(as_text=True)

    assert _titles(html) == expected


@pytest.mark.postgresql
@pytest.mark.parametrize("list_page", [list_books, list_collection])
def test_search_text_is_not_parsed_for_every_book(db_app, user, list_page):
    """PostgreSQL: the search's query is made once, however many the books."""
    for n in range(10):
        _add_book(db_app, f"Book {n}", ("Frank Herbert",))

    with db_app.app_context():
        session = get_session()
        with raw(session).cursor() as cur:
            cur.execute(
                "INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID) "
                "SELECT u.COLLECTION_ID, b.ID FROM USERS u CROSS JOIN BOOKS b"
            )
            session.commit()
            cur.execute("SET LOCAL track_functions = 'all'")
            page = list_page(session, user.id, "herbert")
            cur.execute(
                "SELECT COALESCE(SUM(calls), 0) FROM pg_stat_xact_user_functions "
                "WHERE funcname = 'search_query'"
            )
            row = cur.fetchone()

    assert page.total == 10
    assert row is not None
    assert row[0] == 1


def test_search_by_isbn_13_start_that_is_also_a_valid_isbn_10(db_app, client):
    # 9780441174 is a valid ISBN-10 too: the book is still found as typed.
    _add_book(db_app, "Dune Messiah", isbn="9780441174706")

    html = client.get("/catalogue", query_string={"q": "9780441174"}).get_data(
        as_text=True
    )

    assert _titles(html) == ["Dune Messiah"]


def test_search_without_matches_says_so(db_app, client):
    _add_book(db_app, "Dune")

    html = client.get("/catalogue?q=zzz").get_data(as_text=True)

    assert "No books match" in html
    assert "zzz" in html


def test_very_long_search_is_not_an_error(db_app, client):
    _add_book(db_app, "Dune")

    rv = client.get("/catalogue", query_string={"q": "x" * 1000})

    assert rv.status_code == 200
    assert _titles(rv.get_data(as_text=True)) == []


def test_books_shown_in_pages(db_app, client):
    for n in range(PAGE_SIZE + 2):
        _add_book(db_app, f"Book {n:03}")

    first = client.get("/catalogue").get_data(as_text=True)
    second = client.get("/catalogue?page=2").get_data(as_text=True)

    assert len(_titles(first)) == PAGE_SIZE
    assert _titles(second) == [f"Book {PAGE_SIZE:03}", f"Book {PAGE_SIZE + 1:03}"]
    assert "Page 1 of 2" in first
    assert "page=2" in first
    assert f"{PAGE_SIZE + 2} books" in first


def test_page_links_keep_search_and_sort(db_app, client):
    for n in range(PAGE_SIZE + 1):
        _add_book(db_app, f"Book {n:03}")

    html = client.get("/catalogue?q=book&sort=added").get_data(as_text=True)

    links = re.findall(r'href="(/catalogue\?[^"]*page=2[^"]*)"', html)
    assert links
    assert "q=book" in links[0]
    assert "sort=added" in links[0]


def test_ten_books_a_page_by_default():
    assert PAGE_SIZE == 10
    assert PAGE_SIZES == (10, 50, 100)


@pytest.mark.parametrize(
    ("size", "shown"),
    [(None, 10), ("50", 11), ("100", 11), ("7", 10), ("abc", 10)],
    ids=["default", "50", "100", "not-offered", "not-a-number"],
)
def test_page_size_is_one_of_those_offered(db_app, client, size, shown):
    for n in range(11):
        _add_book(db_app, f"Book {n:03}")

    query = {"size": size} if size else {}
    html = client.get("/catalogue", query_string=query).get_data(as_text=True)

    assert len(_titles(html)) == shown


@pytest.mark.parametrize(("size", "selected"), [(None, "10"), ("100", "100")])
def test_search_form_offers_the_page_sizes(db_app, client, size, selected):
    query = {"size": size} if size else {}
    html = client.get("/catalogue", query_string=query).get_data(as_text=True)

    select = re.search(
        r'<select id="book-search-size" name="size">(.*?)</select>', html, re.DOTALL
    )
    assert select is not None
    assert re.findall(r'<option value="(\d+)"', select.group(1)) == ["10", "50", "100"]
    assert re.findall(r'<option value="(\d+)" selected', select.group(1)) == [selected]


def test_links_and_forms_keep_the_page_size(db_app, client):
    for n in range(51):
        _add_book(db_app, f"Book {n:03}")

    html = client.get("/catalogue?size=50").get_data(as_text=True)

    page_links = re.findall(r'href="(/catalogue\?[^"]*page=2[^"]*)"', html)
    book_link = re.search(r'<a class="book-title" href="([^"]*)"', html)
    assert page_links and "size=50" in page_links[0]
    assert book_link is not None and "size=50" in book_link.group(1)
    assert '<input type="hidden" name="size" value="50">' in html


def test_default_page_size_is_left_out_of_links(db_app, client):
    for n in range(11):
        _add_book(db_app, f"Book {n:03}")

    html = client.get("/catalogue").get_data(as_text=True)

    assert 'href="/catalogue?page=2"' in html


@pytest.mark.parametrize("page", ["0", "-3", "abc", "99"])
def test_page_out_of_range_shows_nearest_page(db_app, client, page):
    _add_book(db_app, "Dune")

    rv = client.get(f"/catalogue?page={page}")

    assert rv.status_code == 200
    assert _titles(rv.get_data(as_text=True)) == ["Dune"]


@pytest.mark.parametrize("page", [str(2**31), str(2**63), "9" * 20])
def test_huge_page_number_shows_the_last_page(db_app, client, page):
    for n in range(11):
        _add_book(db_app, f"Book {n:03}")

    rv = client.get(f"/catalogue?page={page}")

    assert rv.status_code == 200
    assert _titles(rv.get_data(as_text=True)) == ["Book 010"]


def test_htmx_request_returns_only_the_list(db_app, client):
    _add_book(db_app, "Dune")

    html = client.get("/catalogue?q=dune", headers=HTMX).get_data(as_text=True)

    assert "<html" not in html
    assert 'id="book-search-q"' not in html  # the search box
    assert _titles(html) == ["Dune"]


def test_htmx_history_restore_returns_full_page(db_app, client):
    rv = client.get(
        "/catalogue?q=dune", headers={**HTMX, "HX-History-Restore-Request": "true"}
    )

    assert "<html" in rv.get_data(as_text=True)


def test_list_books_returns_total_and_pages(db_app, user):
    for n in range(3):
        _add_book(db_app, f"Book {n}")

    with db_app.app_context():
        page = list_books(get_session(), user.id, "", Sort.TITLE, 2, page_size=2)

    assert [book.title for book in page.books] == ["Book 2"]
    assert page.total == 3
    assert page.page == 2
    assert page.pages == 2


def test_list_books_out_of_range_gives_the_last_page_with_its_total(db_app, user):
    for n in range(3):
        _add_book(db_app, f"Book {n}")

    with db_app.app_context():
        page = list_books(get_session(), user.id, "book", Sort.ADDED, 7, page_size=2)

    assert (len(page.books), page.total, page.page) == (1, 3, 2)


@pytest.fixture
def statements() -> Iterator[list[str]]:
    """The SQL run during the test, lower case."""
    run: list[str] = []

    def record(
        conn: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        run.append(statement.lower())

    event.listen(Engine, "before_cursor_execute", record)
    yield run
    event.remove(Engine, "before_cursor_execute", record)


@pytest.mark.parametrize("list_page", [list_books, list_collection])
@pytest.mark.parametrize("sort", Sort)
def test_list_without_a_search_does_not_run_the_search_condition(
    db_app, user, statements, list_page, sort
):
    for n in range(4):
        _add_book(db_app, f"Book {n}")

    with db_app.app_context():
        session = get_session()
        with raw(session).cursor() as cur:
            cur.execute(
                "INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID) "
                "SELECT u.COLLECTION_ID, b.ID FROM USERS u CROSS JOIN BOOKS b "
                "WHERE b.TITLE <> 'Book 3'"
            )
        session.commit()
        page = list_page(session, user.id, " ", sort, 2, page_size=2)
        past = list_page(session, user.id, "", sort, 7, page_size=2)

    total = 4 if list_page is list_books else 3
    assert (len(page.books), page.total, page.page) == (total - 2, total, 2)
    assert (len(past.books), past.total, past.page) == (total - 2, total, 2)
    assert not [
        sql for sql in statements if re.search("book_matches|matching_books", sql)
    ]
