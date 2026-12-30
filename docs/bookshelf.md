# Bookshelf

Bookshelf is a web application for managing a library of books. This document describes what it does and records the
decisions behind it.

# Features

## General

The frontend is built with the HTMX library and works as a PWA, so that it can be installed on mobile devices.

### Database

The database is Firebird or, from 1.5.0, PostgreSQL 18 or newer. Each deployment uses one of them, chosen with
`APP_DB_BACKEND` (Firebird by default). Both run the same schema, models and tests, and what they write differently is
kept in one place: `bookshelf/db/sql.py` for queries, and per-backend DDL and functions in `bookshelf/db/`. PostgreSQL
must be 18 or newer because the case-insensitive collation the schema uses works with LIKE only from that version.

Data access uses the SQLAlchemy ORM, through `sqlalchemy-firebird` on `firebird-driver`, or through psycopg 3. This has
been so since 1.5.0; before, queries were literal SQL. Models return plain dataclasses, never ORM objects.

Searching the book and author lists differs by database, each doing what it does best. Firebird finds the text as typed
inside the title, an author's name or the ISBN. PostgreSQL uses its full-text search: each word of the text, stemmed
(`APP_SEARCH_LANGUAGE`, English by default, so "runs" finds "running"), must start a word of the title or of the
authors' names, in any order, while ISBNs still match their digits anywhere. On both databases, suggestions start with
the typed text.

The schema is made by Alembic migrations, applied by `init-db`, which also creates or replaces the PSQL functions behind
the book lists' search (`BOOK_MATCHES` or `MATCHING_BOOKS`) and is safe to rerun. Tables are created with their columns
only, and every constraint is added separately with a name of our own (`PK_USERS`, `UQ_USERS_EMAIL`, …) instead of one
Firebird generates. The 1.0.0 schema is frozen as revision `0001`; every change since is a new revision, and a released
revision is never changed. Databases from before 1.5.0, whose upgrade steps recorded a `SCHEMA_VERSION`, are stamped with
the matching revision (see README, "Schema changes").

### Responses and security headers

Every response carries security headers. A Content-Security-Policy allows only the app's own scripts, styles, fonts and
images (no inline code, no plugins, and forms posting only to the app) and forbids frames, which
`X-Frame-Options: DENY` does for older browsers. With them go `X-Content-Type-Options: nosniff`,
`Referrer-Policy: same-origin` and a `Permissions-Policy` that gives the camera, needed for the barcode scan, only to the
app's own pages, and allows no microphone or geolocation. As a result no other site can frame a page (clickjacking), and
pages must not use inline `<script>`, `<style>` or `style=""`. For the same reason htmx's own inline indicator styles are
turned off (`includeIndicatorStyles`), and their rules are in `style.css`. HSTS is set by the HTTPS proxy, not by the app.

Pages and htmx fragments are sent with `Cache-Control: no-store`. Otherwise the browser would show a private page again
when going back after a logout (`no-cache` does not stop Chrome's back/forward cache), or a fragment instead of the page
with the same URL. The price is that going back asks the server again. Static files are kept and revalidated
(`no-cache`), and the service worker's offline copies are not concerned.

A query string or form containing a NUL character, which PostgreSQL refuses in text, gets a 400 with a message, before
any route runs and on either database. The character is not dropped, because that would silently change what was sent (a
password, for example).

### JavaScript and accessibility

The app's JavaScript is plain scripts in `static/js/`, one per feature (errors, dialogs, rows, suggestions, the menu,
barcode scanning, offline), with no build step or modules. Each is an IIFE that adds listeners on `document`, and none
uses another's code. `base.html` loads them deferred, after htmx, in a fixed order, which is also the order their
listeners run in: `errors.js` comes first, so that a new request clears the error banner before the others see it. A new
script goes in that list and in the service worker's `PRECACHE`, whose cache name changes with it. Every page works
without these scripts, and each section below says what happens without JavaScript.

For accessibility (WCAG), controls such as the form fields' borders (`--field-border`) and the unscored stars have 3:1
contrast against the page in both themes, which browser tests check. A field's errors have ids that its
`aria-describedby` names, and the field is `aria-invalid`, so screen readers read the errors with it; `js/errors.js`
focuses the first invalid field of a form that htmx swaps in. The top bar starts with a skip link (see "Account menu").

### Installation and offline use

`static/manifest.webmanifest`, with its icons in `static/icons/`, makes the app installable. The service worker
(`static/sw.js`) is served at `/sw.js`, so its scope is the whole app; like `/offline`, it needs no login and is served
before setup is done. The worker always goes to the network first and uses the cache only as a fallback when the server
cannot be reached, so a deploy is seen at once.

Offline, the collection (`/`) and the catalogue (`/catalogue`) are shown read-only, as they were last seen online. The
worker marks the saved copy (`<body data-offline="<date>">`), and `js/offline.js` shows its date, disables its forms,
stops htmx requests and reloads the page when the connection is back. Other pages show `/offline`.

The saved lists belong to one user. They are deleted when `/login`, `/logout` or `/setup` is posted, when
`/login/google` is opened, and when a list loaded online redirects, which means the session has ended. Pages that change
data are never cached, and nothing can be changed offline or queued for later, since a shared catalogue edited offline
would need conflict handling.

## Authentication

### Technical details

