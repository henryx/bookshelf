# Comics

This feature is planned: its decisions are settled, but nothing in this document is built. Until it is, a comic can be
catalogued only as a book, with the fields described in "[Books](books.md)".

## What a comic is

Comics reach a library in two forms. A volume (a graphic novel, a manga volume, a collected edition) is published like a
book and usually has an ISBN. An issue is a number of a periodical, sold at newsstands or in comic shops, and has an
ISSN barcode, another product barcode or no code at all. Both are catalogued as comics, and the user says which of the
two they are adding.

What sets comics apart from books is the series. Most books stand alone, while most comics are one number of a long run,
and their owner wants to know which numbers they have and which they miss. The series is therefore the centre of this
document, where for books it is only a line of text.

## What a comic records

An issue always belongs to a series and has a number, and may have a title of its own. A volume either belongs to a
series, with a number, or stands alone with a title. The number is free text like a book's volume, because numbers such
as "0", "12 bis" or "Annual 3" exist. The publisher, the year, the plot and the categories follow the same rules as for
books.

The people who made a comic are author records, shared with books, each with any number of roles on that comic. The
roles are a fixed list: writer, artist, inker, colourist, letterer and cover artist. Free text would give the same role
several spellings, and a list can grow in a later revision. A person may also have no role, for when it is not known. An
author's books and comics are on two pages that link to each other.

## Series

A series is a record of its own, with a name, a form (issues or volumes), and optionally a publisher, the year it
started and, once it is finished, its total. Different series can share a name, such as a relaunch or a translated
edition by another publisher, so suggestions show the publisher and the year beside it. A series holds comics of one
form only: the issues of a title and the volumes that collect them are two series, since both have a number 1. Within a
series a number is used once, ignoring case.

Each series has its own page, reached from a "Series" page in the account menu and from its comics. It lists the comics
by number and marks those in the user's collection. Numbers are sorted by their leading number when they have one ("2"
before "10") and as text otherwise. The page also says which whole numbers are missing from the collection, from 1 to
the total or, without a total, to the highest number in the catalogue.

Any user may edit a series, as for authors, and the change applies to every comic in it. Making it the same as another
series (name, form, publisher and year) is refused, not turned into a merge as for authors, because both may have the
same numbers. A series left without comics is deleted, as an author without books is.

Books keep their series as free text. Turning those texts into records would mean guessing which spellings are the same
series, for little gain; books can move to series records later if it proves useful.

## Codes and barcodes

A volume's ISBN follows the rules in "[ISBNs](books.md#isbns)" and is unique among comics. Since books are in another
table, the database cannot also keep it unique across the two: the app checks both when either is saved, and refuses an
ISBN the other has, with a link to it. Two people saving the same ISBN at the same moment, one as a book and one as a
comic, could still both succeed; this is accepted, and an admin deletes the wrong one.

An issue is identified by its series and number, and its barcode only helps to find it. A serial's code cannot identify
it: an add-on that carries the month comes back every year, so two different issues can have the same code. An issue's
barcode is therefore stored apart from the ISBN and need not be unique, while magazines catalogued as books keep the
rule in "[Serials (ISSN)](books.md#serials-issn)". When a barcode is already among the comics, the form shows the issues
that have it and lets the user pick one or go on adding another.

The barcode is either a serial's, entered in any of the forms accepted for magazines, or a UPC, which comics imported
from the United States usually carry. A UPC is 12 digits with a check digit, and is stored as the EAN-13 it equals, with
a 0 before it, then its add-on of 2 or 5 digits, if any. A UPC is accepted for issues only, and the field for books goes
on refusing it. "Scan" reads both, with the limits on add-ons it has for magazines.

"Look up" works for volumes, by ISBN, as it does for books, and leaves the roles and the series to the user. Issues are
filled in by hand. No online service for issues is used in the first version: it would be one more outside dependency,
and would have to be asked by series and number rather than by code. It can be added later without changing the schema.

## Lists and collection

Comics have their own pages, beside those of books: the catalogue of comics at `/comics` and the user's own at
`/comics/collection`, both linked from the account menu. A single list of books and comics would have to merge two
tables for every search, order and page. The first page after login stays the collection of books.

