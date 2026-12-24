"""Collections several users can share: COLLECTIONS, COLLECTION_ITEMS, USER_BOOKS.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-24

Applied by init_db (bookshelf/db/schema/), one change at a time: each
SchemaChange commits on its own and is skipped when already made, so
upgrade and downgrade can both run again after failing halfway. downgrade
must undo upgrade from wherever it stopped. Never change a released revision.

A user has one collection (USERS.COLLECTION_ID), which other users may have
too. COLLECTION_ITEMS holds its books and their copies, the same for all of
them; USER_BOOKS whether each user has read a book, and their score. Both are
filled from COLLECTION_BOOKS, each user's collection becoming one of their
own, with the user's ID as its ID (only to fill both tables in plain SQL: it
means nothing after).

The previous release's code goes on writing COLLECTION_BOOKS, so triggers
copy what it writes, until a later revision drops them with that table:

- TRG_USERS_COLLECTION gives a new user a collection (COLLECTION_ID stays
  nullable: a later revision makes it NOT NULL).
- TRG_USERS_COLLECTION_DELETED deletes a collection with its last user.
- TRG_COLLECTION_BOOKS copies each change. An update copies only what it
  changes, and only to rows still there: it brings back no book removed from
  the new tables. A deleted user's rows (their cascade) are not copied: the
  books stay for the collection's other users.

They copy one way only: what is written to the new tables alone does not
reach COLLECTION_BOOKS, so the previous release does not show it.

Each trigger comes before the rows it keeps up to date are filled, so none
written meanwhile is missed. A book removed at the very moment its row is
being copied may stay in the new tables: removing it again is all it takes.

Firebird indexes the foreign keys itself; PostgreSQL is given indexes for
those that lead no primary key (see 0006).
"""

from alembic import op
from sqlalchemy import Connection, text

from bookshelf.config import DatabaseBackend
from bookshelf.db import backend_of
from bookshelf.db.catalog import (
    column_exists,
    constraint_exists,
    function_exists,
    index_exists,
    table_exists,
    trigger_exists,
)
from bookshelf.db.changes import SchemaChange

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _constraint(table: str, name: str, definition: str) -> SchemaChange:
    return SchemaChange(
        lambda conn: constraint_exists(conn, name),
        f"ALTER TABLE {table} ADD CONSTRAINT {name} {definition}",
        f"ALTER TABLE {table} DROP CONSTRAINT {name}",
    )


def _index(table: str, name: str, column: str) -> SchemaChange:
    return SchemaChange(
        lambda conn: index_exists(conn, name),
        f"CREATE INDEX {name} ON {table} ({column})",
        f"DROP INDEX {name}",
    )


def _firebird_trigger(name: str, ddl: str) -> list[SchemaChange]:
    return [
        SchemaChange(
            lambda conn: trigger_exists(conn, name), ddl, f"DROP TRIGGER {name}"
        )
    ]


def _postgresql_trigger(
    name: str, table: str, event: str, body: str
) -> list[SchemaChange]:
    """The trigger and the function it runs, which has its name."""
    return [
        SchemaChange(
            lambda conn: function_exists(conn, name),
            f"CREATE FUNCTION {name} () RETURNS TRIGGER LANGUAGE plpgsql AS $$ {body} $$",
            f"DROP FUNCTION {name} ()",
        ),
        SchemaChange(
            lambda conn: trigger_exists(conn, name),
            f"CREATE TRIGGER {name} {event} ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {name} ()",
            f"DROP TRIGGER {name} ON {table}",
        ),
    ]


def _fill(missing: str, sql: str) -> SchemaChange:
    """Rows to add or change while the query `missing` finds any; undone with their table."""

    def filled(conn: Connection) -> bool:
        return conn.execute(text(missing)).first() is None

    return SchemaChange(filled, sql, None)


