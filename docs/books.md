# Books

Books live in the tables `BOOKS`, `AUTHORS`, `BOOK_AUTHORS`, `BOOK_CATEGORIES`, `COLLECTIONS`, `COLLECTION_ITEMS` and
`USER_BOOKS`, created by `init-db`. They can be listed (see "Main page" and "One author's books"), added (see "Adding a
book"), edited in every field but the title (see "Editing a book"), kept in a collection (see "Your collection") and
deleted by admins (see "Deleting a book"). Authors are listed and renamed on their own page (see "Authors").

## Catalogue and collections

The library is shared: there is one catalogue of books, and every user sees all of it. Each user also has their own
collection, the books from the shared catalogue that are theirs. A book a user adds goes into their collection
automatically; they can also add any book already in the catalogue, and remove any book from their collection, which
leaves it in the catalogue. Users change only their own collection, but every user can see who owns each book and how many
copies.

Every user, regular or admin, may add a book to the catalogue and edit any book in it, not only the books they added;
which fields can be edited is in "Editing a book". Who added a book is not recorded. Only admins may delete a book, and
only while it is in no user's collection; otherwise deletion is refused. Deleting a book removes it for good (it cannot be
restored) and asks for confirmation first (see "Deleting a book"). Deleting a user removes their collection, which may
leave books in no collection, and so deletable.

A book is a title: one record in the catalogue, however many copies exist. The number of copies belongs to a user's
collection, where each user records how many copies of the book they own (at least one), so two users owning the same book
is still one catalogue record. Each user can also mark a book in their collection as read (see "Your collection"); a book
is not read until they do.

Some things are left out of the first version. Loans (who borrowed a book and when it is due back) are not tracked, nor
are other reading statuses (to read, reading), and books have no cover images.

Books are entered by hand, or filled in from an online service by their ISBN, typed or scanned from the barcode with the
phone camera (see "Adding a book"). Each user's collection can also be exported to a CSV file, and a CSV file imported
into it (see "Collection CSV import and export").

## What a book records

A book has a title, which is required, and optionally authors, an ISBN, a publisher, a publication year, a series, a
volume and a plot (a summary of the story). A book can have several authors, in the order given, and each author is a name
and a surname.

Authors are their own records, shared between books: when a book is added or edited, each author is picked from the
existing ones by name and surname, or created if new. All books by one author can be listed. A misspelled name is fixed
once for every book by renaming the author (see "Authors"), or on one book by editing it (see "Editing a book").

The pair of name and surname is unique: two different authors cannot share both, so picking an author is never ambiguous.
Authors may share a surname (Charlotte and Emily Brontë). The name (the given name) may be empty, for authors known by one
name ("Homer"); it is then stored as '' rather than NULL, so that uniqueness still holds. An author used by a book cannot
be deleted. An author that no book uses any more after a book is edited or deleted is deleted, and so is an author merged
into another by a rename; there is no other way to delete one.

Books are classified by categories and a series. A book can have any number of categories, typed freely with suggestions
of the ones already used, and belong to one series. Categories, which replaced the earlier free tags, are stored as text
on each book (`BOOK_CATEGORIES`), with no list of their own: a category exists while a book has it. The series is free
text on each book too ("Discworld"), ignoring case like the publisher, with no list of its own. The volume is the book's
place in it, also free text ("2", "II", "3/4"), since volumes are numbered in many ways. There are no shelf locations,
and books have no language.

Titles, publishers, author names and surnames, and categories ignore case when compared and sorted ("Sci-fi" and "sci-fi"
are one category), but not accents ("Citta" and "Città" differ). All are trimmed, and titles, surnames and categories
cannot be blank. Empty optional fields (publisher, series, volume, plot, …) are stored as NULL.

Titles, publishers and series are up to 255 characters, author names and surnames up to 127 each, volumes up to 32,
categories up to 64 and plots up to 4000. Names and surnames are limited to 127 because the unique index on both must fit
Firebird's index key limit (8 KB pages).

## ISBNs

A book whose ISBN is already in the catalogue is refused. Any number of books may have no ISBN, and books with the same
title and authors are allowed. ISBNs are stored as 13 digits: hyphens and spaces are removed and an ISBN-10 is converted
to its ISBN-13, so the same book typed either way is caught as a duplicate.

Wherever an ISBN is entered (the add and edit forms, the CSV import), it tolerates what spreadsheets and copying do to it
(`normalise_isbn`). Invisible characters (zero-width spaces, byte order marks, any Unicode format character) are dropped,
and a leading `'` (kept as text) or a trailing `.0` or `,0` (saved as a number) is taken off. An ISBN in scientific
notation ("9.78044E+12") has lost digits that a spreadsheet dropped, so it is refused with a message saying so
(`IsbnLostDigitsError`) rather than "Not a valid ISBN".

