"""The books' data types, errors and limits."""

from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

# Books or authors a list page shows: one of PAGE_SIZES, chosen in the list's
# search form; PAGE_SIZE unless chosen.
PAGE_SIZES = (10, 50, 100)
PAGE_SIZE = 10
# BOOK_CATEGORIES.CATEGORY; a longer text matches no category.
CATEGORY_MAX_LENGTH = 64
# The longest searched text (TITLE, or an author's name and surname); a
# longer text matches nothing.
SEARCH_MAX_LENGTH = 255
# Copies of a book one user may record owning.
MAX_COPIES = 999
# The scores a user may give a book in their collection: 1 to MAX_SCORE stars.
MAX_SCORE = 5


class CopyMode(StrEnum):
    """How copying a collection treats the books already in the target's."""

    # Add only the books the target lacks; theirs stay as they are.
    KEEP = "KEEP"
    # Also add the copies of the books both have (up to MAX_COPIES).
    ADD = "ADD"
    # Remove the target's books first: theirs becomes a copy of the source's.
    REPLACE = "REPLACE"


@dataclass(frozen=True)
class CopiedCollection:
    """What copying a collection changed in the target's."""

    added: int
    updated: int
    removed: int

    def summary(self, mode: CopyMode) -> str:
        """What the copy changed, for people: "2 books added, 1 book removed"."""
        changes = [f"{_books(self.added)} added"]
        match mode:
            case CopyMode.ADD:
                changes.append(f"{self.updated} with more copies")
            case CopyMode.REPLACE:
                changes.append(f"{_books(self.removed)} removed")
            case CopyMode.KEEP:
                pass
        return ", ".join(changes)


def _books(count: int) -> str:
    return f"{count} book" if count == 1 else f"{count} books"


class AlreadyLinkedError(Exception):
    """The user shares a collection already: unlink them before linking them again."""

    def __init__(self) -> None:
        super().__init__("This user already shares a collection: unlink them first.")


class InvalidIsbnError(ValueError):
    """Text that is not a valid ISBN-10, ISBN-13 or ISSN (see isbn.py)."""

    def __init__(self, isbn: str) -> None:
        super().__init__(f"Not a valid ISBN or ISSN: {isbn}")
        self.isbn = isbn


class IsbnLostDigitsError(InvalidIsbnError):
    """
    An ISBN in scientific notation ("9.78044E+12"): a spreadsheet saved it
    as a number and dropped digits, so it cannot be read back.
    """


class BookExistsError(Exception):
    """A book with the same ISBN (or ISSN and issue) is already in the catalogue."""

    def __init__(self, isbn: str) -> None:
        # Here: isbn.py imports this module's errors.
        from bookshelf.models.books.isbn import format_code

        super().__init__(
            f"A book with {format_code(isbn)} is already in the catalogue."
        )
        self.isbn = isbn


class BookInCollectionError(Exception):
    """A book in a user's collection cannot be deleted."""

    def __init__(self, title: str) -> None:
        super().__init__(
            f"“{title}” is in someone’s collection: it can be deleted only when it is "
            "in nobody’s collection."
        )
        self.title = title


class IsbnAlreadySetError(Exception):
    """A book's ISBN can be set only while it has none."""

    def __init__(self, book_id: UUID) -> None:
        super().__init__("This book already has an ISBN or ISSN.")
        self.book_id = book_id


class UnknownBookError(Exception):
    """No book in the catalogue has this ID (it may have just been deleted)."""

    def __init__(self, book_id: UUID) -> None:
        super().__init__(f"No book {book_id} in the catalogue.")
        self.book_id = book_id


class AuthorField(StrEnum):
    """The author field whose start is matched by suggest_authors."""

    NAME = "name"
    SURNAME = "surname"


class BookField(StrEnum):
    """The book field whose start is matched by suggest_books."""

    TITLE = "title"
    ISBN = "isbn"


class Sort(StrEnum):
    """Orders of the book list."""

    TITLE = "title"
    AUTHOR = "author"
    ADDED = "added"


@dataclass(frozen=True)
class Author:
    """
    An author's given name ('' when there is none, as for "Homer") and
    surname. `id`: the author's record, when read from one (as in the book
    lists); it plays no part in comparing authors, which is by name.
    """

    name: str
    surname: str
    id: UUID | None = field(default=None, compare=False, kw_only=True)

    def __str__(self) -> str:
        return f"{self.name} {self.surname}".strip()


@dataclass(frozen=True)
class Book:
    """
    A book as shown in the book lists. copies: how many the current user's
    collection has, or None when the book is not in their collection; read: whether
    they have read it (False when it is not in their collection); score:
    their score of it, 1 to MAX_SCORE, or None. In the catalogue only:
    median_score, the median of every user's score (a half between two
    scores), None when nobody scored it, and scores, how many did.
    """

    id: UUID
    title: str
    authors: tuple[Author, ...]
    publication_year: int | None
    copies: int | None = None
    read: bool = False
    score: int | None = None
    median_score: float | None = None
    scores: int = 0


@dataclass(frozen=True)
class NewBook:
    """
    A book to add. Optional texts are None when not given; authors and categories
    are trimmed, blank ones skipped and repeats (ignoring case) dropped.
    """

    title: str
    authors: tuple[Author, ...] = ()
    isbn: str | None = None
    publisher: str | None = None
    publication_year: int | None = None
    series: str | None = None
    volume: str | None = None
    plot: str | None = None
    categories: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class BookDetails:
    """
    A catalogue book with every field; categories in alphabetical order.
    collections: how many collections have it (one shared by several users counts once).
    """

    id: UUID
    title: str
    authors: tuple[Author, ...] = ()
    isbn: str | None = None
    publisher: str | None = None
    publication_year: int | None = None
    series: str | None = None
    volume: str | None = None
    plot: str | None = None
    categories: tuple[str, ...] = ()
    collections: int = 0


@dataclass(frozen=True)
class BookSuggestion:
    """A catalogue book suggested by its title or ISBN in the add-book form."""

    id: UUID
    title: str
    isbn: str | None
    publication_year: int | None
    authors: tuple[Author, ...] = ()


@dataclass(frozen=True)
class DeletedBook:
    """A book delete_book deleted, and the authors that went with it (no other book)."""

    title: str
    authors_deleted: tuple[UUID, ...]


@dataclass(frozen=True)
class BookPage:
    books: list[Book]
    total: int
    page: int
    page_size: int

    @property
    def pages(self) -> int:
        """Number of pages; at least 1, so an empty list still has a page."""
        return max(1, -(-self.total // self.page_size))