TABLES: list[SchemaChange] = [
    SchemaChange(
        lambda conn: table_exists(conn, "COLLECTIONS"),
        """
        CREATE TABLE COLLECTIONS (
            ID UUID NOT NULL,
            CREATED_AT TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL
        )
        """,
        "DROP TABLE COLLECTIONS",
    ),
    _constraint("COLLECTIONS", "PK_COLLECTIONS", "PRIMARY KEY (ID)"),
    SchemaChange(
        lambda conn: column_exists(conn, "USERS", "COLLECTION_ID"),
        "ALTER TABLE USERS ADD COLLECTION_ID UUID",
        "ALTER TABLE USERS DROP COLLECTION_ID",
    ),
    # A collection with users cannot be deleted.
    _constraint(
        "USERS",
        "FK_USERS_COLLECTION",
        "FOREIGN KEY (COLLECTION_ID) REFERENCES COLLECTIONS (ID)",
    ),
    SchemaChange(
        lambda conn: table_exists(conn, "COLLECTION_ITEMS"),
        """
        CREATE TABLE COLLECTION_ITEMS (
            COLLECTION_ID UUID NOT NULL,
            BOOK_ID UUID NOT NULL,
            COPIES SMALLINT DEFAULT 1 NOT NULL
        )
        """,
        "DROP TABLE COLLECTION_ITEMS",
    ),
    _constraint(
        "COLLECTION_ITEMS",
        "PK_COLLECTION_ITEMS",
        "PRIMARY KEY (COLLECTION_ID, BOOK_ID)",
    ),
    _constraint(
        "COLLECTION_ITEMS", "CHK_COLLECTION_ITEMS_COPIES", "CHECK (COPIES >= 1)"
    ),
    _constraint(
        "COLLECTION_ITEMS",
        "FK_COLLECTION_ITEMS_COLLECTION",
        "FOREIGN KEY (COLLECTION_ID) REFERENCES COLLECTIONS (ID) ON DELETE CASCADE",
    ),
    # A book in any collection cannot be deleted.
    _constraint(
        "COLLECTION_ITEMS",
        "FK_COLLECTION_ITEMS_BOOK",
        "FOREIGN KEY (BOOK_ID) REFERENCES BOOKS (ID)",
    ),
    SchemaChange(
        lambda conn: table_exists(conn, "USER_BOOKS"),
        """
        CREATE TABLE USER_BOOKS (
            USER_ID UUID NOT NULL,
            BOOK_ID UUID NOT NULL,
            IS_READ BOOLEAN DEFAULT FALSE NOT NULL,
            SCORE SMALLINT
        )
        """,
        "DROP TABLE USER_BOOKS",
    ),
    _constraint("USER_BOOKS", "PK_USER_BOOKS", "PRIMARY KEY (USER_ID, BOOK_ID)"),
    _constraint("USER_BOOKS", "CHK_USER_BOOKS_SCORE", "CHECK (SCORE BETWEEN 1 AND 5)"),
    _constraint(
        "USER_BOOKS",
        "FK_USER_BOOKS_USER",
        "FOREIGN KEY (USER_ID) REFERENCES USERS (ID) ON DELETE CASCADE",
    ),
    _constraint(
        "USER_BOOKS",
        "FK_USER_BOOKS_BOOK",
        "FOREIGN KEY (BOOK_ID) REFERENCES BOOKS (ID) ON DELETE CASCADE",
    ),
]

POSTGRESQL_INDEXES: list[SchemaChange] = [
    _index("USERS", "IDX_USERS_COLLECTION", "COLLECTION_ID"),
    _index("COLLECTION_ITEMS", "IDX_COLLECTION_ITEMS_BOOK", "BOOK_ID"),
    _index("USER_BOOKS", "IDX_USER_BOOKS_BOOK", "BOOK_ID"),
]

# What the triggers do, the same on both backends but for the upsert and the
# syntax around it.
_NEW_COLLECTION = "INSERT INTO COLLECTIONS (ID) VALUES (NEW.ID);"
_DELETE_COLLECTION = """
    DELETE FROM COLLECTIONS
    WHERE ID = OLD.COLLECTION_ID
      AND NOT EXISTS (SELECT 1 FROM USERS u WHERE u.COLLECTION_ID = OLD.COLLECTION_ID);
"""
_COPY_UPDATED_COPIES = """
    UPDATE COLLECTION_ITEMS SET COPIES = NEW.COPIES
    WHERE BOOK_ID = NEW.BOOK_ID
      AND COLLECTION_ID = (SELECT u.COLLECTION_ID FROM USERS u WHERE u.ID = NEW.USER_ID);
"""
_COPY_UPDATED_READ_AND_SCORE = """
    UPDATE USER_BOOKS SET IS_READ = NEW.IS_READ, SCORE = NEW.SCORE
    WHERE USER_ID = NEW.USER_ID AND BOOK_ID = NEW.BOOK_ID;
"""
# From every user of the collection, with their read and score. The user is
# gone already when it is their deletion that deletes the row.
_COPY_DELETED = """
    DELETE FROM USER_BOOKS
    WHERE BOOK_ID = OLD.BOOK_ID
      AND USER_ID IN (
          SELECT m.ID FROM USERS m JOIN USERS u ON u.COLLECTION_ID = m.COLLECTION_ID
          WHERE u.ID = OLD.USER_ID
      );
    DELETE FROM COLLECTION_ITEMS
    WHERE BOOK_ID = OLD.BOOK_ID
      AND COLLECTION_ID = (SELECT u.COLLECTION_ID FROM USERS u WHERE u.ID = OLD.USER_ID);
"""

