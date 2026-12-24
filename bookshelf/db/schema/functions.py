"""
The PSQL functions, created or replaced on every init_db after the revisions:
their bodies can change without a revision.
"""

from sqlalchemy import Connection

from bookshelf.config import DatabaseBackend
from bookshelf.db import backend_of

__all__ = ["FUNCTIONS", "create_functions"]

FIREBIRD_FUNCTIONS: dict[str, str] = {
    # The book lists' search: the title, an ISBN text or any author's
    # "name surname" contains the text, ignoring case (CONTAINING always does).
    # ISBNs are searched for two texts: see isbn_searches in models/books/isbn.py.
    # CONTAINING '' is true, so an empty search matches every book. NULL
    # (no ISBN, no author) counts as no match. With AUTHOR_FILTER, only that
    # author's books match.
    "BOOK_MATCHES": """
        CREATE OR ALTER FUNCTION BOOK_MATCHES (
            BOOK_ID TYPE OF COLUMN BOOKS.ID,
            BOOK_TITLE TYPE OF COLUMN BOOKS.TITLE,
            BOOK_ISBN TYPE OF COLUMN BOOKS.ISBN,
            SEARCH_TEXT VARCHAR(255),
            ISBN_TEXT VARCHAR(255),
            ISBN_13_TEXT VARCHAR(255),
            AUTHOR_FILTER TYPE OF COLUMN AUTHORS.ID
        ) RETURNS BOOLEAN
        AS
        BEGIN
            RETURN (
                AUTHOR_FILTER IS NULL
                OR EXISTS (
                    SELECT 1 FROM BOOK_AUTHORS fa
                    WHERE fa.BOOK_ID = :BOOK_ID AND fa.AUTHOR_ID = :AUTHOR_FILTER
                )
            ) AND COALESCE(
                BOOK_TITLE CONTAINING SEARCH_TEXT
                OR BOOK_ISBN CONTAINING ISBN_TEXT
                OR BOOK_ISBN CONTAINING ISBN_13_TEXT
                OR EXISTS (
                    SELECT 1 FROM BOOK_AUTHORS ba JOIN AUTHORS a ON a.ID = ba.AUTHOR_ID
                    WHERE ba.BOOK_ID = :BOOK_ID
                      AND (a.NAME || ' ' || a.SURNAME) CONTAINING :SEARCH_TEXT
                ),
                FALSE
            );
        END
    """,
}