## Serials (ISSN)

Magazines, journals and other serials have an ISSN instead of an ISBN, and are catalogued by it in the same field ("ISBN
or ISSN").

According to the ISSN International Centre, the Library of Congress and GS1, an ISSN is 8 characters, such as `0317-8471`:
7 digits and a check digit (modulo 11, where `X` stands for 10). A serial's EAN-13 barcode is `977` (GS1's prefix for
serials), the ISSN's 7 digits without its check digit, a 2-digit variant (a price or variant code, usually `00`) and the
EAN check digit. An optional separate add-on barcode, of 2 or 5 digits (EAN-2, EAN-5), usually carries the issue (for
monthly magazines, the month number) or the date; in some markets a 5-digit add-on is a price instead.

The field takes an ISBN as before, a serial's barcode or a typed ISSN. The barcode is `977…`, 13 digits, then maybe the
add-on, making 15 or 18 digits, apart or not. The ISSN is written `0317-8471` or `03178471`, its check digit verified,
with the issue after a space (`0317-8471 05`). Anything else is "Not a valid ISBN or ISSN".

A serial is stored as its barcode and add-on (`9770317847001` + `05`), and a typed ISSN becomes its barcode with variant
`00`. The database's `BOOKS.ISBN` holds both ISBNs and these codes (revision `0003`: `VARCHAR(18)`, checked by
`CHK_BOOKS_ISBN_CODE`). The code is unique, as ISBNs are: each issue of a magazine is a catalogue item of its own, told
apart by its add-on, and a serial without an add-on can be catalogued once. It is shown as "ISSN 0317-8471 · issue 05" in
the book dialog, the suggestions and the duplicate message.

Searching by an ISSN, with or without its hyphen, finds the serial's issues; its digits match anywhere, as an ISBN's do,
and suggestions on the field work the same way. "Look up" finds books by ISBN only, since Google Books and Open Library
hardly know serials: for an ISSN it offers the catalogue's item with that code, if any, and otherwise says to fill in the
fields by hand. "Scan" reads a serial's barcode, but the browser's own reader never reports the add-on and ZXing does only
when it can, so the issue may have to be typed (the note under the field says which ISSN was read). The CSV export writes
the stored code, and the import takes every form above in the `isbn` column.

## Adding a book

A round "+" button floats over the bottom-right corner of the main page and of "Your collection". It opens a dialog with
the book's fields and the number of copies the user owns (1 by default). "Add book" saves the book to the catalogue and to
the user's collection, and the page it was opened from reloads with a confirmation. Without JavaScript the button opens
the same form as a page (`/books/new`, or `/books/new?list=collection` from the collection).

Publisher and year share a row, and so do series and volume; the year and volume fields are narrow. The publication year
is between 1 and 9999, and copies between 1 and 999.

### Authors and categories

Each author is a row of two fields, name and surname, in order. The first row has a "+" button that adds a row, and each
added row has a "−" button that removes it. Without JavaScript these buttons submit the form, and the server shows it
again with the row added or removed, saving nothing. The surname is required in a row with a name, while the name may be
left empty, and empty rows are skipped. The same author (name and surname, ignoring case) cannot be listed twice: the
repeated row is marked and nothing is saved.

An author whose name and surname match an existing one (ignoring case) is that author, keeping its existing spelling. This
holds even when someone else adds the same new author while the book is being saved: the book uses theirs. For this a book
is saved in its own read-committed transaction, because in the request's snapshot transaction neither the lookup nor the
foreign key check would see an author committed after it started, and the save would fail.

Categories are rows of one field that work like the authors': the first has a "+" button that adds a row and the others a
"−" button that removes theirs, and without JavaScript both submit the form and the server adds or removes the row. Blank
rows are skipped, and a category repeated (ignoring case) is kept once.

### Suggestions

Typing in an author's name or surname field lists, under the field, up to 10 existing authors whose name (or surname)
starts with the text, ignoring case, shown as "Name Surname" (`/authors/suggestions`). Picking one fills both fields of
the row. The publisher field works the same way (`/publishers/suggestions`), suggesting up to 10 publishers already used
in the catalogue, where spellings differing only in case are one publisher; picking one fills the field. So does a
category row, with the categories already used in the catalogue (`/categories/suggestions`).