USERS_TRIGGERS: dict[DatabaseBackend, list[SchemaChange]] = {
    DatabaseBackend.FIREBIRD: [
        *_firebird_trigger(
            "TRG_USERS_COLLECTION",
            f"""
            CREATE TRIGGER TRG_USERS_COLLECTION FOR USERS ACTIVE BEFORE INSERT AS
            BEGIN
                IF (NEW.COLLECTION_ID IS NULL) THEN
                BEGIN
                    {_NEW_COLLECTION}
                    NEW.COLLECTION_ID = NEW.ID;
                END
            END
            """,
        ),
        *_firebird_trigger(
            "TRG_USERS_COLLECTION_DELETED",
            f"""
            CREATE TRIGGER TRG_USERS_COLLECTION_DELETED FOR USERS ACTIVE AFTER DELETE AS
            BEGIN
                {_DELETE_COLLECTION}
            END
            """,
        ),
    ],
    DatabaseBackend.POSTGRESQL: [
        *_postgresql_trigger(
            "TRG_USERS_COLLECTION",
            "USERS",
            "BEFORE INSERT",
            f"""
            BEGIN
                IF NEW.COLLECTION_ID IS NULL THEN
                    {_NEW_COLLECTION}
                    NEW.COLLECTION_ID = NEW.ID;
                END IF;
                RETURN NEW;
            END
            """,
        ),
        *_postgresql_trigger(
            "TRG_USERS_COLLECTION_DELETED",
            "USERS",
            "AFTER DELETE",
            f"""
            BEGIN
                {_DELETE_COLLECTION}
                RETURN NULL;
            END
            """,
        ),
    ],
}

COLLECTION_BOOKS_TRIGGER: dict[DatabaseBackend, list[SchemaChange]] = {
    DatabaseBackend.FIREBIRD: _firebird_trigger(
        "TRG_COLLECTION_BOOKS",
        f"""
        CREATE TRIGGER TRG_COLLECTION_BOOKS FOR COLLECTION_BOOKS
        ACTIVE AFTER INSERT OR UPDATE OR DELETE AS
        BEGIN
            IF (INSERTING) THEN
            BEGIN
                UPDATE OR INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID, COPIES)
                VALUES (
                    (SELECT u.COLLECTION_ID FROM USERS u WHERE u.ID = NEW.USER_ID),
                    NEW.BOOK_ID, NEW.COPIES
                )
                MATCHING (COLLECTION_ID, BOOK_ID);
                UPDATE OR INSERT INTO USER_BOOKS (USER_ID, BOOK_ID, IS_READ, SCORE)
                VALUES (NEW.USER_ID, NEW.BOOK_ID, NEW.IS_READ, NEW.SCORE)
                MATCHING (USER_ID, BOOK_ID);
            END
            ELSE IF (UPDATING) THEN
            BEGIN
                IF (NEW.COPIES <> OLD.COPIES) THEN
                BEGIN
                    {_COPY_UPDATED_COPIES}
                END
                IF (
                    NEW.IS_READ <> OLD.IS_READ OR NEW.SCORE IS DISTINCT FROM OLD.SCORE
                ) THEN
                BEGIN
                    {_COPY_UPDATED_READ_AND_SCORE}
                END
            END
            ELSE
            BEGIN
                {_COPY_DELETED}
            END
        END
        """,
    ),
    DatabaseBackend.POSTGRESQL: _postgresql_trigger(
        "TRG_COLLECTION_BOOKS",
        "COLLECTION_BOOKS",
        "AFTER INSERT OR UPDATE OR DELETE",
        f"""
        BEGIN
            IF TG_OP = 'INSERT' THEN
                INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID, COPIES)
                VALUES (
                    (SELECT u.COLLECTION_ID FROM USERS u WHERE u.ID = NEW.USER_ID),
                    NEW.BOOK_ID, NEW.COPIES
                )
                ON CONFLICT (COLLECTION_ID, BOOK_ID) DO UPDATE SET COPIES = EXCLUDED.COPIES;
                INSERT INTO USER_BOOKS (USER_ID, BOOK_ID, IS_READ, SCORE)
                VALUES (NEW.USER_ID, NEW.BOOK_ID, NEW.IS_READ, NEW.SCORE)
                ON CONFLICT (USER_ID, BOOK_ID)
                DO UPDATE SET IS_READ = EXCLUDED.IS_READ, SCORE = EXCLUDED.SCORE;
            ELSIF TG_OP = 'UPDATE' THEN
                IF NEW.COPIES <> OLD.COPIES THEN
                    {_COPY_UPDATED_COPIES}
                END IF;
                IF NEW.IS_READ <> OLD.IS_READ OR NEW.SCORE IS DISTINCT FROM OLD.SCORE THEN
                    {_COPY_UPDATED_READ_AND_SCORE}
                END IF;
            ELSE
                {_COPY_DELETED}
            END IF;
            RETURN NULL;
        END
        """,
    ),
}

