"""What 1.8.0 replaced: COLLECTION_BOOKS emptied, PostgreSQL's BOOK_MATCHES dropped.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-24

Applied by init_db (bookshelf/db/schema/), one change at a time: each
SchemaChange commits on its own and is skipped when already made, so
upgrade and downgrade can both run again after failing halfway. downgrade
must undo upgrade from wherever it stopped. Never change a released revision.

Revision 0008 replaced COLLECTION_BOOKS, and kept it for the release before
1.8.0. 1.8.0 only deletes from it (delete_book), so here:

- TRG_COLLECTION_BOOKS goes first: it would copy the deletion of the rows to
  the new tables, emptying every collection.
- The rows go, so none keeps its book from being deleted. The table stays
  until a later revision, once 1.8.0 is not the previous release any more.
- USERS.COLLECTION_ID becomes NOT NULL: TRG_USERS_COLLECTION, which stays,
  fills it. A user without a collection should not exist, but would make this
  fail: they are given one first, as in 0008.

On PostgreSQL, BOOK_MATCHES goes too: 1.8.0 searches with MATCHING_BOOKS
there. Firebird still uses its own.

Only the NOT NULL is undone on downgrade: 1.8.0 works without the rest.
"""

from alembic import op
from sqlalchemy import Connection, text

from bookshelf.config import DatabaseBackend
from bookshelf.db import backend_of
from bookshelf.db.catalog import column_nullable, function_exists, trigger_exists
from bookshelf.db.changes import SchemaChange

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def _until_none(query: str, sql: str) -> SchemaChange:
    """Change rows while the query finds any; not undone."""

    def none_left(conn: Connection) -> bool:
        return conn.execute(text(query)).first() is None

    return SchemaChange(none_left, sql, None)


DROP_TRIGGER: dict[DatabaseBackend, list[SchemaChange]] = {
    DatabaseBackend.FIREBIRD: [
        SchemaChange(
            lambda conn: not trigger_exists(conn, "TRG_COLLECTION_BOOKS"),
            "DROP TRIGGER TRG_COLLECTION_BOOKS",
            None,
        ),
    ],
    # And the function it runs, which has its name.
    DatabaseBackend.POSTGRESQL: [
        SchemaChange(
            lambda conn: not trigger_exists(conn, "TRG_COLLECTION_BOOKS"),
            "DROP TRIGGER TRG_COLLECTION_BOOKS ON COLLECTION_BOOKS",
            None,
        ),
        SchemaChange(
            lambda conn: not function_exists(conn, "TRG_COLLECTION_BOOKS"),
            "DROP FUNCTION TRG_COLLECTION_BOOKS ()",
            None,
        ),
    ],
}

DROP_BOOK_MATCHES = SchemaChange(
    lambda conn: not function_exists(conn, "BOOK_MATCHES"),
    "DROP FUNCTION BOOK_MATCHES",
    None,
)

_WITHOUT_COLLECTION = (
    "SELECT u.ID FROM USERS u WHERE u.COLLECTION_ID IS NULL "
    "AND NOT EXISTS (SELECT 1 FROM COLLECTIONS c WHERE c.ID = u.ID)"
)

ROWS: list[SchemaChange] = [
    _until_none("SELECT BOOK_ID FROM COLLECTION_BOOKS", "DELETE FROM COLLECTION_BOOKS"),
    _until_none(
        _WITHOUT_COLLECTION, f"INSERT INTO COLLECTIONS (ID) {_WITHOUT_COLLECTION}"
    ),
    _until_none(
        "SELECT ID FROM USERS WHERE COLLECTION_ID IS NULL",
        "UPDATE USERS SET COLLECTION_ID = ID WHERE COLLECTION_ID IS NULL",
    ),
]

NOT_NULL = SchemaChange(
    lambda conn: not column_nullable(conn, "USERS", "COLLECTION_ID"),
    "ALTER TABLE USERS ALTER COLLECTION_ID SET NOT NULL",
    "ALTER TABLE USERS ALTER COLLECTION_ID DROP NOT NULL",
)


def changes(backend: DatabaseBackend) -> list[SchemaChange]:
    functions = [DROP_BOOK_MATCHES] if backend is DatabaseBackend.POSTGRESQL else []
    return [*DROP_TRIGGER[backend], *ROWS, NOT_NULL, *functions]


def upgrade() -> None:
    conn = op.get_bind()
    for change in changes(backend_of(conn)):
        change.apply(conn)


def downgrade() -> None:
    conn = op.get_bind()
    for change in reversed(changes(backend_of(conn))):
        change.undo(conn)
