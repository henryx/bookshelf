"""Exporting the current user's collection to CSV, and importing a CSV into it."""

import csv
import io
from itertools import count
from typing import cast

import pytest
from flask import Flask
from flask.testing import FlaskClient
from raw_db import raw

from bookshelf import create_app
from bookshelf.db import get_session
from bookshelf.models.books import (
    Author,
    NewBook,
    add_book,
    find_book_details,
    list_collection,
    set_read,
    set_score,
)
from bookshelf.models.collection_csv import (
    CsvFileError,
    export_collection,
    import_collection,
)
from bookshelf.models.users import User, create_user

HTMX = {"HX-Request": "true"}
HEADER = (
    "title,authors,isbn,publisher,year,series,volume,plot,categories,copies,read,"
    "score\n"
)


@pytest.fixture
def client(db_client: FlaskClient, user: User, password: str) -> FlaskClient:
    rv = db_client.post("/login", data={"email": user.email, "password": password})
    assert rv.status_code == 302
    return db_client


@pytest.fixture
def other(db_app: Flask, password: str) -> User:
    with db_app.app_context():
        return create_user(get_session(), "other@example.com", password)


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text.removeprefix("﻿"))))


def _collection(app: Flask, user: User) -> list[tuple[str, int | None, bool]]:
    with app.app_context():
        books = list_collection(get_session(), user.id).books
    return [(b.title, b.copies, b.read) for b in books]


def _catalogue_size(app: Flask) -> int:
    with app.app_context(), raw(get_session()).cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM BOOKS")
        (count,) = cur.fetchone() or (0,)
        return cast(int, count)


def _import(app: Flask, user: User, text: str):
    with app.app_context():
        return import_collection(get_session(), user.id, text)


@pytest.fixture
def ticking(monkeypatch: pytest.MonkeyPatch) -> None:
    """A clock for the import on which a second passes at every look."""
    monkeypatch.setattr(
        "bookshelf.models.collection_csv.importing.monotonic", count().__next__
    )


# Export


def test_export_writes_every_field_of_the_users_books(db_app, user, other):
    with db_app.app_context():
        session = get_session()
        book_id = add_book(
            session,
            user.id,
            NewBook(
                "Good Omens",
                (Author("Terry", "Pratchett"), Author("", "Gaiman")),
                isbn="9780552137034",
                publisher="Corgi",
                publication_year=1991,
                series="Standalone",
                volume="1",
                plot="The end of the world,\non a Saturday.",
                categories=("fantasy", "humour"),
            ),
            copies=2,
        )
        set_read(session, user.id, book_id, read=True)
        set_score(session, user.id, book_id, 4)
        add_book(session, other.id, NewBook("Emma"))
        text = export_collection(session, user.id)

    assert text.startswith("﻿")
    assert _rows(text) == [
        {
            "title": "Good Omens",
            "authors": "Terry Pratchett, Gaiman",
            "isbn": "9780552137034",
            "publisher": "Corgi",
            "year": "1991",
            "series": "Standalone",
            "volume": "1",
            "plot": "The end of the world,\non a Saturday.",
            "categories": "fantasy, humour",
            "copies": "2",
            "read": "yes",
            "score": "4",
        }
    ]


def test_export_of_an_empty_collection_has_only_the_header(db_app, user):
    with db_app.app_context():
        text = export_collection(get_session(), user.id)

    assert text == "﻿" + HEADER.replace("\n", "\r\n")


def test_export_neutralises_spreadsheet_formulas(db_app, user):
    with db_app.app_context():
        add_book(get_session(), user.id, NewBook("=HYPERLINK(1)", plot="+cmd"))
        text = export_collection(get_session(), user.id)

    row = _rows(text)[0]
    assert (row["title"], row["plot"]) == ("'=HYPERLINK(1)", "'+cmd")


def test_export_then_import_round_trips(db_app, user, other):
    with db_app.app_context():
        session = get_session()
        add_book(session, user.id, NewBook("=Sum", (Author("Frank", "Herbert"),)))
        add_book(session, user.id, NewBook("Dune", isbn="9780441013593"), copies=3)
        text = export_collection(session, user.id)

    report = _import(db_app, other, text)

    assert (report.added, report.created, report.skipped, report.errors) == (
        2,
        0,
        0,
        [],
    )
    assert _collection(db_app, other) == [("=Sum", 1, False), ("Dune", 3, False)]