Users log in with an email and a password, stored in a database table called `USERS`. The password is hashed with
Argon2id using a random per-password salt (`argon2-cffi`'s `PasswordHasher`, for example); the salt and the parameters
are stored inside the hash string, so no separate salt column is needed. A user has one of two roles, regular or admin,
held in the `ROLE` column as `REGULAR` or `ADMIN` and enforced by a `CHECK` constraint. The admin role allows
administrative operations such as adding or deleting users.

A user logs in either locally, with their password (`AUTH_METHOD` `LOCAL`, the default), or with their Google account
(`GOOGLE`), and in that case has no password: `PASSWORD_HASH` is NULL, and `CHK_USERS_CREDENTIALS` keeps the two
consistent. Google login uses OpenID Connect (Authlib) and asks only for the `openid email` scope. There is no sign-up: a
Google account logs in only as a Google user that an admin created. Its first login matches the user's email, which
Google must have verified, and stores the Google account's ID (`GOOGLE_SUBJECT`, Google's `sub`, unique). Later logins
match that ID, so a different Google account that later gets the same email, such as a recreated Workspace account,
cannot take the user over.

Only admins can switch a user's way of logging in, from the admin area or the CLI. Switching clears the Google ID and ends
the user's sessions, because the session ID is built from the password hash or, for a Google user, from their Google ID.
All this was added by upgrade step 1 (1.2.0), now revision `0002`; users from before log in locally, as they did. When
Google refuses the login, cannot be reached, takes more than 5 seconds to answer a request or sends an invalid answer, the
login page says that the login failed, and the cause is logged.

A user also has an optional name and surname (columns `NAME` and `SURNAME`), shown in the top bar and the admin area.
Either may be missing. Empty fields are stored as NULL, and the database keeps the given ones trimmed and non-blank
(`CHK_USERS_NAME`, `CHK_USERS_SURNAME`). Each is up to 127 characters, like an author's.

### Login page

A user who opens the webapp for the first time sees the login page. If the email and password are correct, the user's
collection is shown (see "Your collection"); otherwise the login page shows an error. A persistent cookie then lets the
user move around the webapp without logging in again, until it expires or the user logs out, after which the next page
shown is the login page.

#### Sessions

The persistent login cookie lasts 30 days, and cookies are `Secure`, `HttpOnly` and `SameSite=Lax`. Each login opens a
session, a row of `USER_SESSIONS` whose ID its cookies carry and which is checked on every request. Logging out deletes
the row, so a copy of the cookies stops working too, while the user's other devices stay logged in. A session also ends on
the server 30 days after its login: Flask-Login's cookie holds no date, so a copy would otherwise work until the password
changed. Logging in deletes the user's expired sessions, so the table needs no periodic clean-up. Cookies from releases
without sessions (up to 1.7.0) are refused, so everyone logs in once more after the upgrade.

Locking a user, or resetting their password, ends their open sessions on the next request, including the persistent login
cookie.

#### Emails and passwords

Email addresses are case-insensitive: they are stored lowercase and trimmed, and are unique. The database enforces both
(`UNIQUE` on `EMAIL`, plus the `CHK_USERS_EMAIL_NORMALISED` check), so even rows written outside the app cannot create two
accounts that differ only in case or spaces. A user's email cannot be changed. Since the email is the login, an account
with a wrong or invalid one is deleted (`delete-user`) and created again with the right one.

Emails must be valid addresses, both on the login form and when creating users with `create-user` or `create-admin`, so
that every account created can log in. They are checked with `email-validator`, without a DNS lookup; reserved and
LAN-style domains such as `user@bookshelf.local` or `user@nas` are rejected, and spaces around the email are ignored. An
invalid email on the login form is refused before the credentials are checked, so it is neither counted as a failed login
nor logged. The other CLI commands accept any email, so older accounts can still be managed.

New passwords must be at least 12 characters long. That is the only rule (no character classes, no maximum, spaces
allowed), since length is what makes a password hard to guess. The length can be raised with `APP_MIN_PASSWORD_LENGTH`,
for example to 15, the NIST SP 800-63B minimum for a password used alone, but not lowered: a value below 12, or one that
is not a number, stops the app and the CLI from starting. The rule applies wherever a password is set, in the setup wizard
and in the `create-admin`, `create-user` and `reset-user-password` commands, which ask again until the password is long
enough. The model (`create_user`, `set_password`) enforces it too: callers pass the configured length, and a caller that
omits it still gets 12, so no code path can go below the floor. Login does not check the length, so existing shorter
passwords keep working until they are reset.

The name and surname are optional everywhere. The setup wizard and the CLI (`create-admin`, `create-user`) do not ask for
them; users fill them in from their account page, or an admin does from the admin area.

#### Failed logins

A wrong password, an unknown email and a locked account all show the same error, "Invalid email or password", so the page
does not reveal which accounts exist. Failed and blocked logins are logged with the email and the client IP, just as the
CLI logs emails for every admin operation. Only valid emails reach the log, so a password typed into the email field is
not logged.

Failed logins are limited per email and client IP together, and per IP. After 5 failed logins for an email from one IP
within 15 minutes, that IP's logins for that email are refused ("Too many failed login attempts"); after 20 failed logins
from one IP across all emails, all logins from that IP are refused. Blocks last until the failures are older than 15
minutes. These three numbers are defaults, configurable with `APP_LOGIN_MAX_FAILURES`, `APP_LOGIN_MAX_IP_FAILURES` and
`APP_LOGIN_BLOCK_MINUTES` (see README). The CLI is not limited.

Because the email limit is per IP, an attacker cannot lock the real user out: their failures block only their own IP. The
trade-off is that an attacker using many IPs gets 5 guesses per IP per account, though Argon2 hashing keeps each guess
slow. Unknown emails are limited the same way, so a block does not reveal which accounts exist. Each attempt is recorded
as a failure before its password is checked, so attempts sent at the same moment count each other and no more than the
limit get through. Refused attempts are not counted, and a successful login clears that email's failures from that IP.