Typing a title or an ISBN suggests up to 10 catalogue books whose title (ignoring case) or ISBN starts with the text
(`/books/suggestions?field=title|isbn`). An ISBN ignores hyphens and spaces, and a whole ISBN-10 matches its ISBN-13. To
tell books apart, each suggestion shows the authors and year for a title, or the title and authors for an ISBN. Picking
one loads the book into the form (`/books/new?book=<id>`): every field is filled and read-only but the copies, and the
button becomes "Add to my collection", which adds it to the user's collection like the duplicate-ISBN offer below. If
the book is already in their collection, the form says so, with no button. "Choose another book" empties the form again.

Only picking a suggestion loads a book. Typing a whole title does not, since another book may have the same title, and a
title several catalogue books share is not loaded even when picked: its ISBN tells them apart.

Suggestions are the app's own list under the field (an ARIA combobox and listbox), not the browser's `<datalist>`. Firefox
opens a datalist's dropdown only for the options there when a key is pressed, so options arriving from the server a moment
later never showed. The list shows while the field has the focus. Up and Down move through it, Enter or a click picks, and
Escape (closing the list, not the dialog) or leaving the field closes it. Without JavaScript the fields are plain inputs,
with no suggestions.

### Duplicate ISBNs

The ISBN must be a valid ISBN-10 or ISBN-13, check digit included, so a mistyped one is caught, and it is saved as
ISBN-13; serials have their own codes (see "Serials (ISSN)"). An ISBN already in the catalogue is refused with a message
naming the book. Under the message the form offers to add that book to the user's collection instead, with the copies
typed in the form, through a button that posts the form to the collection (without JavaScript through `formaction`). If
the book is already in their collection, the form says so, with its copies.

### Looking up an ISBN

"Look up", next to the ISBN, fills in the form from the book's ISBN online. It asks Google Books first, which has the
best coverage, Italian editions included, and a description for the plot. If that fails to find the book it asks OPAC
SBN, the catalogue of the Italian libraries, for an Italian ISBN (978-88 or 979-12), and then Open Library, which has
open data and no quota. The server asks them (`models/books/lookup.py`), not the browser, because the
Content-Security-Policy lets pages reach only the app. Nothing is saved: the user checks the form and adds the book as
usual. An ISBN already in the catalogue is not looked up, and the form offers that book, as when adding it.

Only the fields left empty are filled (title, authors, publisher, year, plot, categories), and what the user typed
stays. Authors and categories are filled only when all their rows are empty. A notice says which fields were filled and
from where. An author given as one text is split at the last space ("Frank Herbert") or at a comma ("Herbert, Frank"),
and one word is a surname; names like "Ursula K. Le Guin" come out wrong and are fixed by hand. Google Books'
description loses its HTML. Open Library's subjects ("Large type books") are not used as categories, and it has no plot.

OPAC SBN is asked as its mobile app does (`opac.sbn.it/opacmobilegw`). This needs no credentials but is undocumented, so
it may change without notice; the lookup then says so, or goes on without it. ICCU's own API (`api.iccu.sbn.it`) needs
an account for each installation. OPAC SBN is asked for the ISBN, then for its ISBN-10, the only one many books from
before 2007 have there, and of several printings the earliest is taken. It gives the title (without its credits), the
main author, the publisher and the year, but no plot; other authors are added by hand. Its data are reportedly under CC
BY 3.0 IT, to be confirmed with ICCU.

Google Books is asked with the API key `APP_GOOGLE_BOOKS_API_KEY` when it is set; without one, Google allows fewer lookups
a day. The key is sent in the `X-goog-api-key` header, not in the URL, because a failed request's error, which is logged,
shows the URL.