def test_export_leaves_the_score_of_an_unscored_book_blank(db_app, user):
    with db_app.app_context():
        add_book(get_session(), user.id, NewBook("Emma"))
        text = export_collection(get_session(), user.id)

    assert _rows(text)[0]["score"] == ""


# Import


def test_import_reads_the_scores(db_app, user, other):
    with db_app.app_context():
        add_book(get_session(), other.id, NewBook("Dune", isbn="9780441013593"))

    report = _import(
        db_app, user, "title,isbn,score\nDune,9780441013593,5\nEmma,,2\nUlysses,,\n"
    )

    assert (report.added, report.errors) == (3, [])
    with db_app.app_context():
        books = list_collection(get_session(), user.id).books
    assert {b.title: b.score for b in books} == {"Dune": 5, "Emma": 2, "Ulysses": None}


@pytest.mark.parametrize("score", ["0", "6", "4.5", "good"])
def test_import_refuses_a_score_out_of_range(db_app, user, score):
    report = _import(db_app, user, f"title,score\nDune,{score}\n")

    assert report.errors == ["Row 2: the score must be a whole number from 1 to 5."]


def test_import_creates_books_missing_from_the_catalogue(db_app, user):
    text = HEADER + (
        'Good Omens,"Terry Pratchett, Neil Gaiman",0-552-13703-0,Corgi,1991,'
        ',,A plot,"fantasy, humour",2,yes\n'
    )

    report = _import(db_app, user, text)

    assert (report.added, report.created, report.errors) == (1, 1, [])
    assert _collection(db_app, user) == [("Good Omens", 2, True)]
    with db_app.app_context():
        session = get_session()
        book_id = list_collection(session, user.id).books[0].id
        details = find_book_details(session, book_id)
    assert details is not None
    assert details.authors == (Author("Terry", "Pratchett"), Author("Neil", "Gaiman"))
    assert (details.isbn, details.publisher, details.publication_year) == (
        "9780552137034",
        "Corgi",
        1991,
    )
    assert (details.plot, details.categories) == ("A plot", ("fantasy", "humour"))


def test_import_matches_a_catalogue_book_by_isbn(db_app, user, other):
    with db_app.app_context():
        add_book(get_session(), other.id, NewBook("Dune", isbn="9780441013593"))

    report = _import(db_app, user, "title,isbn,copies\nAnother title,9780441013593,2\n")

    assert (report.added, report.created) == (1, 0)
    assert _collection(db_app, user) == [("Dune", 2, False)]
    assert _catalogue_size(db_app) == 1


def test_import_without_isbn_matches_title_and_authors_ignoring_case(
    db_app, user, other
):
    with db_app.app_context():
        session = get_session()
        add_book(session, other.id, NewBook("Dune", (Author("Frank", "Herbert"),)))
        add_book(session, other.id, NewBook("Emma", (Author("Jane", "Austen"),)))

    report = _import(
        db_app, user, "title,authors\nDUNE,frank  HERBERT\nEmma,Emily Brontë\n"
    )

    assert (report.added, report.created) == (2, 1)
    assert _catalogue_size(db_app) == 3
    assert sorted(_collection(db_app, user)) == [
        ("Dune", 1, False),
        ("Emma", 1, False),
    ]


def test_import_skips_books_already_in_the_collection(db_app, user):
    with db_app.app_context():
        add_book(
            get_session(), user.id, NewBook("Dune", isbn="9780441013593"), copies=4
        )

    report = _import(
        db_app, user, "title,isbn,copies,read\nDune,9780441013593,1,yes\nDune,,,\n"
    )

    assert (report.added, report.skipped) == (0, 2)
    assert _collection(db_app, user) == [("Dune", 4, False)]


def test_import_adds_a_book_repeated_in_the_file_once(db_app, user):
    report = _import(db_app, user, 'title,authors\nDune,Herbert\ndune,"herbert"\n')

    assert (report.created, report.skipped) == (1, 1)
    assert _catalogue_size(db_app) == 1


def test_import_reports_bad_rows_and_imports_the_rest(db_app, user):
    text = HEADER + (
        ",Herbert,,,,,,,,,\n"
        ",,,,,,,,,,\n"
        "Dune,,123,,,,,,,,\n"
        "Emma,,,,year,,,,,,\n"
        "Emma,,,,,,,,,0,\n"
        "Emma,,,,,,,,,,maybe\n"
        f"Emma,{'x' * 128},,,,,,,,,\n"
        "Persuasion,,,,,,,,,,no\n"
    )

    report = _import(db_app, user, text)

    assert report.added == 1
    assert report.errors == [
        "Row 2: the title is required.",
        "Row 4: not a valid ISBN (123).",
        "Row 5: the year must be a whole number from 1 to 9999, or a date with it.",
        "Row 6: copies must be a whole number from 1 to 999.",
        "Row 7: read must be yes or no.",
        "Row 8: author names cannot be longer than 127 characters.",
    ]
    assert _collection(db_app, user) == [("Persuasion", 1, False)]


