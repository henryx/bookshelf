"""
Books: the catalogue and its lists, a user's collection, adding, editing and
deleting books, ISBN checks, the book forms' suggestions and looking a book
up online by its ISBN.
"""

from bookshelf.models.books.collection import (
    add_to_collection,
    copy_collection,
    remove_from_collection,
    set_copies,
    set_read,
    set_score,
)
from bookshelf.models.books.editing import add_book, delete_book, update_book
from bookshelf.models.books.entries import in_collection, users_own
from bookshelf.models.books.finding import (
    find_book,
    find_book_by_isbn,
    find_book_details,
)
from bookshelf.models.books.isbn import (
    code_label,
    format_code,
    isbn_searches,
    issn_of,
    issue_of,
    normalise_isbn,
)
from bookshelf.models.books.linking import (
    delete_unused_collections,
    link_collection,
    unlink_collection,
)
from bookshelf.models.books.links import unique_authors, unique_categories
from bookshelf.models.books.listing import list_books, list_collection
from bookshelf.models.books.lookup import BookLookupError, FoundBook, look_up_isbn
from bookshelf.models.books.model import (
    CATEGORY_MAX_LENGTH,
    MAX_COPIES,
    MAX_SCORE,
    PAGE_SIZE,
    PAGE_SIZES,
    SEARCH_MAX_LENGTH,
    AlreadyLinkedError,
    Author,
    AuthorField,
    Book,
    BookDetails,
    BookExistsError,
    BookField,
    BookInCollectionError,
    BookPage,
    BookSuggestion,
    CopiedCollection,
    CopyMode,
    DeletedBook,
    InvalidIsbnError,
    IsbnAlreadySetError,
    IsbnLostDigitsError,
    NewBook,
    Sort,
    UnknownBookError,
)
from bookshelf.models.books.suggestions import (
    SUGGESTIONS_LIMIT,
    suggest_authors,
    suggest_books,
    suggest_categories,
    suggest_publishers,
)

__all__ = [
    "CATEGORY_MAX_LENGTH",
    "MAX_COPIES",
    "MAX_SCORE",
    "PAGE_SIZE",
    "PAGE_SIZES",
    "SEARCH_MAX_LENGTH",
    "SUGGESTIONS_LIMIT",
    "AlreadyLinkedError",
    "Author",
    "AuthorField",
    "Book",
    "BookDetails",
    "BookExistsError",
    "BookField",
    "BookInCollectionError",
    "BookLookupError",
    "BookPage",
    "BookSuggestion",
    "CopiedCollection",
    "CopyMode",
    "DeletedBook",
    "FoundBook",
    "InvalidIsbnError",
    "IsbnAlreadySetError",
    "IsbnLostDigitsError",
    "NewBook",
    "Sort",
    "UnknownBookError",
    "add_book",
    "add_to_collection",
    "code_label",
    "copy_collection",
    "delete_book",
    "delete_unused_collections",
    "find_book",
    "find_book_by_isbn",
    "find_book_details",
    "format_code",
    "in_collection",
    "isbn_searches",
    "issn_of",
    "issue_of",
    "link_collection",
    "list_books",
    "list_collection",
    "look_up_isbn",
    "normalise_isbn",
    "remove_from_collection",
    "set_copies",
    "set_read",
    "set_score",
    "suggest_authors",
    "suggest_books",
    "suggest_categories",
    "suggest_publishers",
    "unique_authors",
    "unique_categories",
    "unlink_collection",
    "update_book",
    "users_own",
]