Failures are stored in the `LOGIN_FAILURES` table with the client IP; behind a reverse proxy this needs
`APP_TRUSTED_PROXIES`, or every client shares the proxy's IP. An IPv6 address is counted, and stored, as its /64 network
(`2001:db8:1:2::/64`), because one client has all of a /64 and could use a new address for each guess. Clients of the same
network therefore share the limits, as those behind one IPv4 address do. An IPv4 client seen as IPv6
(`::ffff:192.0.2.1`) is counted as its IPv4 address.

`LOGIN_FAILURES` has no primary key. Its `ID` references the user the failed email belongs to (`FK_LOGIN_FAILURES_USER`,
`ON DELETE CASCADE`, so deleting a user deletes their failures) and is NULL for an unknown email, which is still recorded
so that a block does not reveal which accounts exist. Without a per-attempt key, a refused attempt removes its row by
deleting one row with the same email, IP and time; such rows are indistinguishable, so it does not matter which.
Concurrent refused attempts may pick the same row: Firebird fails all but one with an update conflict, and those retry (up
to 10 times) and then see the row gone.

Expired failures, those older than the block window, are deleted in two places. Each login attempt deletes only the
expired failures of its own email and IP, because deleting every expired row on each attempt made concurrent logins delete
the same rows, and Firebird failed all but one with an update conflict, which gave the user an error page. This leaves
behind the rows of an email and IP that never try again, so the `prune-login-failures` CLI command deletes all expired
failures. It is meant to run periodically, for example hourly from cron; without it the table only grows. Like `init-db`,
it needs no admin credentials, since it removes only rows that no longer count. Concurrent attempts for the same email and
IP, or a prune run at the same moment as a login, can still delete the same rows. These deletes are read committed and
wait for each other, and one that meets an update conflict on Firebird is run again (up to 10 times), then seeing the rows
gone.

### First run

When the database has no schema (no `USERS` table) or no admin, every request except those for static files is redirected
to a setup wizard (`/setup`). The wizard asks for the setup token, an email and a password (entered twice), creates any
missing schema (`init_db`), creates the admin and logs them in, on their (empty) collection. Once an admin exists, the
wizard returns 404. It also appears when the schema exists but no admin does, for example when `init-db` was run but not
`create-admin`, since the app cannot be used from the web without an admin.

The setup token keeps a visitor who reaches the app before its operator from making themselves admin. It is derived from
`APP_SECRET_KEY` (HMAC-SHA256, 20 base32 characters in groups of five), so every worker and pod asks for the same one with
no state to share. Each process logs it, as a warning, the first time it serves the wizard, and `flask setup-token` shows
it. Case, spaces and dashes are ignored when it is typed. A wrong token is refused before anything is written, and is
logged with the client's IP: the first in each process as a warning and the others at debug level, so guessing cannot
flood the log. The token stays the same while the secret key does, but it is good for nothing once an admin exists. The
CLI (`init-db`, `create-admin`) stays available.

The check for a finished setup runs on requests, not when the app starts, because every gunicorn worker must notice when
setup is done, and CLI commands should not query the database just to start. Each process caches "setup done" once it has
seen an admin, so after setup the check costs nothing.

The wizard checks again for an admin just before creating one, and sends the visitor to the login page if another visitor
finished first. As with `create-admin`, two submissions at the very same moment can still both succeed and leave two
admins, which is accepted for the same reason (see "Admin area"). The email follows the login form's rules, and one that
already belongs to a (regular) user is refused.

### Admin area

The admin area, built at `/admin/users`, is where admins manage the people who can use Bookshelf. Only admins can open it:
a visitor who is not logged in is sent to the login page, and a regular user is refused.

From there an admin can see every user, with their email, name, role, status and last login, and create new ones. They can
set or change a user's name and surname, make a user an admin or an admin a regular user again, lock a user so they can no
longer log in, and unlock them. They can set a new password for a user; there is no email, so the admin chooses it and
tells the user. They choose whether a user logs in with a password or with Google, when creating them or later, though not
for their own account, since a Google login that is not set up would lock them out. Finally, they can delete a user for
good, copy a user's collection into another user's, and have users share a collection.

**Opening it.** When an admin is logged in, the account menu in the top bar (see "Account menu") has an "Admin" link;
other users do not see it. It opens the users list: a table with each user's email, name and surname, role (regular or
admin), how they log in, status (active or locked) and last login. The last login is the date and time (to the minute, in
UTC) of their last successful login, with a password or Google, or "Never"; failed and refused logins do not count. The
time is the app's clock in UTC, so it reads the same whatever the database server's time zone (Firebird 3 has none). A
"Linked" label beside the email marks the users who share their collection with another.

**Editing a user.** Clicking an email opens the user's details in a modal dialog over the list. The email is shown but
cannot be changed: it is the login, so a wrong email means deleting the user and creating them again. The name and
surname, the role, the lock and a new password (typed twice; left empty, the current one is kept) are editable. Save
applies the changes together, and only if every field is valid; otherwise the dialog stays open, shows what is wrong and
changes nothing. Closing the dialog discards unsaved changes.

**Deleting a user.** The details dialog has a Delete button, which asks for confirmation.

**Copying a collection.** The details dialog also has a "Copy collection" form, where the admin chooses another user and
what happens to the books that user already has, then confirms. The copied books keep how many copies the first user owns,
and start unread and without a score: what someone has read, and what they think of it, is their own. The books the other
user already has keep their score, and the first user's collection does not change.

For the books the other user already has, the admin has three choices. *Keep theirs*, the default, adds only the books they
lack and leaves theirs as they are, so copying twice changes nothing. *Add these copies to theirs* makes their copies of a
book both have the sum of the two, up to 999 (the most a form takes). *Replace their whole collection* removes their books
first, so their collection becomes a copy of this one.