@pytest.mark.parametrize(
    ("column", "value", "error"),
    [
        ("copies", "²", "copies must be a whole number from 1 to 999."),
        ("score", "²", "the score must be a whole number from 1 to 5."),
        (
            "year",
            "²",
            "the year must be a whole number from 1 to 9999, or a date with it.",
        ),
        # More digits than Python converts (sys.set_int_max_str_digits).
        (
            "year",
            "1" * 5000,
            "the year must be a whole number from 1 to 9999, or a date with it.",
        ),
    ],
    ids=["copies", "score", "year", "too many digits"],
)
def test_import_reports_digits_that_are_no_number(db_app, user, column, value, error):
    text = f"title,{column}\nDune,\nEmma,{value}\nPersuasion,\n"

    report = _import(db_app, user, text)

    assert report.errors == [f"Row 3: {error}"]
    assert _collection(db_app, user) == [("Dune", 1, False), ("Persuasion", 1, False)]


@pytest.mark.parametrize(
    "column", ["title", "authors", "publisher", "series", "volume", "plot"]
)
def test_import_reports_nul_characters(db_app, user, column):
    row = {"title": "Emma", column: "a\0b"}
    header = ",".join(row)
    blank = "," * (len(row) - 1)
    text = f"{header}\nDune{blank}\n{','.join(row.values())}\nPersuasion{blank}\n"

    report = _import(db_app, user, text)

    assert report.errors == [f"Row 3: the {column} cannot contain NUL characters."]
    assert _collection(db_app, user) == [("Dune", 1, False), ("Persuasion", 1, False)]


def test_import_takes_numbers_with_leading_zeros(db_app, user):
    report = _import(db_app, user, f"title,copies\nDune,{'0' * 5000}2\n")

    assert report.errors == []
    assert _collection(db_app, user) == [("Dune", 2, False)]


def test_import_reports_values_too_long(db_app, user):
    report = _import(db_app, user, f"title,categories\n{'x' * 256},\nDune,{'t' * 65}\n")

    assert report.errors == [
        "Row 2: the title cannot be longer than 255 characters.",
        "Row 3: categories cannot be longer than 64 characters.",
    ]


@pytest.mark.parametrize(
    "isbn",
    [
        "9788861924314.0",
        "9788861924314,00",
        "'9788861924314",
        "9788861924314\u200b",
        "\ufeff978-88-6192-431-4",
        "\u00a09788861924314\u00a0",
    ],
)
def test_import_tolerates_isbns_mangled_by_spreadsheets(db_app, user, isbn):
    report = _import(db_app, user, f'title,isbn\nDune,"{isbn}"\n')

    assert report.errors == []
    with db_app.app_context():
        session = get_session()
        book_id = list_collection(session, user.id).books[0].id
        details = find_book_details(session, book_id)
    assert details is not None
    assert details.isbn == "9788861924314"


@pytest.mark.parametrize("isbn", ["9.78886E+12", "9,78886192431E+12", "9.78886e12"])
def test_import_explains_isbns_in_scientific_notation(db_app, user, isbn):
    report = _import(db_app, user, f'title,isbn\nDune,"{isbn}"\n')

    message = (
        f"Row 2: the ISBN became a number in a spreadsheet ({isbn}), which lost its "
        "digits: format the column as text and enter the ISBN again."
    )
    assert report.errors == [message]


@pytest.mark.parametrize("isbn", ["9788861924315.0", "978886192431.5"])
def test_import_still_refuses_wrong_isbns(db_app, user, isbn):
    report = _import(db_app, user, f'title,isbn\nDune,"{isbn}"\n')

    assert report.errors == [f"Row 2: not a valid ISBN ({isbn})."]


@pytest.mark.parametrize(
    "year",
    ["1991", "1991-05-12", "12/05/1991", "May 12, 1991", "1991-05-12T10:30:00"],
)
def test_import_takes_the_year_of_a_date(db_app, user, year):
    report = _import(db_app, user, f'title,year\nDune,"{year}"\n')

    assert report.errors == []
    with db_app.app_context():
        assert list_collection(get_session(), user.id).books[0].publication_year == 1991


