"""PostgreSQL's indexes on the foreign keys no other index starts with.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-17

Applied by init_db (bookshelf/db/schema/), one change at a time: each
SchemaChange commits on its own and is skipped when already made, so
upgrade and downgrade can both run again after failing halfway. downgrade
must undo upgrade from wherever it stopped. Never change a released revision.

Firebird indexes every foreign key itself; PostgreSQL does not, so it scans
the whole table to find a key's rows: one author's books (BOOK_AUTHORS by
AUTHOR_ID, also when deleting the authors no book uses), every user's score
of the catalogue's books and deleting a book (COLLECTION_BOOKS by BOOK_ID),
and deleting a user (LOGIN_FAILURES by ID). The other foreign keys lead a
primary key, which serves them. On Firebird this revision changes nothing.
Indexes only, so the previous release's code works with them.
"""

from alembic import op

from bookshelf.config import DatabaseBackend
from bookshelf.db import backend_of
from bookshelf.db.catalog import index_exists
from bookshelf.db.changes import SchemaChange

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


# PostgreSQL only.
CHANGES: list[SchemaChange] = [
    SchemaChange(
        lambda conn: index_exists(conn, "IDX_BOOK_AUTHORS_AUTHOR"),
        "CREATE INDEX IDX_BOOK_AUTHORS_AUTHOR ON BOOK_AUTHORS (AUTHOR_ID)",
        "DROP INDEX IDX_BOOK_AUTHORS_AUTHOR",
    ),
    SchemaChange(
        lambda conn: index_exists(conn, "IDX_COLLECTION_BOOKS_BOOK"),
        "CREATE INDEX IDX_COLLECTION_BOOKS_BOOK ON COLLECTION_BOOKS (BOOK_ID)",
        "DROP INDEX IDX_COLLECTION_BOOKS_BOOK",
    ),
    SchemaChange(
        lambda conn: index_exists(conn, "IDX_LOGIN_FAILURES_USER"),
        "CREATE INDEX IDX_LOGIN_FAILURES_USER ON LOGIN_FAILURES (ID)",
        "DROP INDEX IDX_LOGIN_FAILURES_USER",
    ),
]


def upgrade() -> None:
    conn = op.get_bind()
    if backend_of(conn) is DatabaseBackend.FIREBIRD:
        return
    for change in CHANGES:
        change.apply(conn)


def downgrade() -> None:
    conn = op.get_bind()
    if backend_of(conn) is DatabaseBackend.FIREBIRD:
        return
    for change in reversed(CHANGES):
        change.undo(conn)
