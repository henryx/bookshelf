"""COLLECTION_BOOKS dropped: 1.8.0 replaced it, 1.9.0 no longer uses it.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-24

Applied by init_db (bookshelf/db/schema/), one change at a time: each
SchemaChange commits on its own and is skipped when already made, so
upgrade and downgrade can both run again after failing halfway. downgrade
must undo upgrade from wherever it stopped. Never change a released revision.

Revision 0009 emptied the table, so no data goes with it. It is not made
again on downgrade: the previous release works without it.
"""

from alembic import op

from bookshelf.db.catalog import table_exists
from bookshelf.db.changes import SchemaChange

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

CHANGES: list[SchemaChange] = [
    SchemaChange(
        lambda conn: not table_exists(conn, "COLLECTION_BOOKS"),
        "DROP TABLE COLLECTION_BOOKS",
        None,
    ),
]


def upgrade() -> None:
    for change in CHANGES:
        change.apply(op.get_bind())


def downgrade() -> None:
    for change in reversed(CHANGES):
        change.undo(op.get_bind())