@pytest.mark.parametrize("year", ["12/05/91", "1991-2001", "0000-01-01", "soon"])
def test_import_refuses_a_year_it_cannot_tell(db_app, user, year):
    report = _import(db_app, user, f'title,year\nDune,"{year}"\n')

    assert report.errors == [
        "Row 2: the year must be a whole number from 1 to 9999, or a date with it."
    ]


def test_import_takes_the_last_word_as_the_surname(db_app, user):
    _import(
        db_app, user, 'title,authors\nThe Dispossessed,"Ursula K. Le Guin, Homer"\n'
    )

    with db_app.app_context():
        session = get_session()
        book_id = list_collection(session, user.id).books[0].id
        details = find_book_details(session, book_id)
    assert details is not None
    assert details.authors == (Author("Ursula K. Le", "Guin"), Author("", "Homer"))


def test_import_matches_multi_word_surnames_by_full_name(db_app, user, other):
    with db_app.app_context():
        add_book(
            get_session(),
            other.id,
            NewBook("Earthsea", (Author("Ursula K.", "Le Guin"),)),
        )
        text = export_collection(get_session(), other.id)

    report = _import(db_app, user, text)

    assert (report.added, report.created) == (1, 0)
    assert _catalogue_size(db_app) == 1


def test_import_strips_the_formula_guard(db_app, user):
    report = _import(db_app, user, "title\n'=Sum\n'Tis\n")

    assert report.created == 2
    assert sorted(_collection(db_app, user)) == [("'Tis", 1, False), ("=Sum", 1, False)]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "The file is empty."),
        ("authors\nHerbert\n", "The file has no title column."),
        ("title,title\nDune,Dune\n", "Column title is repeated."),
        # A field longer than the csv module's limit (131072 characters).
        (f"title\n{'x' * 200_000}\n", "The file is not valid CSV: "),
    ],
)
def test_import_refuses_a_file_it_cannot_read(db_app, user, text, message):
    with pytest.raises(CsvFileError, match=message):
        _import(db_app, user, text)


def test_import_ignores_unknown_columns(db_app, user):
    report = _import(db_app, user, "Title,Colour,copies,,colour\nDune,red,2,x,blue\n")

    assert (report.created, report.errors) == (1, [])
    assert report.ignored_columns == ["Colour", "colour"]
    assert _collection(db_app, user) == [("Dune", 2, False)]


def test_import_refuses_too_many_rows(db_app, user, monkeypatch):
    monkeypatch.setattr("bookshelf.models.collection_csv.importing.MAX_ROWS", 2)

    with pytest.raises(CsvFileError, match="more than 2 books"):
        _import(db_app, user, "title\nA\nB\nC\n")

    assert _collection(db_app, user) == []


def test_import_stops_in_time_and_goes_on_when_repeated(db_app, user, ticking):
    text = "title\nA\nB\nC\nD\nE\n"

    with db_app.app_context():
        session = get_session()
        first = import_collection(session, user.id, text, seconds=3)
        second = import_collection(session, user.id, text, seconds=6)

    assert (first.added, first.skipped, first.remaining) == (3, 0, 2)
    assert (second.added, second.skipped, second.remaining) == (2, 3, 0)
    assert [title for title, *_ in _collection(db_app, user)] == list("ABCDE")


def test_import_adds_a_book_at_least(db_app, user, ticking):
    """However slow the server, importing again goes further."""
    text = "title\nA\nB\nC\n"

    with db_app.app_context():
        session = get_session()
        reports = [
            import_collection(session, user.id, text, seconds=0) for _ in range(3)
        ]

    assert [(r.added, r.skipped, r.remaining) for r in reports] == [
        (1, 0, 2),
        (1, 1, 1),
        (1, 2, 0),
    ]


def test_import_limit_is_per_file(db_app, user, monkeypatch):
    """A user may import several files, each at the limit."""
    monkeypatch.setattr("bookshelf.models.collection_csv.importing.MAX_ROWS", 2)

    first = _import(db_app, user, "title\nA\nB\n")
    second = _import(db_app, user, "title\nC\nD\n")

    assert (first.created, second.created) == (2, 2)
    assert [title for title, _, _ in _collection(db_app, user)] == ["A", "B", "C", "D"]


# Routes