The list then reloads saying what changed ("2 books added, 1 book removed"), and the copy is logged with the admin who
made it. A collection cannot be copied to its own user, nor to one who shares it, and neither is offered. The copy is one
transaction: all of it or nothing. If the other user adds one of the books at the same moment, it is run again and treats
that book as one they already have.

**Sharing a collection.** The details dialog has a "Shared collection" form. For a user with a collection of their own,
the admin picks another user and confirms: the user's books are merged into the other's collection, which both then share
(see "Your collection" for what that means), and the list reloads saying what changed ("1 book added, 2 with more
copies"). For a user who shares a collection, the form names who with, and "Unlink", confirmed too, gives them an empty
collection again while the books stay with the others. Only admins link and unlink, and on the web only.

**Creating a user.** A "Create user" button, on the right of the "Users" heading, opens a dialog asking for the email, the
name and surname (optional) and the password (typed twice). New users are regular users; an admin makes them admins from
their details.

**Rules.** Emails and passwords follow the rules used everywhere else: a valid email not used by another user, and a
password of at least `APP_MIN_PASSWORD_LENGTH` characters (12 by default). An admin cannot demote, lock or delete their
own account, so at least one active admin always remains; they may change their own password and stay logged in. Deleting
or demoting an admin is also refused when no other admin would remain ("… is the only admin left"), which only two admins
removing each other at the same moment could otherwise cause.

**Effects.** Changes apply from the user's next request: a locked user, or one whose password changed, is logged out on
every device, "remember me" cookie included, and a demoted admin loses the admin area. After a save, a creation or a
deletion the list reloads with a confirmation message, and the change is logged with the admin who made it.

**How it works.** Regular users get a 403 rather than a redirect. The user is reloaded from the database on every request,
which is what makes locking, demotion and password changes take effect at once. Save writes role, lock and password in one
transaction, after all fields are validated. An admin's own details show role and status as text and have no Delete
button, and requests that would demote, lock or delete their own account are refused anyway; changing their own password
renews their session. An error from the server, or no answer at all, closes any open dialog, so the error banner is not
hidden behind it. Without JavaScript the admin area still works: an email link opens the details as a page
(`/admin/users/<id>`), and a create form posted with errors comes back with its dialog already open.

**Known limitations.** Unlike the CLI, the admin area does not ask for the admin's password again before a change; it
relies on the login session and CSRF protection. The delete confirmation comes from htmx, so without JavaScript a user is
deleted without asking; htmx is vendored with the app, so in practice it is always loaded.

Most of these operations are also available as CLI commands (see README):

| Operation | CLI command |
|---|---|
| Create the first admin | `create-admin` (no admin credentials needed; refused once any admin exists, locked or not) |
| Create a regular user | `create-user` |
| List users | `list-users` (with each user's last login, in UTC, as in the admin area) |
| Promote / demote a user | `promote-user`, `demote-user` |
| Reset a password | `reset-user-password` (the admin sets the new password; no email is available) |
| Lock / unlock a user | `lock-user`, `unlock-user` |
| Delete a user | `delete-user` (asks for confirmation) |
| Set a user's name and surname | none: web only (the admin area, or the user's account page) |
| Share a user's collection, or stop | none: web only |
| Copy a user's collection to another user | `copy-collection` (`--mode keep`, `add` or `replace`; `replace` asks for confirmation) |

Every CLI operation in the table except `create-admin` requires valid admin credentials (correct password, `ADMIN` role,
not locked) and is logged with the admin who performed it. An admin cannot lock, demote or delete their own account.

Because every admin operation needs an active (not locked) admin, and no admin can lock, demote or delete themselves, the
admin performing an operation always remains an active admin. Two admins removing each other at the same moment, from the
CLI or the admin area, could still both succeed and leave no admin, and the next process would then open the setup wizard
to anyone (see "First run"). So deleting or demoting an admin first updates the other admins' rows, unchanged, inside its
transaction: two such removals at once conflict, and one fails with an error instead of both succeeding. With no other
admin left it is refused (`LastAdminError`).

One limitation remains: two `create-admin` runs at the same moment can both find no admin and both succeed, leaving two
admins. Firebird 3 cannot enforce "only one admin" with a constraint, and `create-admin` is run by hand once at setup, so
this is accepted rather than guarded with an extra table.

### Account menu

The upper right corner of the top bar, on every page after login, shows who is logged in: their name and surname (or their
email, without a name) next to a round avatar with their initials (or the email's first letter). Initials are the first
letters of the name and the surname that are given, in upper case. On a phone only the avatar is shown. Clicking it opens
a menu with the name and the email, "Your account", "Your collection", "Catalogue" (the main page), "Authors", "Admin"
(admins only) and "Log out". The "Bookshelf" title on the left leads to the first page, the user's collection.

The menu is a `<details>` element, so it opens and closes without JavaScript; with JavaScript a click elsewhere or Escape
also closes it.

The top bar starts with a "Skip to content" link (WCAG 2.4.1), hidden above the page until the first Tab brings it down.
It leads to the page's `<main>` or, on the collection, the catalogue and the authors, to their search, which sits in the
hero after the bar and would otherwise be skipped too. Pages without the top bar (login, setup, errors) have nothing to
skip and no link.

### Your account

On this page, at `/account`, every user can change their own name and surname, and their password. The email is shown but
cannot be changed (see "Login page"). Save applies the changes together, and only if every field is valid; emptying the
name or the surname clears it. Under the form, the user exports their collection to CSV or imports a CSV file into it (see
"Collection CSV import and export").

A new password needs the current one, so a session left open on a shared device cannot be used to take the account over. A
wrong current password is refused and logged, and counts towards the login limits of the email and IP (see "Login page"),
so a stolen session cannot guess it without limit: over them the change is refused (429) even with the right password. A
right one clears the email's failures from that IP, as a login does. Changing the password ends the user's sessions on
other devices ("remember me" cookie included), like an admin's reset, but keeps this one, so the user stays logged in.

Role and lock state are not on this page, and saving it never changes them, even if an admin changes them in the meantime.

### Collection CSV import and export

Each user exports and imports only their own collection, with "Export CSV" (`/account/export`) and "Import"
(`/account/import`) in a "Your collection as CSV" card under the account form. They are in the account area rather than on
the collection page because they are occasional tasks on the whole collection, while the collection page stays the list.

#### File format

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

#### Importing a file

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

#### Known limitations

A new author with a multi-word surname is split at the last word, so "Ursula K. Le Guin" becomes surname "Guin", name
"Ursula K. Le"; this is fixed afterwards by renaming the author (see "Authors"). Matching without an ISBN is exact on
title and authors, so a different spelling adds another catalogue book. The import does not update the catalogue fields of
the books it matches.

## Books

Books live in the tables `BOOKS`, `AUTHORS`, `BOOK_AUTHORS`, `BOOK_CATEGORIES`, `COLLECTIONS`, `COLLECTION_ITEMS` and
`USER_BOOKS`, created by `init-db`. They can be listed (see "Main page" and "One author's books"), added (see "Adding a
book"), edited in every field but the title (see "Editing a book"), kept in a collection (see "Your collection") and
deleted by admins (see "Deleting a book"). Authors are listed and renamed on their own page (see "Authors").

### Catalogue and collections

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

Some things are left out of the first version. Loans (who borrowed a book and when it is due back) are not tracked, nor are
other reading statuses (to read, reading), and books have no cover images.

Books are entered by hand, or filled in from an online service by their ISBN, typed or scanned from the barcode with the
phone camera (see "Adding a book"). Each user's collection can also be exported to a CSV file, and a CSV file imported
into it (see "Collection CSV import and export").

### What a book records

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
of the ones already used, and belong to one series. Categories, which replaced the earlier free tags, are stored as text on
each book (`BOOK_CATEGORIES`), with no list of their own: a category exists while a book has it. The series is free text on
each book too ("Discworld"), ignoring case like the publisher, with no list of its own. The volume is the book's place in
it, also free text ("2", "II", "3/4"), since volumes are numbered in many ways. There are no shelf locations, and books
have no language.

Titles, publishers, author names and surnames, and categories ignore case when compared and sorted ("Sci-fi" and "sci-fi"
are one category), but not accents ("Citta" and "Città" differ). All are trimmed, and titles, surnames and categories
cannot be blank. Empty optional fields (publisher, series, volume, plot, …) are stored as NULL.

Titles, publishers and series are up to 255 characters, author names and surnames up to 127 each, volumes up to 32,
categories up to 64 and plots up to 4000. Names and surnames are limited to 127 because the unique index on both must fit
Firebird's index key limit (8 KB pages).

### ISBNs

A book whose ISBN is already in the catalogue is refused. Any number of books may have no ISBN, and books with the same
title and authors are allowed. ISBNs are stored as 13 digits: hyphens and spaces are removed and an ISBN-10 is converted
to its ISBN-13, so the same book typed either way is caught as a duplicate.

Wherever an ISBN is entered (the add and edit forms, the CSV import), it tolerates what spreadsheets and copying do to it
(`normalise_isbn`). Invisible characters (zero-width spaces, byte order marks, any Unicode format character) are dropped,
and a leading `'` (kept as text) or a trailing `.0` or `,0` (saved as a number) is taken off. An ISBN in scientific
notation ("9.78044E+12") has lost digits that a spreadsheet dropped, so it is refused with a message saying so
(`IsbnLostDigitsError`) rather than "Not a valid ISBN".

### Serials (ISSN)

Magazines, journals and other serials have an ISSN instead of an ISBN, and are catalogued by it in the same field ("ISBN or
ISSN").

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

### Adding a book

A round "+" button floats over the bottom-right corner of the main page and of "Your collection". It opens a dialog with
the book's fields and the number of copies the user owns (1 by default). "Add book" saves the book to the catalogue and to
the user's collection, and the page it was opened from reloads with a confirmation. Without JavaScript the button opens
the same form as a page (`/books/new`, or `/books/new?list=collection` from the collection).

Publisher and year share a row, and so do series and volume; the year and volume fields are narrow. The publication year
is between 1 and 9999, and copies between 1 and 999.

#### Authors and categories

Each author is a row of two fields, name and surname, in order. The first row has a "+" button that adds a row, and each
added row has a "−" button that removes it. Without JavaScript these buttons submit the form, and the server shows it again
with the row added or removed, saving nothing. The surname is required in a row with a name, while the name may be left
empty, and empty rows are skipped. The same author (name and surname, ignoring case) cannot be listed twice: the repeated
row is marked and nothing is saved.

An author whose name and surname match an existing one (ignoring case) is that author, keeping its existing spelling. This
holds even when someone else adds the same new author while the book is being saved: the book uses theirs. For this a book
is saved in its own read-committed transaction, because in the request's snapshot transaction neither the lookup nor the
foreign key check would see an author committed after it started, and the save would fail.

Categories are rows of one field that work like the authors': the first has a "+" button that adds a row and the others a
"−" button that removes theirs, and without JavaScript both submit the form and the server adds or removes the row. Blank
rows are skipped, and a category repeated (ignoring case) is kept once.

#### Suggestions

Typing in an author's name or surname field lists, under the field, up to 10 existing authors whose name (or surname)
starts with the text, ignoring case, shown as "Name Surname" (`/authors/suggestions`). Picking one fills both fields of the
row. The publisher field works the same way (`/publishers/suggestions`), suggesting up to 10 publishers already used in the
catalogue, where spellings differing only in case are one publisher; picking one fills the field. So does a category row,
with the categories already used in the catalogue (`/categories/suggestions`).

Typing a title or an ISBN suggests up to 10 catalogue books whose title (ignoring case) or ISBN starts with the text
(`/books/suggestions?field=title|isbn`). An ISBN ignores hyphens and spaces, and a whole ISBN-10 matches its ISBN-13. To
tell books apart, each suggestion shows the authors and year for a title, or the title and authors for an ISBN. Picking one
loads the book into the form (`/books/new?book=<id>`): every field is filled and read-only but the copies, and the button
becomes "Add to my collection", which adds it to the user's collection like the duplicate-ISBN offer below. If the book is
already in their collection, the form says so, with no button. "Choose another book" empties the form again.

Only picking a suggestion loads a book. Typing a whole title does not, since another book may have the same title, and a
title several catalogue books share is not loaded even when picked: its ISBN tells them apart.

Suggestions are the app's own list under the field (an ARIA combobox and listbox), not the browser's `<datalist>`. Firefox
opens a datalist's dropdown only for the options there when a key is pressed, so options arriving from the server a moment
later never showed. The list shows while the field has the focus. Up and Down move through it, Enter or a click picks, and
Escape (closing the list, not the dialog) or leaving the field closes it. Without JavaScript the fields are plain inputs,
with no suggestions.

#### Duplicate ISBNs

The ISBN must be a valid ISBN-10 or ISBN-13, check digit included, so a mistyped one is caught, and it is saved as ISBN-13;
serials have their own codes (see "Serials (ISSN)"). An ISBN already in the catalogue is refused with a message naming the
book. Under the message the form offers to add that book to the user's collection instead, with the copies typed in the
form, through a button that posts the form to the collection (without JavaScript through `formaction`). If the book is
already in their collection, the form says so, with its copies.

#### Looking up an ISBN

"Look up", next to the ISBN, fills in the form from the book's ISBN online. It asks Google Books first, which has the best
coverage, Italian editions included, and a description for the plot. If that fails to find the book it asks OPAC SBN, the
catalogue of the Italian libraries, for an Italian ISBN (978-88 or 979-12), and then Open Library, which has open data and
no quota. The server asks them (`models/books/lookup.py`), not the browser, because the Content-Security-Policy lets pages
reach only the app. Nothing is saved: the user checks the form and adds the book as usual. An ISBN already in the catalogue
is not looked up, and the form offers that book, as when adding it.

Only the fields left empty are filled (title, authors, publisher, year, plot, categories), and what the user typed stays.
Authors and categories are filled only when all their rows are empty. A notice says which fields were filled and from
where. An author given as one text is split at the last space ("Frank Herbert") or at a comma ("Herbert, Frank"), and one
word is a surname; names like "Ursula K. Le Guin" come out wrong and are fixed by hand. Google Books' description loses its
HTML. Open Library's subjects ("Large type books") are not used as categories, and it has no plot.

OPAC SBN is asked as its mobile app does (`opac.sbn.it/opacmobilegw`). This needs no credentials but is undocumented, so it
may change without notice; the lookup then says so, or goes on without it. ICCU's own API (`api.iccu.sbn.it`) needs an
account for each installation. OPAC SBN is asked for the ISBN, then for its ISBN-10, the only one many books from before
2007 have there, and of several printings the earliest is taken. It gives the title (without its credits), the main author,
the publisher and the year, but no plot; other authors are added by hand. Its data are reportedly under CC BY 3.0 IT, to be
confirmed with ICCU.

Google Books is asked with the API key `APP_GOOGLE_BOOKS_API_KEY` when it is set; without one, Google allows fewer lookups
a day. The key is sent in the `X-goog-api-key` header, not in the URL, because a failed request's error, which is logged,
shows the URL.

Each request gets 5 seconds. A service that fails (unreachable, too slow, an error or over Google's daily quota) is logged
and the next is asked; if none has the book and one failed, the form says which could not be reached, since it may have the
book. The server needs outbound HTTPS to `www.googleapis.com`, `opac.sbn.it` and `openlibrary.org`, and the ISBN is all it
sends them. A lookup can therefore take 10 seconds, or 20 for an Italian book, since OPAC SBN may be asked twice.
gunicorn's workers have 4 threads each (`APP_THREADS`), so the others go on being answered: with one thread, two lookups
held both workers of a pod, and the next page took 9 seconds.

#### Scanning a barcode

"Scan", next to "Look up", reads the barcode on the back cover with the camera. The EAN-13 of a book is its ISBN-13 (978 or
979), which fills the ISBN and is looked up as above. A serial's (977, its ISSN) fills the field too, with its add-on when
ZXing reads one, and is not looked up: a note under the field names the ISSN and asks for the issue (see "Serials
(ISSN)"). Any other barcode (a price, a product) is neither, and the dialog says so and keeps scanning. The camera stops
when the barcode is read or the dialog closed.

The browser reads the barcode itself where it can (`BarcodeDetector` with EAN-13, as in Chrome on Android). Elsewhere, as in
Firefox, ZXing does (`static/zxing/`, @zxing/library 0.23.0, Apache-2.0), vendored like htmx and loaded only the first time
Scan is used. It runs in the page, so the image never leaves the phone.

Browsers give the camera only to secure pages, so the app must be served over HTTPS (or on localhost). Without a camera to
ask for, Scan is not shown, and neither is it without JavaScript: the ISBN is typed. When a camera cannot be used (access
denied, none found, already in use), the dialog says so.

#### Known limitations

A repeated author is refused when the form is submitted, not while typing, and the suggestions still list authors already
in another row. If two authors have the same full name split differently ("Anne Marie" + "Smith" and "Anne" + "Marie
Smith"), picking either suggestion fills the row with the first one. Picking a title or ISBN needs JavaScript; without it
the form is filled by hand, and a duplicate ISBN is still caught when it is submitted.

### Editing a book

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

The ISBN can be set only while the book has none. Once a book has one, regular users see it shown, not editable. A new ISBN
follows the rules for adding a book: a valid ISBN-10 or ISBN-13, saved as ISBN-13, and refused (with a message naming the
book) if another book in the catalogue has it. Admins can correct a wrong ISBN: for them it stays a field, filled in, which
they can change under the same rules or empty to remove the ISBN. A wrong but valid ISBN would otherwise stay forever, and
also keep the real book with that ISBN out of the catalogue. The log records the old and the new ISBN.

While the book is in the user's collection the form also has "Copies you own" (between 1 and 999), saved with the book.
This is the only place copies are changed; the collection's rows show them read-only. A book not in their collection has no
copies field, and a save without one leaves the copies as they are.

Saving changes nothing else, so a save with no changes is harmless. The log records who edited which book and which fields
changed. If two users edit the same book at once, the last save wins for every field but a new ISBN, including an ISBN
corrected by admins. When a book had no ISBN, a second save setting one is refused if the first one already set it ("This
book already has an ISBN or ISSN").

#### Technical details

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

#### Known limitations

Changing only the case of an author's name ("frank herbert" to "Frank Herbert") changes nothing: the existing author is
picked, as spelled. Renaming the author (see "Authors") changes it for every book.

An author left without books is kept if a book being added at that same moment already links to it. If instead the save
deletes the author between the moment adding a book looks it up and the moment it links it, adding that book fails with the
generic error and has to be submitted again. Both need two people working on the same author within milliseconds.

### Deleting a book

Admins delete a book with the "Delete book" button in the book dialog (`POST /books/<id>/delete`). Regular users have no
button, and a request from one is refused (403).

Only a book in nobody's collection can be deleted. For a book that is in one, the dialog says so, with how many collections
hold it ("now 2"), instead of showing the button, and the book's owners remove it from their collections first. A book
added to a collection after the dialog was opened is refused when deleting, with that message in the error banner: the
database's foreign key (`FK_COLLECTION_ITEMS_BOOK`) decides, so no book in a collection is ever lost.

Deleting asks for confirmation ("Delete “Dune”? This cannot be undone.") and removes the book for good, with its author
links and categories. An author left without books is deleted too, as when editing a book. Afterwards the list the book was
deleted from comes back as it was, with a confirmation, and the deletion is logged with the admin who made it. When the
list was one author's books and that author went with the book, it comes back as the whole list instead of an author page
that no longer exists.

Technically, `delete_book` runs in its own read-committed transaction, as `update_book` does, and returns the title and the
authors it deleted (`DeletedBook`): the request's own snapshot transaction, started before the delete, would still see
them. The list's hidden fields (which list, author, search, order, page) are `_book_list_state.html`, shared by the edit
and delete forms.

As for deleting a user, the confirmation comes from htmx, so a known limitation is that without JavaScript a book is
deleted without asking. htmx is vendored with the app, so in practice it is always loaded.

## Main page

The main page, at `/catalogue`, is the book list, with a search box and the add-book button (see "Adding a book"). It is
linked as "Catalogue" from the account menu, and there is no separate dashboard page.

### The list

The list is sorted by title by default, and the user can sort it by author or by date added instead. Sorting by author uses
each book's first author (surname, then name), then the title, with books without authors last. Date added sorts newest
first.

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

One search box searches title, author and ISBN together, with no separate filters by author or category. The search ignores
case and the spaces around it. An author matches on name, surname or both ("Frank Herbert"). In ISBNs, hyphens and spaces
are ignored, and an ISBN-10 finds the book stored with the matching ISBN-13. On PostgreSQL it is a word search (see
"Database"): "herbert dune" finds Dune, but "une" finds nothing.

With htmx, typing in the search box (after a short pause), changing the order and moving between pages reload only the
list, and the address bar keeps the search, order and page so they can be bookmarked. Without JavaScript the search is a
plain form and the page links are plain links.

The search condition lives in one place, the `BOOK_MATCHES` PSQL function (`bookshelf/db/schema/functions.py`, created or
replaced by `init_db`), called by every list and count query of the catalogue and the collection that has a search text or
an author. Without either every book matches, so the condition is left out. On PostgreSQL it is `MATCHING_BOOKS`, one query
for all the matching books, so the search text is parsed once and not for every book. A stored `tsvector` with a GIN index
would be faster still on large catalogues, but needs triggers on three tables and a rebuild when `APP_SEARCH_LANGUAGE`
changes.

Each list query also counts the books: with a search by `COUNT(*) OVER ()`, so a page is one scan; without one by a
subquery, so PostgreSQL can read just the page from the index on the title or the date added. The separate count query runs
only for a page past the last, to find the last one.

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

By title or date added, Firebird sorts every book for each page, because the order ends with `ID`, which the indexes do not
have (PostgreSQL reads them and sorts only the ties). This is only worth fixing from about 20,000 books. The place to start
is then an index on `(TITLE, ID)`, for Firebird only, which takes page 1 at 50,000 books from 255 to 41 ms on Firebird 3
and from 188 to 19 ms on 5; pages deep in the list gain less.

By author, both databases look up the first author of every book, which no index can avoid: it would need the author's name
stored on the book.

PostgreSQL's search stores no `tsvector`, as said above. `MATCHING_BOOKS` takes about 40 ms with 5,000 books, so the
triggers are only worth it for far larger catalogues.

A collection's pages depend on its own size, not the catalogue's: 2 to 7 ms by title with 500 books.

## Your collection

This is the first page, at `/`, shown after login and by the "Bookshelf" title, and also linked from the account menu. It
holds the books the user owns, from the shared catalogue, in the same list as the main page (search, order, pages of 10, 50
or 100). Each row shows the user's score of the book (five stars), the number of copies ("Copies · 2", read-only: they are
changed in the book's dialog, see "Editing a book"), a "Read" checkbox and a "Remove" button. The list can be limited to
one author's books (`/?author=<id>`, see "One author's books").

The collection has its own page, while the main page stays the whole catalogue. It comes first because a user mostly works
with their own books: logging in, finishing the first-run wizard, the top bar's title and the error page's "Back to
Bookshelf" all lead to it.

When other users share the collection, a "Linked" label stands beside its title, also on one author's books. Its tooltip,
shown on hover and keyboard focus and read by screen readers, names them (name and surname, or email).

### Shared collections

A collection is a row of `COLLECTIONS`, its books and their copies are `COLLECTION_ITEMS`, and `USERS.COLLECTION_ID` says
which one is the user's. Several users can have the same one. They share its books and copies, each with their own read and
score (`USER_BOOKS`, where a user may have no row for a book they neither read nor scored). Removing a book removes it for
all of them, with those rows.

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

Books are added to the collection from the main page's rows, or from the add-book form when the ISBN typed is already in the
catalogue (see "Adding a book"). The collection has the same "+" button as the main page: its form carries
`list=collection`, so adding a book, or adding the catalogue book whose ISBN was typed, comes back to the collection.
Adding a book already in the collection changes nothing and says so. Adding one that was deleted from the catalogue after
the page was loaded answers 404, as for an unknown book.

Removing a book takes one click, with no confirmation, since it only leaves the collection and can be added again from the
main page (with one copy). Removing a book that is not in the collection, for example because it was removed in another tab,
shows an error saying so.

Copies are between 1 and 999, as when adding a book. They are shown, not edited, in the rows: changing them is part of
editing the book, so a row has no form of its own for them. "Date added" orders the collection by when each book entered the
catalogue, because the collection does not record when a book joined it.

### Read and score

"Read" is the user's own: each user marks their copy (`USER_BOOKS.IS_READ`), and a book starts as not read, also when it is
added to a collection. With htmx, ticking or unticking the checkbox saves it at once and the list reloads with "“Dune”
marked as read." (or "not read"). Without JavaScript the row has a Save button for it, inside `<noscript>` so it is never
shown otherwise. The catalogue shows no read status.

The score is the user's own too (`USER_BOOKS.SCORE`, 1 to 5, `NULL` until scored; the database checks the range). Only
books in their collection can be scored, a book starts unscored, and removing a book removes its score. The five stars
under the authors are submit buttons (`name="score"`, `value` 1 to 5, `aria-pressed` on the score's), so they work without
JavaScript too. Clicking one sets that score ("“Dune” scored 4 of 5."), and clicking the star of the current score clears
it ("Score of “Dune” cleared."). While a score is sent, every star of the row is disabled, so a second click cannot send
another. Pointing at a star previews that score in stamp ink (CSS only). The catalogue shows every user's median instead
(see "Main page").

With htmx, the rows' buttons (add, remove, the stars) and the read checkbox reload only the list, keeping its search, order
and page, with a message above it. A known limitation is that removing a book reloads the list, so the focus goes back to
the top of the page. Without JavaScript they are plain forms, and the server redirects back to the list with the same
search, order and page and the message shown on it.

## Authors

This page, at `/authors` and linked from the account menu, lists every author in the catalogue, by surname then name
("Herbert, Frank"; "Homer" alone), with how many books are theirs. It has a search box (name or surname, ignoring case;
words of them on PostgreSQL) and pages of 10, 50 or 100 ("Show", as on the main page). An author's name opens their books,
and each row's "Rename" opens a dialog to change the author's name and surname, for every book at once.

Any user may rename an author, as any user may edit any book, and the rename is logged with who did it. The rules are those
of an author row: the surname is required, the name optional (empty for authors known by one name), both trimmed and at
most 127 characters. Changing only the case ("frank herbert" to "Frank Herbert") renames the author in place, which editing
a book cannot do.

Renaming to a name another author already has (ignoring case) merges the two, since a name and surname pair is unique. Every
book of the renamed author gets the other one, as that one is spelled, and the renamed author is deleted; a book that had
both keeps one, in the other author's place. The confirmation then says "merged into" instead of "renamed to". There is no
separate merge action, and no confirmation step: the dialog says that a name already in use joins the two. A merge cannot
be undone, which is a known limitation: the renamed author's spelling is gone, and splitting the books apart again means
editing them one by one.

After renaming, the list reloads with a confirmation, keeping its search and page. Without JavaScript the Rename link opens
a page (`/authors/<id>`) with the same form.

The code is in `bookshelf/models/authors/`: `list_authors` and `find_author` in `listing.py`, and `rename_author` in
`renaming.py`. The latter runs in its own read-committed transaction (as `add_book`), so an author with the new name
committed by someone else meanwhile is seen, and the rename then becomes a merge into that author. A merge first deletes
the renamed author's links to books that already have the other author, then points the remaining links at the other author,
then deletes the renamed author. If a book being added at that moment links the renamed author, it is kept with that book.
After a merge a book's author order can skip a number (1, 3), which does no harm, since only the order matters.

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

Technically, the filter is the `AUTHOR_FILTER` argument of `BOOK_MATCHES` or `MATCHING_BOOKS` (NULL for every book), so the
list and count queries are unchanged; `list_books` and `list_collection` take `author_id`, and `author_filter()` in
`routes/book_lists.py` reads it from a list's query string or form. The book list queries also read each author's ID, for
the links: `Author` has an optional `id`, which plays no part in comparing authors (still by name and surname).