USERS_ROWS: list[SchemaChange] = [
    _fill(
        "SELECT u.ID FROM USERS u WHERE u.COLLECTION_ID IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM COLLECTIONS c WHERE c.ID = u.ID)",
        "INSERT INTO COLLECTIONS (ID) "
        "SELECT u.ID FROM USERS u WHERE u.COLLECTION_ID IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM COLLECTIONS c WHERE c.ID = u.ID)",
    ),
    _fill(
        "SELECT ID FROM USERS WHERE COLLECTION_ID IS NULL",
        "UPDATE USERS SET COLLECTION_ID = ID WHERE COLLECTION_ID IS NULL",
    ),
]

_MISSING_ITEMS = (
    "FROM COLLECTION_BOOKS cb JOIN USERS u ON u.ID = cb.USER_ID "
    "WHERE NOT EXISTS (SELECT 1 FROM COLLECTION_ITEMS i "
    "WHERE i.COLLECTION_ID = u.COLLECTION_ID AND i.BOOK_ID = cb.BOOK_ID)"
)
_MISSING_USER_BOOKS = (
    "FROM COLLECTION_BOOKS cb "
    "WHERE NOT EXISTS (SELECT 1 FROM USER_BOOKS ub "
    "WHERE ub.USER_ID = cb.USER_ID AND ub.BOOK_ID = cb.BOOK_ID)"
)

BOOKS_ROWS: list[SchemaChange] = [
    _fill(
        f"SELECT cb.BOOK_ID {_MISSING_ITEMS}",
        "INSERT INTO COLLECTION_ITEMS (COLLECTION_ID, BOOK_ID, COPIES) "
        f"SELECT u.COLLECTION_ID, cb.BOOK_ID, cb.COPIES {_MISSING_ITEMS}",
    ),
    _fill(
        f"SELECT cb.BOOK_ID {_MISSING_USER_BOOKS}",
        "INSERT INTO USER_BOOKS (USER_ID, BOOK_ID, IS_READ, SCORE) "
        f"SELECT cb.USER_ID, cb.BOOK_ID, cb.IS_READ, cb.SCORE {_MISSING_USER_BOOKS}",
    ),
]


def changes(backend: DatabaseBackend) -> list[SchemaChange]:
    indexes = POSTGRESQL_INDEXES if backend is DatabaseBackend.POSTGRESQL else []
    return [
        *TABLES,
        *indexes,
        *USERS_TRIGGERS[backend],
        *USERS_ROWS,
        *COLLECTION_BOOKS_TRIGGER[backend],
        *BOOKS_ROWS,
    ]


def upgrade() -> None:
    conn = op.get_bind()
    for change in changes(backend_of(conn)):
        change.apply(conn)


def downgrade() -> None:
    conn = op.get_bind()
    for change in reversed(changes(backend_of(conn))):
        change.undo(conn)