Each request gets 5 seconds in all, from connecting to the end of the answer. The `requests` library's own timeout
starts again at each address, redirect and read, so each request runs in a thread that is left behind when its time is
up. A service that fails (unreachable, too slow, an error or over Google's daily quota) is logged and the next is asked;
if none has the book and one failed, the form says which could not be reached, since it may have the book. The server
needs outbound HTTPS to `www.googleapis.com`, `opac.sbn.it` and `openlibrary.org`, and the ISBN is all it sends them. A
lookup can therefore take 10 seconds, or 20 for an Italian book, since OPAC SBN may be asked twice. gunicorn's workers
have 4 threads each (`APP_THREADS`), so the others go on being answered: with one thread, two lookups held both workers
of a pod, and the next page took 9 seconds.

### Scanning a barcode

"Scan", next to "Look up", reads the barcode on the back cover with the camera. The EAN-13 of a book is its ISBN-13 (978
or 979), which fills the ISBN and is looked up as above. A serial's (977, its ISSN) fills the field too, with its add-on
when ZXing reads one, and is not looked up: a note under the field names the ISSN and asks for the issue (see "Serials
(ISSN)"). Any other barcode (a price, a product) is neither, and the dialog says so and keeps scanning. The camera stops
when the barcode is read or the dialog closed.

The browser reads the barcode itself where it can (`BarcodeDetector` with EAN-13, as in Chrome on Android). Elsewhere,
as in Firefox, ZXing does (`static/zxing/`, @zxing/library 0.23.0, Apache-2.0), vendored like htmx and loaded only the
first time Scan is used. It runs in the page, so the image never leaves the phone.

Browsers give the camera only to secure pages, so the app must be served over HTTPS (or on localhost). Without a camera to
ask for, Scan is not shown, and neither is it without JavaScript: the ISBN is typed. When a camera cannot be used (access
denied, none found, already in use), the dialog says so.

### Known limitations

A repeated author is refused when the form is submitted, not while typing, and the suggestions still list authors already
in another row. If two authors have the same full name split differently ("Anne Marie" + "Smith" and "Anne" + "Marie
Smith"), picking either suggestion fills the row with the first one. Picking a title or ISBN needs JavaScript; without it
the form is filled by hand, and a duplicate ISBN is still caught when it is submitted.

## Editing a book

Clicking a book's title, in the main page or in "Your collection", opens the book in a modal dialog over the list. Every
field but the title can be changed; "Save" applies the changes, closes the dialog and reloads the list with a
confirmation. Without JavaScript the title is a link to the same form as a page (`/books/<id>`).

Any user may edit any book, as for adding. The authors, publisher, publication year, series, volume, plot and categories
are editable, with the same fields, rules and suggestions as when adding a book, while the title is shown, not a field.
Each may be emptied: an empty publisher, year, series, volume or plot is stored as NULL, and no authors or no categories
leave the book with none.

Authors are picked again on every save, as when adding: each row is the existing author with that name and surname
(ignoring case), or a new one. So a misspelled author is fixed on a book by typing the right name, or picking it from the
suggestions, and an author that no book uses any more after a save is deleted, so the misspelled name stops being
suggested. Categories too are entered as for adding a book, one per row, with suggestions, blank ones skipped and a repeat
(ignoring case) kept once; saving replaces the book's categories with the ones entered.

The ISBN can be set only while the book has none. Once a book has one, regular users see it shown, not editable. A new
ISBN follows the rules for adding a book: a valid ISBN-10 or ISBN-13, saved as ISBN-13, and refused (with a message
naming the book) if another book in the catalogue has it. Admins can correct a wrong ISBN: for them it stays a field,
filled in, which they can change under the same rules or empty to remove the ISBN. A wrong but valid ISBN would
otherwise stay forever, and also keep the real book with that ISBN out of the catalogue. The log records the old and the
new ISBN.

While the book is in the user's collection the form also has "Copies you own" (between 1 and 999), saved with the book.
This is the only place copies are changed; the collection's rows show them read-only. A book not in their collection has
no copies field, and a save without one leaves the copies as they are.

Saving changes nothing else, so a save with no changes is harmless. The log records who edited which book and which fields
changed. If two users edit the same book at once, the last save wins for every field but a new ISBN, including an ISBN
corrected by admins. When a book had no ISBN, a second save setting one is refused if the first one already set it ("This
book already has an ISBN or ISSN").

### Technical details

`find_book_details` loads every field (`BookDetails`), and `update_book` saves in one read-committed transaction, like
`add_book`. The ISBN is set with `UPDATE BOOKS SET ISBN = ? WHERE ID = ? AND ISBN IS NULL`: no row updated means the book
already has one (`IsbnAlreadySetError`), so a regular user never changes an ISBN, even from a form opened before someone
else set it. An admin's correction passes `replace_isbn=True`, which sets the ISBN, or NULL, without that condition. An
ISBN saved unchanged is not written again, so a save of other fields does not undo a correction made meanwhile. The title
is in no `UPDATE`, so it cannot change.

`update_book` replaces the book's `BOOK_AUTHORS` rows (deleted, then inserted in the new order), then deletes each former
author with no book left. A foreign-key violation there means a concurrent transaction is linking that author, and it is
kept.

`EditBookForm` holds every editable field (authors, ISBN, publisher, year, series, volume, categories, plot) with their
validators and the author-row handling; `BookForm`, for adding a book, adds the title and copies. The ISBN field is in the
form while the book has none, and always for admins; an ISBN posted by a regular user for a book that has one is ignored.
The author rows are `_author_rows.html`, shared by both forms with an `id_prefix` (`book-`, `edit-book-`), since both
dialogs are on the main page.

The title link carries the list it was opened from (`list=collection`, or the catalogue by default) and its search, order
and page. The form keeps them in hidden fields, and saving goes back there. Any other `list` value goes back to the
catalogue, so the form cannot redirect elsewhere.

The templates are `book.html` (the page without JavaScript), `_book_details.html` (the dialog's content: the fields shown,
then the form) and `_edit_book_form.html` (the form, swapped alone when it has errors). The dialog is `#book-dialog` in
`main.html` and `collection.html`.

### Known limitations

Changing only the case of an author's name ("frank herbert" to "Frank Herbert") changes nothing: the existing author is
picked, as spelled. Renaming the author (see "Authors") changes it for every book.

An author left without books is kept if a book being added at that same moment already links to it. If instead the save
deletes the author between the moment adding a book looks it up and the moment it links it, adding that book fails with
the generic error and has to be submitted again. Both need two people working on the same author within milliseconds.

## Deleting a book

Admins delete a book with the "Delete book" button in the book dialog (`POST /books/<id>/delete`). Regular users have no
button, and a request from one is refused (403).

Only a book in nobody's collection can be deleted. For a book that is in one, the dialog says so, with how many
collections hold it ("now 2"), instead of showing the button, and the book's owners remove it from their collections
first. A book added to a collection after the dialog was opened is refused when deleting, with that message in the error
banner: the database's foreign key (`FK_COLLECTION_ITEMS_BOOK`) decides, so no book in a collection is ever lost.

Deleting asks for confirmation ("Delete “Dune”? This cannot be undone.") and removes the book for good, with its author
links and categories. An author left without books is deleted too, as when editing a book. Afterwards the list the book
was deleted from comes back as it was, with a confirmation, and the deletion is logged with the admin who made it. When
the list was one author's books and that author went with the book, it comes back as the whole list instead of an author
page that no longer exists.

Technically, `delete_book` runs in its own read-committed transaction, as `update_book` does, and returns the title and
the authors it deleted (`DeletedBook`): the request's own snapshot transaction, started before the delete, would still
see them. The list's hidden fields (which list, author, search, order, page) are `_book_list_state.html`, shared by the
edit and delete forms.

As for deleting a user, the confirmation comes from htmx, so a known limitation is that without JavaScript a book is
deleted without asking. htmx is vendored with the app, so in practice it is always loaded.

## Main page

The main page, at `/catalogue`, is the book list, with a search box and the add-book button (see "Adding a book"). It is
linked as "Catalogue" from the account menu, and there is no separate dashboard page.

### The list

The list is sorted by title by default, and the user can sort it by author or by date added instead. Sorting by author
uses each book's first author (surname, then name), then the title, with books without authors last. Date added sorts
newest first.

The list is shown in pages of 10 books; "Show", next to the order, makes them 50 or 100. The size is kept, as the search
and order are, by the page links, the rows' buttons and the book dialog, and is part of the list's address (`size`, left
out for 10). Changing it goes back to the first page, and a page number out of range shows the nearest page.

On the phone, books are shown as a list of rows, not a grid, since they have no covers (see "Books"). Each row shows the
title, the authors ("Name Surname", in their order) and the publication year. Each author links to their books (see "One
author's books"); in "Your collection", to their books in the collection.

Below them, each row shows the median of every user's score of the book (see "Your collection"), as five stars, whole and
half (a median between two scores is a half: 3 and 4 give 3.5), then the median and the number of scores ("3.5 · 2"), or
"No scores" when nobody scored it. The stars are one image for screen readers ("Median score 3.5 of 5, from 2 scores"). It
is the median, not the mean, so that one extreme score moves it less, and it is computed for the page's books only, after
the page's query.

Under the score, a book in the user's collection shows a stamp, "In your collection · 2" (the copies), linking to their
collection; any other book has an "Add to collection" button, which adds it with one copy.

### Search

One search box searches title, author and ISBN together, with no separate filters by author or category. The search
ignores case and the spaces around it. An author matches on name, surname or both ("Frank Herbert"). In ISBNs, hyphens
and spaces are ignored, and an ISBN-10 finds the book stored with the matching ISBN-13. On PostgreSQL it is a word
search (see "[Database](general.md#database)"): "herbert dune" finds Dune, but "une" finds nothing.

With htmx, typing in the search box (after a short pause), changing the order and moving between pages reload only the
list, and the address bar keeps the search, order and page so they can be bookmarked. Without JavaScript the search is a
plain form and the page links are plain links.

The search condition lives in one place, the `BOOK_MATCHES` PSQL function (`bookshelf/db/schema/functions.py`, created
or replaced by `init_db`), called by every list and count query of the catalogue and the collection that has a search
text or an author. Without either every book matches, so the condition is left out. On PostgreSQL it is
`MATCHING_BOOKS`, one query for all the matching books, so the search text is parsed once and not for every book. A
stored `tsvector` with a GIN index would be faster still on large catalogues, but needs triggers on three tables and a
rebuild when `APP_SEARCH_LANGUAGE` changes.

Each list query also counts the books: with a search by `COUNT(*) OVER ()`, so a page is one scan; without one by a
subquery, so PostgreSQL can read just the page from the index on the title or the date added. The separate count query
runs only for a page past the last, to find the last one.

The search looks for the text anywhere in titles, ISBNs and author names (`CONTAINING`), which no index can
serve, so every page of a search reads every book (in the collection, every book of the user). That is a known limitation,
fine for a personal or family library; tens of thousands of books would need another kind of search.

### Performance

Performance is left as it is (decided on 2026-12-25). The table shows the median time of page 1 of the catalogue without a
search, on Firebird 3.0.14 → 5.0.4 and on PostgreSQL 18.7, with synthetic books, warm caches and one user:

| Books | Sort | Firebird 3 → 5 | PostgreSQL 18 |
| - | - | - | - |
| 5,000 | Title | 31 → 27 ms | 2 ms |
| | Date added | 15 → 7 ms | 2 ms |
| | Author | 80 → 75 ms | 39 ms |
| 50,000 | Title | 255 → 188 ms | 4 ms |
| | Date added | 141 → 60 ms | 4 ms |
| | Author | 840 → 759 ms | 439 ms |

By title or date added, Firebird sorts every book for each page, because the order ends with `ID`, which the indexes do
not have (PostgreSQL reads them and sorts only the ties). This is only worth fixing from about 20,000 books. The place
to start is then an index on `(TITLE, ID)`, for Firebird only, which takes page 1 at 50,000 books from 255 to 41 ms on
Firebird 3 and from 188 to 19 ms on 5; pages deep in the list gain less.

By author, both databases look up the first author of every book, which no index can avoid: it would need the author's
name stored on the book.

PostgreSQL's search stores no `tsvector`, as said above. `MATCHING_BOOKS` takes about 40 ms with 5,000 books, so the
triggers are only worth it for far larger catalogues.

A collection's pages depend on its own size, not the catalogue's: 2 to 7 ms by title with 500 books.

## Your collection

This is the first page, at `/`, shown after login and by the "Bookshelf" title, and also linked from the account menu.
It holds the books the user owns, from the shared catalogue, in the same list as the main page (search, order, pages of
10, 50 or 100). Each row shows the user's score of the book (five stars), the number of copies ("Copies · 2", read-only:
they are changed in the book's dialog, see "Editing a book"), a "Read" checkbox and a "Remove" button. The list can be
limited to one author's books (`/?author=<id>`, see "One author's books").

The collection has its own page, while the main page stays the whole catalogue. It comes first because a user mostly works
with their own books: logging in, finishing the first-run wizard, the top bar's title and the error page's "Back to
Bookshelf" all lead to it.

When other users share the collection, a "Linked" label stands beside its title, also on one author's books. Its tooltip,
shown on hover and keyboard focus and read by screen readers, names them (name and surname, or email).

### Shared collections

A collection is a row of `COLLECTIONS`, its books and their copies are `COLLECTION_ITEMS`, and `USERS.COLLECTION_ID`
says which one is the user's. Several users can have the same one. They share its books and copies, each with their own
read and score (`USER_BOOKS`, where a user may have no row for a book they neither read nor scored). Removing a book
removes it for all of them, with those rows.

Linking a user to another's collection (`link_collection`) merges their books into it, the copies of a book in both added
up (999 at most), and deletes their old collection. They keep their read and score. A user who already shares a collection
has to be unlinked first: its books are not theirs alone to take along.

Unlinking a user (`unlink_collection`) gives them a new, empty collection and deletes their read and score, while the
books, those they brought included, stay with the others. The last user of a collection keeps it.

A book added to a collection, or removed from it, while its user is being linked is neither lost nor brought back:
whichever comes second waits for the other, and runs again when the database refuses it. Two users leaving a collection at
the same instant, one of them deleted, can leave it with no user, and its books could then not be deleted from the
catalogue; every `init-db` therefore deletes such collections (`delete_unused_collections`).

`COLLECTION_BOOKS` held all this up to 1.7.0. Revision `0009` (1.9.0) emptied it and dropped the trigger copying it to the
new tables, and `0010` (1.10.0) drops it, a release later because deleting a catalogue book in 1.8.0 still deleted the
book's rows from it. So databases go through 1.8.0, then 1.9.0, one release at a time.

### Adding and removing books

Books are added to the collection from the main page's rows, or from the add-book form when the ISBN typed is already in
the catalogue (see "Adding a book"). The collection has the same "+" button as the main page: its form carries
`list=collection`, so adding a book, or adding the catalogue book whose ISBN was typed, comes back to the collection.
Adding a book already in the collection changes nothing and says so. Adding one that was deleted from the catalogue
after the page was loaded answers 404, as for an unknown book.

Removing a book takes one click, with no confirmation, since it only leaves the collection and can be added again from
the main page (with one copy). Removing a book that is not in the collection, for example because it was removed in
another tab, shows an error saying so.

Copies are between 1 and 999, as when adding a book. They are shown, not edited, in the rows: changing them is part of
editing the book, so a row has no form of its own for them. "Date added" orders the collection by when each book entered
the catalogue, because the collection does not record when a book joined it.

### Read and score

"Read" is the user's own: each user marks their copy (`USER_BOOKS.IS_READ`), and a book starts as not read, also when it
is added to a collection. With htmx, ticking or unticking the checkbox saves it at once and the list reloads with
"“Dune” marked as read." (or "not read"). Without JavaScript the row has a Save button for it, inside `<noscript>` so it
is never shown otherwise. The catalogue shows no read status.

The score is the user's own too (`USER_BOOKS.SCORE`, 1 to 5, `NULL` until scored; the database checks the range). Only
books in their collection can be scored, a book starts unscored, and removing a book removes its score. The five stars
under the authors are submit buttons (`name="score"`, `value` 1 to 5, `aria-pressed` on the score's), so they work without
JavaScript too. Clicking one sets that score ("“Dune” scored 4 of 5."), and clicking the star of the current score clears
it ("Score of “Dune” cleared."). While a score is sent, every star of the row is disabled, so a second click cannot send
another. Pointing at a star previews that score in stamp ink (CSS only). The catalogue shows every user's median instead
(see "Main page").

With htmx, the rows' buttons (add, remove, the stars) and the read checkbox reload only the list, keeping its search,
order and page, with a message above it. A known limitation is that removing a book reloads the list, so the focus goes
back to the top of the page. Without JavaScript they are plain forms, and the server redirects back to the list with the
same search, order and page and the message shown on it.

## Collection CSV import and export

Each user exports and imports only their own collection, with "Export CSV" (`/account/export`) and "Import"
(`/account/import`) in a "Your collection as CSV" card under the account form. They are in the account area rather than on
the collection page because they are occasional tasks on the whole collection, while the collection page stays the list.

### File format

The columns are `title`, `authors`, `isbn`, `publisher`, `year`, `series`, `volume`, `plot`, `categories`, `copies`,
`read` and `score`. Authors ("Name Surname", or "Surname" alone, as for "Homer") and categories are both separated by
", "; read is `yes` or `no`; score is 1 to 5, or blank for none. The export is UTF-8 with a byte order mark, so that
spreadsheets read it as UTF-8, and is ordered by title.

On import the last word of an author is the surname. A `year` holding a whole date ("1991-05-12", "12/05/1991", "May 12,
1991") gives its year, which is its only four-digit number; a year that cannot be told ("12/05/91", "1991-2001") makes a
bad row. An ISBN tolerates what spreadsheets and copying do to it, as in the forms (see "Books"); one in scientific
notation ("9.78886E+12") has lost its digits, so the row is refused with a message saying so.

A cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return is exported with a `'` before it, so a spreadsheet
shows it as text instead of running it as a formula, since catalogue texts come from every user. The import removes that
`'` again.

### Importing a file

An import needs a header with `title`. The other columns are optional and in any order, and missing ones count as empty,
with one copy, not read and no score. Columns with other names are ignored, and named in the import's summary ("Ignored 2
columns: colour, shelf.") so that a misspelt one is noticed. Blank rows are skipped. A repeated column, an empty file, a
file that is not UTF-8 or not CSV, or one with more than 1000 books refuses the whole file. The 1000 are per file: a
longer list goes in as several imports, with no cap on their total. Request bodies are limited to 1 MiB
(`MAX_CONTENT_LENGTH`), and a larger upload answers 413.

An import stops after half of gunicorn's timeout (`APP_TIMEOUT`, so 15 of 30 seconds), before its worker is killed. What
it added stays, and the summary says how many rows are left and to import the same file again, which skips the books
already added. Each import adds at least one book, so repeating it always ends. On Firebird a new book took 60 to 75 ms (a
skipped one about 10) on a busy machine, and 1000 new books took six imports. A lower limit on the books would not hold on
a slower server, and a commit every 50 rows, about twice as fast, was still too slow for 1000.

Each row is matched to a catalogue book: by ISBN when it has one (an ISBN-10 is converted), and otherwise by title and
authors, ignoring case and the authors' order, taking the oldest such book. Authors are compared by full name ("Name
Surname"), so an exported "Ursula K. Le Guin" still matches the book whose author has the surname "Le Guin". A row
matching no book adds it to the catalogue, with the same rules as the add-book form. A book already in the collection is
skipped, its copies, read and score left as they are, and a book repeated in the file is added once.

Rows are imported one by one. A bad row (no title, an invalid ISBN, year, copies, read or score, a value too long or with
a NUL character) is reported with its row number as in a spreadsheet, where the header is row 1, and the others are still
imported. An invalid ISBN is quoted as written ("Row 4: not a valid ISBN (123)."), so it can be found in the file. The
card shows the count added (and new to the catalogue) and skipped, and the rows not imported; the collection itself is on
its own page.

With htmx the import replaces only the card. Without JavaScript it shows the account page with its report directly instead
of redirecting: the report is too long for a flashed message, and posting the same file again only skips its books.

### Known limitations

A new author with a multi-word surname is split at the last word, so "Ursula K. Le Guin" becomes surname "Guin", name
"Ursula K. Le"; this is fixed afterwards by renaming the author (see "Authors"). Matching without an ISBN is exact on
title and authors, so a different spelling adds another catalogue book. The import does not update the catalogue fields of
the books it matches.

## Authors

This page, at `/authors` and linked from the account menu, lists every author in the catalogue, by surname then name
("Herbert, Frank"; "Homer" alone), with how many books are theirs. It has a search box (name or surname, ignoring case;
words of them on PostgreSQL) and pages of 10, 50 or 100 ("Show", as on the main page). An author's name opens their books,
and each row's "Rename" opens a dialog to change the author's name and surname, for every book at once.

Any user may rename an author, as any user may edit any book, and the rename is logged with who did it. The rules are
those of an author row: the surname is required, the name optional (empty for authors known by one name), both trimmed
and at most 127 characters. Changing only the case ("frank herbert" to "Frank Herbert") renames the author in place,
which editing a book cannot do.

Renaming to a name another author already has (ignoring case) merges the two, since a name and surname pair is unique.
Every book of the renamed author gets the other one, as that one is spelled, and the renamed author is deleted; a book
that had both keeps one, in the other author's place. The confirmation then says "merged into" instead of "renamed to".
There is no separate merge action, and no confirmation step: the dialog says that a name already in use joins the two. A
merge cannot be undone, which is a known limitation: the renamed author's spelling is gone, and splitting the books
apart again means editing them one by one.

After renaming, the list reloads with a confirmation, keeping its search and page. Without JavaScript the Rename link
opens a page (`/authors/<id>`) with the same form.

The code is in `bookshelf/models/authors/`: `list_authors` and `find_author` in `listing.py`, and `rename_author` in
`renaming.py`. The latter runs in its own read-committed transaction (as `add_book`), so an author with the new name
committed by someone else meanwhile is seen, and the rename then becomes a merge into that author. A merge first deletes
the renamed author's links to books that already have the other author, then points the remaining links at the other
author, then deletes the renamed author. If a book being added at that moment links the renamed author, it is kept with
that book. After a merge a book's author order can skip a number (1, 3), which does no harm, since only the order
matters.

### One author's books

The catalogue can be limited to one author's books, at `/catalogue?author=<id>`, and so can the user's own collection, at
`/?author=<id>`. The first is linked from each name on the authors page and from the authors under each book in the
catalogue; the second from the authors under each book in the collection, so browsing the collection stays in the
collection. In the catalogue the list is headed "Books by Frank Herbert", with links to all books and to the authors page.
In the collection it is "Your books by Frank Herbert", with links to all your books and to all books by that author.

It is the main page's (or the collection's) list, not a page of its own: search, order, pages, the row buttons ("Add to
collection"; "Read" and "Remove") and the edit dialog all work as in the whole list, and keep to the author. The list's
links and forms carry the author along with its search, order and page, and saving a book in the dialog goes back to it.
The search searches only the author's books (title, any of their authors, ISBN). An unknown or malformed author ID is a
404, as is an author merged away since the link was made.

Technically, the filter is the `AUTHOR_FILTER` argument of `BOOK_MATCHES` or `MATCHING_BOOKS` (NULL for every book), so
the list and count queries are unchanged; `list_books` and `list_collection` take `author_id`, and `author_filter()` in
`routes/book_lists.py` reads it from a list's query string or form. The book list queries also read each author's ID,
for the links: `Author` has an optional `id`, which plays no part in comparing authors (still by name and surname).