The permissions are those of books: every user adds and edits, and only admins delete, once the comic is in nobody's
collection. Copies, the read mark and the score work in the same way. A collection holds both books and comics, so users
who share one share its comics too, and linking, unlinking or copying a collection covers both.

The lists work like those of books: one search box, pages of 10, 50 or 100, order by title, author or date added, and
read-only copies offline. A row shows the series and number, and the comic's own title if it has one. The search looks
in titles, series' names, authors' names, ISBNs and barcodes, so "Dylan Dog" finds every issue, even those with a title
of their own. The order by title is by series, then number, with a comic that stands alone placed by its title.

An author's name leads to their comics from the lists of comics, and to their books from those of books. The authors
page counts both.

The comics' pages have their own "+" button and form, since the fields differ from a book's. After a comic is added, the
form offers to add the next one, with the series, the publisher and the people kept and the next number proposed.
Everything works without JavaScript, as elsewhere.

## Storage

Comics have a table of their own, `COMICS`, rather than being rows of `BOOKS` with a kind. Books stay as they are, with
their columns, constraints and queries, and a comic has only columns that mean something for it. The price is that the
collection, the read mark and score, the categories and the lists exist twice; the code should share what is the same,
such as the lists' state and templates.

`COMICS` holds the form (`ISSUE` or `VOLUME`), the series and the number, the title, the ISBN, the barcode, the
publisher, the year, the plot and the date added. The title may be NULL, but not when there is no series. An issue must
have a series, and a comic with a series must have a number, which a check constraint enforces; the series and number
together are unique. Requiring both also avoids a difference between the databases: with only one of the two columns
NULL, Firebird compares the other and refuses a second row, while PostgreSQL finds no duplicate. `SERIES` holds the
series.

`COMIC_AUTHORS` links a comic to its people, in order, and `COMIC_AUTHOR_ROLES` has a row for each role of each of them.
The people are the existing `AUTHORS`, so an author is deleted only when neither a book nor a comic uses them, and
renaming or merging one applies to both. `COMIC_CATEGORIES` holds the categories, and the suggestions come from those of
books and comics together.

`COLLECTION_COMICS` holds the comics of a collection and their copies, referencing the same `COLLECTIONS` as books, and
`USER_COMICS` holds each user's read mark and score. The search has functions of its own, as the book lists' has, one
for each database.

All this is an Alembic revision that only adds tables, so the previous release's code goes on working on the new schema,
without showing comics. That code may still run for a moment during an upgrade, and must not lose comics it does not
know: the foreign keys from `COMIC_AUTHORS` to `AUTHORS` and from `COLLECTION_COMICS` to `COLLECTIONS` do not cascade,
so deleting an author or a collection that has comics is refused.

## CSV import and export

Comics have their own CSV file, exported and imported from the same card of the account page, so the file for books does
not change. Its columns are `series`, `series_year`, `form` (`issue` or `volume`), `number`, `title`, `authors`, `isbn`,
`barcode`, `publisher`, `year`, `plot`, `categories`, `copies`, `read` and `score`. An import needs a header with
`form`, and either `series` or `title`; the other rules are those of the books' file, limits included.

Authors carry their roles in brackets, as in "Tiziano Sclavi (writer), Angelo Stano (artist/cover artist)". A comic in a
series is matched to the catalogue by its series (name, form, publisher and year) and number, and a volume that stands
alone by ISBN or by title and authors, as a book is. A new series is created when none matches.

## Books that are comics

Comics already catalogued as books become comics by hand, one at a time, from the book's dialog. Only admins can do it,
because it takes the book out of the catalogue. The form proposes the book's series and volume as the comic's series and
number, and a serial's code moves to the barcode. Nothing is converted automatically, since the catalogue does not say
which books are comics.

In one transaction the comic is created, the copies in every collection and every user's read mark and score move to it,
and the book is deleted. The old address of the book then answers 404. There is no way back in the first version: a book
moved by mistake is added again by hand, and the dialog says so before asking for confirmation.

## Left out of the first version

Cover images, the condition and value of a copy, and loans are left out, as is telling apart the variant covers of an
issue: they are copies of the same comic.