def test_export_route_downloads_the_csv(client, db_app, user):
    with db_app.app_context():
        add_book(get_session(), user.id, NewBook("Dune"))

    rv = client.get("/account/export")

    assert rv.status_code == 200
    assert rv.mimetype == "text/csv"
    assert rv.headers["Content-Disposition"].startswith(
        'attachment; filename="bookshelf-collection-'
    )
    assert [r["title"] for r in _rows(rv.get_data(as_text=True))] == ["Dune"]


def test_export_needs_login(db_client):
    rv = db_client.get("/account/export")

    assert rv.status_code == 302
    assert "/login" in rv.headers["Location"]


def _upload(client: FlaskClient, text: str | bytes, headers=None, name="books.csv"):
    data = text.encode() if isinstance(text, str) else text
    return client.post(
        "/account/import",
        data={"file": (io.BytesIO(data), name)},
        headers=headers or {},
        content_type="multipart/form-data",
    )


def test_import_route_with_htmx_shows_the_report(client, db_app, user):
    rv = _upload(client, "title,copies\nDune,2\n,3\n", headers=HTMX)

    assert rv.status_code == 200
    html = rv.get_data(as_text=True)
    assert "<html" not in html
    assert "1 book added to your collection (1 new to the catalogue)." in html
    assert "Row 3: the title is required." in html
    assert 'id="collection-csv"' in html
    assert _collection(db_app, user) == [("Dune", 2, False)]


def test_import_route_without_javascript_shows_the_account_page(client, db_app, user):
    rv = _upload(client, "title\nDune\n")

    assert rv.status_code == 200
    html = rv.get_data(as_text=True)
    assert "<html" in html
    assert 'id="account-form"' in html
    assert "1 book added to your collection (1 new to the catalogue)." in html


def test_import_route_says_what_is_left(client, db_app, user, ticking):
    db_app.config["IMPORT_SECONDS"] = 2

    rv = _upload(client, "title\nA\nB\nC\nD\nE\n", headers=HTMX)

    assert (
        "2 books added to your collection (2 new to the catalogue). "
        "3 rows are left, as the import was taking too long: "
        "import the same file again to go on." in rv.get_data(as_text=True)
    )


def test_import_stops_well_within_the_worker_timeout(monkeypatch):
    monkeypatch.setenv("APP_TIMEOUT", "50")

    assert create_app().config["IMPORT_SECONDS"] == 25


def test_import_route_names_the_ignored_columns(client):
    rv = _upload(client, "title,colour,shelf\nDune,red,3\n", headers=HTMX)

    assert (
        "1 book added to your collection (1 new to the catalogue). "
        "Ignored 2 columns: colour, shelf." in rv.get_data(as_text=True)
    )


def test_import_route_reports_skipped_books(client, db_app, user):
    with db_app.app_context():
        add_book(get_session(), user.id, NewBook("Dune"))

    rv = _upload(client, "title\nDune\n", headers=HTMX)

    assert "No books added; 1 already in your collection, skipped." in rv.get_data(
        as_text=True
    )


@pytest.mark.parametrize(
    ("data", "name", "message"),
    [
        (b"authors\nHerbert\n", "books.csv", "The file has no title column."),
        (b"title\n\xff\xfe\n", "books.csv", "The file is not UTF-8 text."),
        (b"title\nDune\n", "books.txt", "Choose a .csv file."),
    ],
)
def test_import_route_refuses_bad_files(client, db_app, user, data, name, message):
    rv = _upload(client, data, headers=HTMX, name=name)

    assert rv.status_code == 200
    assert message in rv.get_data(as_text=True)
    assert _collection(db_app, user) == []


def test_import_route_without_a_file(client):
    rv = client.post("/account/import", data={}, headers=HTMX)

    assert "Choose a CSV file to import." in rv.get_data(as_text=True)


def test_import_route_refuses_files_too_large(client, app):
    app.config["MAX_CONTENT_LENGTH"] = 100

    rv = _upload(client, "title\n" + "Dune\n" * 100)

    assert rv.status_code == 413


def test_account_page_offers_import_and_export(client):
    html = client.get("/account").get_data(as_text=True)

    assert 'href="/account/export"' in html
    assert 'action="/account/import"' in html
    assert 'enctype="multipart/form-data"' in html


def test_collection_page_has_no_import_or_export(client):
    html = client.get("/").get_data(as_text=True)

    assert "/account/export" not in html
    assert "/account/import" not in html


def test_import_does_not_touch_other_users(db_app, user, other):
    with db_app.app_context():
        add_book(get_session(), other.id, NewBook("Dune"), copies=5)

    _import(db_app, user, "title,copies\nDune,1\n")

    assert _collection(db_app, other) == [("Dune", 5, False)]
