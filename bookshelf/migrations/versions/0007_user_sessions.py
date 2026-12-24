"""The logins still open: USER_SESSIONS.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-23

Applied by init_db (bookshelf/db/schema/), one change at a time: each
SchemaChange commits on its own and is skipped when already made, so
upgrade and downgrade can both run again after failing halfway. downgrade
must undo upgrade from wherever it stopped. Never change a released revision.

One row per login, named by the browser's cookies and deleted by logging out,
so a copy of the cookies then stops working. CREATED_AT is in UTC, from the
app's clock, as USERS.LAST_LOGIN_AT. A new table only, so the previous
release's code works with it; it never reads it, and its cookies name no row.

Firebird indexes the foreign key itself; PostgreSQL is given an index (see 0006).
"""

from alembic import op

from bookshelf.config import DatabaseBackend
from bookshelf.db import backend_of
from bookshelf.db.catalog import constraint_exists, index_exists, table_exists
from bookshelf.db.changes import SchemaChange

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

CHANGES: list[SchemaChange] = [
    SchemaChange(
        lambda conn: table_exists(conn, "USER_SESSIONS"),
        """
        CREATE TABLE USER_SESSIONS (
            ID UUID NOT NULL,
            USER_ID UUID NOT NULL,
            CREATED_AT TIMESTAMP NOT NULL
        )
        """,
        "DROP TABLE USER_SESSIONS",
    ),
    SchemaChange(
        lambda conn: constraint_exists(conn, "PK_USER_SESSIONS"),
        "ALTER TABLE USER_SESSIONS ADD CONSTRAINT PK_USER_SESSIONS PRIMARY KEY (ID)",
        "ALTER TABLE USER_SESSIONS DROP CONSTRAINT PK_USER_SESSIONS",
    ),
    # Deleting a user ends their sessions.
    SchemaChange(
        lambda conn: constraint_exists(conn, "FK_USER_SESSIONS_USER"),
        "ALTER TABLE USER_SESSIONS ADD CONSTRAINT FK_USER_SESSIONS_USER "
        "FOREIGN KEY (USER_ID) REFERENCES USERS (ID) ON DELETE CASCADE",
        "ALTER TABLE USER_SESSIONS DROP CONSTRAINT FK_USER_SESSIONS_USER",
    ),
]

POSTGRESQL_CHANGES: list[SchemaChange] = [
    SchemaChange(
        lambda conn: index_exists(conn, "IDX_USER_SESSIONS_USER"),
        "CREATE INDEX IDX_USER_SESSIONS_USER ON USER_SESSIONS (USER_ID)",
        "DROP INDEX IDX_USER_SESSIONS_USER",
    ),
]


def _changes() -> list[SchemaChange]:
    if backend_of(op.get_bind()) is DatabaseBackend.POSTGRESQL:
        return CHANGES + POSTGRESQL_CHANGES
    return CHANGES


def upgrade() -> None:
    for change in _changes():
        change.apply(op.get_bind())


def downgrade() -> None:
    for change in reversed(_changes()):
        change.undo(op.get_bind())