POSTGRESQL_FUNCTIONS: dict[str, str] = {
    # The text search configuration init_db recorded (APP_SEARCH_LANGUAGE).
    "SEARCH_CONFIG": r"""
        CREATE OR REPLACE FUNCTION SEARCH_CONFIG ()
        RETURNS REGCONFIG
        LANGUAGE SQL STABLE
        AS $$
            SELECT COALESCE(
                (SELECT "VALUE" FROM SETTINGS WHERE NAME = 'SEARCH_LANGUAGE'),
                'simple'
            )::REGCONFIG
        $$
    """,
    # The query for a search text: each of its words, stemmed, as the start
    # of a word (prefix matching, so "leck" finds "Leckie"), all of them
    # required. NULL when the text has no words but stop words ("the").
    "SEARCH_QUERY": r"""
        CREATE OR REPLACE FUNCTION SEARCH_QUERY (P_TEXT VARCHAR)
        RETURNS TSQUERY
        LANGUAGE SQL STABLE
        AS $$
            SELECT TO_TSQUERY(
                'simple', STRING_AGG(QUOTE_LITERAL(word) || ':*', ' & ')
            )
            FROM UNNEST(TSVECTOR_TO_ARRAY(TO_TSVECTOR(SEARCH_CONFIG(), P_TEXT))) AS word
        $$
    """,
    # Whether a document matches a search text (SEARCH_QUERY); a text with
    # no words (empty, or only stop words) matches every document.
    "SEARCH_MATCHES": r"""
        CREATE OR REPLACE FUNCTION SEARCH_MATCHES (P_DOCUMENT VARCHAR, P_TEXT VARCHAR)
        RETURNS BOOLEAN
        LANGUAGE SQL STABLE
        AS $$
            SELECT COALESCE(
                TO_TSVECTOR(SEARCH_CONFIG(), P_DOCUMENT) @@ SEARCH_QUERY(P_TEXT),
                SEARCH_QUERY(P_TEXT) IS NULL
            )
        $$
    """,
    # The LIKE pattern for "contains this text, as typed": for ISBNs.
    "CONTAINS_PATTERN": r"""
        CREATE OR REPLACE FUNCTION CONTAINS_PATTERN (P_TEXT VARCHAR)
        RETURNS VARCHAR
        LANGUAGE SQL IMMUTABLE
        AS $$
            SELECT '%' || REPLACE(REPLACE(REPLACE(P_TEXT, '\', '\\'), '%', '\%'), '_', '\_') || '%'
        $$
    """,
    # The book lists' search: the books that match, found in one query, so
    # its configuration and query are made once, not for every book, and only
    # the author's books are read as text when there is an author. Each word
    # of the text starts a word of the title or of an author's name and
    # surname, all of them read as one text, after stemming ("running" finds
    # "run"); ISBNs contain their texts, as on Firebird.
    "MATCHING_BOOKS": r"""
        CREATE OR REPLACE FUNCTION MATCHING_BOOKS (
            P_SEARCH_TEXT VARCHAR,
            P_ISBN_TEXT VARCHAR,
            P_ISBN_13_TEXT VARCHAR,
            P_AUTHOR_FILTER UUID
        ) RETURNS TABLE (BOOK_ID UUID)
        LANGUAGE SQL STABLE
        AS $$
            WITH search AS MATERIALIZED (
                SELECT
                    SEARCH_CONFIG() AS config,
                    SEARCH_QUERY(P_SEARCH_TEXT) AS query,
                    CONTAINS_PATTERN(P_ISBN_TEXT) AS isbn,
                    CONTAINS_PATTERN(P_ISBN_13_TEXT) AS isbn_13
            )
            SELECT b.ID
            FROM BOOKS b CROSS JOIN search s
            WHERE (
                P_AUTHOR_FILTER IS NULL
                OR b.ID IN (
                    SELECT fa.BOOK_ID FROM BOOK_AUTHORS fa
                    WHERE fa.AUTHOR_ID = P_AUTHOR_FILTER
                )
            ) AND (
                s.query IS NULL
                OR b.ISBN LIKE s.isbn ESCAPE '\'
                OR b.ISBN LIKE s.isbn_13 ESCAPE '\'
                OR TO_TSVECTOR(
                    s.config,
                    b.TITLE || ' ' || COALESCE((
                        SELECT STRING_AGG(a.NAME || ' ' || a.SURNAME, ' ')
                        FROM BOOK_AUTHORS ba JOIN AUTHORS a ON a.ID = ba.AUTHOR_ID
                        WHERE ba.BOOK_ID = b.ID
                    ), '')
                ) @@ s.query
            )
        $$
    """,
}

# Each backend's, in the order they are created: after those they use.
FUNCTIONS: dict[DatabaseBackend, dict[str, str]] = {
    DatabaseBackend.FIREBIRD: FIREBIRD_FUNCTIONS,
    DatabaseBackend.POSTGRESQL: POSTGRESQL_FUNCTIONS,
}


def create_functions(conn: Connection) -> None:
    backend = backend_of(conn)
    for sql in FUNCTIONS[backend].values():
        # As the driver's own SQL: in text(), PSQL's :VARIABLE references
        # would be taken for bound parameters. psycopg reads % as one, so
        # PostgreSQL's LIKE wildcards are doubled.
        if backend is DatabaseBackend.POSTGRESQL:
            sql = sql.replace("%", "%%")
        conn.exec_driver_sql(sql)
    conn.commit()
