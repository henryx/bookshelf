# Comics

This document is a draft. Nothing in it is built: it proposes what a comics feature should do, for the decisions under
"Open decisions" to be settled before any work starts. Until then a comic can be catalogued only as a book, with the
fields described in "[Books](books.md)".

## What a comic is

Comics reach a library in two forms. A volume (a graphic novel, a manga volume, a collected edition) is published like a
book and usually has an ISBN. An issue is a number of a periodical, sold at newsstands or in comic shops, and has an ISSN
barcode, another product barcode or no code at all. Both should be catalogued as comics, and the user should say which of
the two they are adding.

What sets comics apart from books is the series. Most books stand alone, while most comics are one number of a long run,
and their owner wants to know which numbers they have and which they miss. The series is therefore the centre of this
document, where for books it is only a line of text.

## What a comic records

A comic should have a series or a title, at least one of the two, since many issues have no title of their own. It should
also have a number, free text like a book's volume, because numbers such as "0", "12 bis" or "Annual 3" exist. The
publisher, the year, the plot and the categories should follow the same rules as for books.

The people who made a comic have different roles: writer, artist, and often inker, colourist, letterer or cover artist.
Each should be an author record, shared with books, with the role recorded on the link between the author and the comic.
One person may have several roles on the same comic. An author's page would then show both their books and their comics.

## Series

A series should be a record of its own, with a name, a publisher and optionally the year it started, because different
series can share a name (a relaunch, or a translated edition by another publisher). Renaming a series should change it for
every comic in it, as renaming an author does for books.

A series should have its own page, listing its comics by number and marking those in the user's collection. Numbers are
free text, so they should be sorted by their leading number when they have one ("2" before "10") and as text otherwise.
When the total of a finished series is known, the page should also say which whole numbers are missing from the
collection.

## Codes and barcodes

A volume's ISBN should follow the rules in "[ISBNs](books.md#isbns)", and an issue's ISSN those in "[Serials
(ISSN)](books.md#serials-issn)", scanning included. One of those rules does not suit comics: a serial's code is unique
in the catalogue, but an add-on that carries the month comes back every year, so two different issues can have the same
code. For comics the series and the number should identify an issue, and the code should only help to find it.

Comics imported from the United States usually carry a UPC barcode, which the ISBN field refuses today. Whether to accept
it is an open decision. "Look up" should work for volumes, by ISBN, as it does for books; issues should be filled in by
hand.

## Lists and collection

The catalogue of comics should be shared like that of books, with the same permissions: every user adds and edits, and
only admins delete, once the comic is in nobody's collection. Each user should have comics in their collection with
copies, a read mark and a score, and a shared collection should share its comics too.

Adding several numbers of a series one by one would be slow, so the form should keep the series, the publisher and the
people after a comic is added, and propose the next number. Everything should work without JavaScript, as elsewhere.

## Open decisions

The first decision, which most of the others depend on, is where comics are stored. They could be rows of `BOOKS` with a
kind, so that search, collections, scores and the CSV files keep working with small changes, at the price of a table
where some columns make sense for one kind only. Or they could have tables of their own, which keeps books untouched but
repeats the collection, the score and the lists. The first is the proposal, as the smaller change. Either needs an
Alembic revision compatible with the previous release's code.

If comics share the table, it remains to be decided whether they also share the lists, with a filter by kind, or have
separate pages in the account menu; how the unique code is relaxed for comic issues; and whether books should use the new
series records too, or keep their free text.

It is also open which roles to offer (a fixed list, or free text with suggestions), whether to accept UPC barcodes,
whether an online service for comic issues is worth adding, and whether the CSV files carry comics in the same columns
or in a file of their own. Finally, comics already catalogued as books need a way to become comics, by hand from the
book's dialog or not at all.

Cover images, the condition and value of a copy, and loans are proposed to stay out of the first version.
