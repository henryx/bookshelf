# Bookshelf

This is the bookshelf application.

# Features

## General

Frontend is developed using HTMX library as PWA, to permit to install on mobile devices.

Decisions:

 - The database is Firebird or, from 1.5.0, PostgreSQL 18 or newer: one per deployment (`APP_DB_BACKEND`, Firebird
   by default). Both run the same schema, models and tests; what they write differently is kept in one place
   (`bookshelf/db/sql.py` for queries, per-backend DDL and functions in `bookshelf/db/`). PostgreSQL must be 18 or
   newer: the case-insensitive collation the schema uses works with LIKE from 18.
 - Data access uses the SQLAlchemy ORM, through `sqlalchemy-firebird` on `firebird-driver`, or psycopg 3 (since
   1.5.0; literal SQL queries before). Models return plain dataclasses, never ORM objects.
 - Searching the book and author lists differs by database, each doing what it does best. Firebird finds the text
   as typed inside the title, an author's name or the ISBN. PostgreSQL uses its full-text search: each word of the
   text, stemmed (`APP_SEARCH_LANGUAGE`, English by default: "runs" finds "running"), starts a word of the title or
   the authors' names, in any order; ISBNs still match their digits anywhere. Suggestions start with the typed
   text on both.
 - The schema is made by Alembic migrations, applied by `init-db`, which also creates or replaces the PSQL
   functions (`BOOK_MATCHES` or `MATCHING_BOOKS`, the book lists' search) and is safe to rerun. Tables are created with their columns
   only; every constraint is added separately with a name of our own (`PK_USERS`, `UQ_USERS_EMAIL`, …) instead
   of one Firebird generates. The 1.0.0 schema is frozen (revision `0001`); every change since is a new revision,
   and a released revision is never changed. Databases from before 1.5.0, whose upgrade steps recorded a
   `SCHEMA_VERSION`, are stamped with the matching revision (see README, "Schema changes").
 - Every response carries security headers: a Content-Security-Policy allowing only the app's own scripts,
   styles, fonts and images (no inline code, no plugins, forms posting only to the app) and forbidding frames,
   `X-Frame-Options: DENY` for older browsers, `X-Content-Type-Options: nosniff`,
   `Referrer-Policy: same-origin` and `Permissions-Policy` (the camera, for the barcode scan, only to the app's own
   pages; no microphone or geolocation). So no page can be framed by another site (clickjacking), and pages must not
   use inline `<script>`, `<style>` or `style=""`: htmx's own inline indicator styles are turned off
   (`includeIndicatorStyles`), their rules being in `style.css`. HSTS is set by the HTTPS proxy, not the app.
 - Pages and htmx fragments are sent with `Cache-Control: no-store`: the browser would otherwise show a private page
   again when going back after a logout (`no-cache` does not stop Chrome's back/forward cache), or a fragment instead of
   the page with the same URL. The price is that going back asks the server again. Static files are kept and revalidated
   (`no-cache`), and the service worker's offline copies are not concerned.
 - A query string or form with a NUL character, which PostgreSQL refuses in text, gets a 400 with a message, before
   any route and on either database. It is not dropped, which would silently change what was sent (e.g. a password).
 - The app's JavaScript is plain scripts in `static/js/`, one per feature (errors, dialogs, rows, suggestions,
   the menu, barcode scanning, offline), with no build step or modules: each is an IIFE adding listeners on
   `document`, and none uses another's code. `base.html` loads them deferred, after htmx, in a fixed order, the
   order their listeners run in (`errors.js` first, so a new request clears the error banner before the others
   see it). A new script goes in that list and in the service worker's `PRECACHE`, whose cache name changes
   with it. Every page works without them: each section says what happens without JavaScript.
 - Accessibility (WCAG): controls have 3:1 contrast against the page in both themes (form fields'
   `--field-border`, unscored stars); a field's errors have ids its `aria-describedby` names, and the field is
   `aria-invalid`, so screen readers read them with it, and `js/errors.js` focuses the first invalid field of a
   form htmx swaps in; the top bar starts with a skip link (see Account menu). Browser tests check the contrast.
 - PWA: `static/manifest.webmanifest` (icons in `static/icons/`) makes the app installable; the service worker
   (`static/sw.js`) is served at `/sw.js`, so its scope is the whole app. Like `/offline`, it needs no login
   and is served before setup is done. The worker goes to the network first, always: the cache is only a
   fallback when the server cannot be reached, so a deploy is seen at once.
   - Offline, the collection (`/`) and the catalogue (`/catalogue`) are shown as they were last seen online,
     read-only: the worker marks the saved copy (`<body data-offline="<date>">`), and `js/offline.js` shows its date,
     disables its forms, stops htmx requests and reloads the page when the connection is back. Other pages show
     `/offline`.
   - The saved lists belong to one user: they are deleted when `/login`, `/logout` or `/setup` is posted, when
     `/login/google` is opened, and when a list loaded online redirects (the session has ended).
   - Pages that change data are never cached, and nothing can be changed offline (no queued changes): a
     shared catalogue edited offline would need conflict handling.

## Authentication

### Technical details

Data for login are email and password. They are stored in a database table called USERS. Password is hashed with Argon2id
using a random per-password salt (e.g. `argon2-cffi` `PasswordHasher`); the salt and parameters are stored inside the
hash string, so no separate salt column is needed. Users can be two roles: regular and admin
(column `ROLE`, values `REGULAR` and `ADMIN`, enforced by a `CHECK` constraint). Admin role permit to user
to made admin operations such add or delete new users.

A user logs in either locally, with their password (`AUTH_METHOD` `LOCAL`, the default), or with their Google
account (`GOOGLE`), and then has no password (`PASSWORD_HASH` NULL; `CHK_USERS_CREDENTIALS` keeps the two
consistent). Google login uses OpenID Connect (Authlib), asking only for the `openid email` scope. There is no
sign-up: a Google account logs in only as a Google user an admin created. Its first login matches the user's email,
which Google must have verified, and stores the Google account's ID (`GOOGLE_SUBJECT`, Google's `sub`, unique);
later logins match that ID, so a different Google account that later gets the same email (e.g. a recreated
Workspace account) cannot take the user over. Switching a user's way of logging in (admins only, from the admin area
or the CLI) clears that ID, and ends the user's sessions: the session ID is built from the password hash, or for a
Google user from their Google ID. Added by upgrade step 1 (1.2.0), now revision `0002`; users from before log in locally, as they did.
When Google refuses the login, cannot be reached, takes more than 5 seconds to answer a request or sends an invalid
answer, the login page says that it failed, and the cause is logged.

A user also has an optional name and surname (columns `NAME` and `SURNAME`), shown in the top bar and the admin
area. Either may be missing; empty fields are stored as NULL, and the database keeps given ones trimmed and non-blank
(`CHK_USERS_NAME`, `CHK_USERS_SURNAME`). Each is up to 127 characters, like an author's.

### Login page

When user open for the first time the webapp, a login page is shown. If login and password are correct, the user's
collection is shown (see "Your collection"), otherwise login page show an error. A persistent cookie is saved to permit user to navigate in the webapp without
repeat login. If cookie is expired, or user made a logout action, next page showed is login page.

Decisions:

 - The persistent login cookie lasts 30 days. Cookies are `Secure`, `HttpOnly` and `SameSite=Lax`.
 - Each login opens a session, a row of `USER_SESSIONS` whose ID its cookies carry, checked on every request.
   Logging out deletes it, so a copy of the cookies stops working too; the user's other devices stay logged in.
   A session ends 30 days after its login on the server as well: Flask-Login's cookie holds no date, so a copy
   would otherwise work until the password changed. Logging in deletes the user's expired sessions, so the table
   needs no periodic clean-up. Cookies from releases without sessions (up to 1.7.0) are refused: everyone logs in
   once more after the upgrade.
 - Email addresses are case-insensitive: stored lowercase and trimmed, and unique. The database enforces both
   (`UNIQUE` on `EMAIL`, plus the `CHK_USERS_EMAIL_NORMALISED` check), so even rows written outside the app cannot
   create two accounts differing only in case or spaces.
 - Wrong password, unknown email and locked account all show the same error, "Invalid email or password", so the
   page does not reveal which accounts exist.
 - Locking a user ends their open sessions on the next request.
 - Resetting a user's password ends their open sessions (including the persistent login cookie) on the next request.
 - Failed logins are limited per email and client IP together, and per IP. After 5 failed logins for an email from
   one IP within 15 minutes, that IP's logins for that email are refused ("Too many failed login attempts"); after
   20 failed logins from one IP across all emails, all logins from that IP are refused. Blocks last until the
   failures are older than 15 minutes. Because the email limit is per IP, an attacker cannot lock the real user out:
   their failures only block their own IP. The trade-off is that an attacker using many IPs gets 5 guesses per IP
   per account; Argon2 hashing keeps each guess slow. Unknown emails are limited the same way, so a block does not
   reveal which accounts exist. Each attempt is recorded as a failure before its password is checked, so attempts
   sent at the same moment count each other and no more than the limit get through. Refused attempts are not
   counted, and a successful login clears that email's failures from that IP. Failures are stored in the
   `LOGIN_FAILURES` table with the client IP (see `APP_TRUSTED_PROXIES` behind a reverse proxy, or every client
   shares the proxy's IP). The CLI is not limited.
 - An IPv6 address is counted, and stored, as its /64 network (`2001:db8:1:2::/64`): one client has all of a /64, and
   could use a new address for each guess. So clients of the same network share the limits, as those behind one IPv4
   address do. An IPv4 client seen as IPv6 (`::ffff:192.0.2.1`) is counted as its IPv4 address.
 - `LOGIN_FAILURES` has no primary key. Its `ID` references the user the failed email belongs to
   (`FK_LOGIN_FAILURES_USER`, `ON DELETE CASCADE`, so deleting a user deletes their failures) and is NULL for an
   unknown email, which is still recorded so that a block does not reveal which accounts exist. Without a
   per-attempt key, a refused attempt removes its row by deleting one row with the same email, IP and time; such
   rows are indistinguishable, so it does not matter which. Concurrent refused attempts may pick the same row:
   Firebird fails all but one with an update conflict, and those retry (up to 10 times) and then see the row gone.
 - Expired failures (older than the block window) are deleted in two places. Each login attempt deletes only the
   expired failures of its own email and IP: deleting every expired row on each attempt made concurrent logins
   delete the same rows, and Firebird failed all but one with an update conflict (an error page for the user).
   Rows for an email and IP that never try again are left behind, so the `prune-login-failures` CLI command
   deletes all expired failures and is meant to run periodically (e.g. hourly from cron); without it the table
   only grows. It needs no admin credentials, like `init-db`, since it removes only rows that no longer count.
   Concurrent attempts for the same email and IP, or a prune run at the same moment as a login, can still delete
   the same rows: these deletes are read committed and wait for each other, and one that meets an update conflict
   on Firebird is run again (up to 10 times), then seeing the rows gone.
   All limits are configurable (`APP_LOGIN_MAX_FAILURES`, `APP_LOGIN_MAX_IP_FAILURES`, `APP_LOGIN_BLOCK_MINUTES`;
   see README); 5, 20 and 15 are the defaults.
 - Emails must be valid addresses (checked with `email-validator`, no DNS lookup), on the login form and when
   creating users with `create-user` / `create-admin`, so every account created can log in. Reserved and LAN-style
   domains such as `user@bookshelf.local` or `user@nas` are rejected. Spaces around the email are ignored. An
   invalid email on the login form is refused before the credentials are checked, so it is neither counted as a
   failed login nor logged. Other CLI commands accept any email, so older accounts can still be managed.
 - New passwords must be at least 12 characters long; that is the only rule (no character classes, no maximum,
   spaces allowed), since length is what makes a password hard to guess. The length can be raised with
   `APP_MIN_PASSWORD_LENGTH` (e.g. to 15, the NIST SP 800-63B minimum for a password used alone) but not lowered:
   a value below 12, or one that is not a number, stops the app and the CLI from starting. It applies wherever a
   password is set: the setup wizard and the `create-admin`, `create-user` and `reset-user-password` commands,
   which ask again until the password is long enough. The model (`create_user`, `set_password`) enforces it too:
   callers pass the configured length, and a caller that omits it still gets 12, so no code path can go below the
   floor. Login does not check it, so existing shorter passwords keep working until they are reset.
 - A user's email cannot be changed. The email is the login, so an account with a wrong or invalid email is deleted
   (`delete-user`) and created again with the right one.
 - Name and surname are optional everywhere: the setup wizard and the CLI (`create-admin`, `create-user`) do not ask
   for them; users fill them in from their account page, or an admin from the admin area.
 - Failed and blocked logins are logged with the email and the client IP, like the CLI logs emails for every admin
   operation. Only valid emails reach the log, so a password typed into the email field is not logged.

### First run

When the database has no schema (no `USERS` table) or no admin, every request except static files is redirected
to a setup wizard (`/setup`). The wizard asks for the setup token, an email and a password (entered twice), creates any missing
schema (`init_db`), creates the admin and logs them in, on their (empty) collection. Once an admin exists the wizard returns 404.

Decisions:

 - The wizard also appears when the schema exists but no admin does (e.g. `init-db` was run but not
   `create-admin`), since the app cannot be used from the web without an admin.
 - The wizard asks for a setup token, so a visitor who reaches the app before its operator cannot make
   themselves admin. The token is derived from `APP_SECRET_KEY` (HMAC-SHA256, 20 base32 characters in groups of
   five), so every worker and pod asks for the same one with no state to share; each process logs it (warning)
   the first time it serves the wizard, and `flask setup-token` shows it. Case, spaces and dashes are ignored
   when it is typed. A wrong token is refused before anything is written, and logged with the client's IP:
   the first in each process as a warning, the others at debug level, so guessing cannot flood the log.
   The token stays the same while the secret key does, but it is good for nothing once an admin exists.
   The CLI (`init-db`, `create-admin`) stays available.
 - The check runs on requests, not when the app starts: every gunicorn worker must notice when setup is done,
   and CLI commands should not query the database just to start. Each process caches "setup done" once it has
   seen an admin, so after setup the check costs nothing.
 - The wizard checks again for an admin just before creating one, and sends the visitor to the login page if
   another visitor finished first. Like `create-admin`, two submissions at the very same moment can still both
   succeed (two admins); this is accepted for the same reason.
 - The email follows the login form's rules. An email that already belongs to a (regular) user is refused.

### Admin area

The admin area is where admins manage the people who can use Bookshelf. Only admins can open it: a visitor who is
not logged in is sent to the login page, and a regular user is refused. An admin can:

 - See every user, with their email, name, role, status and last login.
 - Create a user.
 - Set or change a user's name and surname.
 - Make a user an admin, or an admin a regular user again.
 - Lock a user, so they can no longer log in, and unlock them.
 - Set a new password for a user. There is no email, so the admin chooses it and tells the user.
 - Choose whether a user logs in with a password or with Google, when creating them or later (not for their own
   account: a Google login that is not set up would lock them out).
 - Delete a user for good.
 - Copy a user's collection into another user's.

**Opening it.** When an admin is logged in, the account menu in the top bar (see "Account menu") has an "Admin" link;
other users do not see it. It opens the users list: a table with each user's email, name and surname, role (regular
or admin), how they log in, status (active or locked) and last login: the date and time (to the minute, in UTC) of
their last successful login, with a password or Google, or "Never". Failed and refused logins do not count. The time
is the app's clock in UTC, so it reads the same whatever the database server's time zone (Firebird 3 has none).
A "Linked" label beside the email marks the users who share their collection with another.

**Editing a user.** Clicking an email opens the user's details in a modal dialog over the list. The email is shown but
cannot be changed: it is the login, so a wrong email means deleting the user and creating them again. The name and
surname, the role, the lock and a new password (typed twice; left empty, the current one is kept) are editable. Save applies the changes
together, and only if every field is valid; otherwise the dialog stays open, shows what is wrong and changes nothing.
Closing the dialog discards unsaved changes.

**Deleting a user.** The details dialog has a Delete button, which asks for confirmation.

**Copying a collection.** The details dialog also has a "Copy collection" form: the admin chooses another user and
what happens to the books that user already has, then confirms. The copied books keep how many copies the first
user owns, and start unread and without a score: what someone has read, and what they think of it, is their own. The books the other user
already has keep their score. The first user's collection does not change. For
the books the other user already has, the admin chooses one of:

 - *Keep theirs* (the default): only the books they lack are added; theirs stay as they are, so copying twice
   changes nothing.
 - *Add these copies to theirs*: their copies of a book both have become the sum, up to 999 (the most a form takes).
 - *Replace their whole collection*: their books are removed first, so their collection becomes a copy of this one.

The list then reloads saying what changed ("2 books added, 1 book removed"), and the copy is logged with the admin
who made it. A collection cannot be copied to its own user, nor to one who shares it (they are not offered). The copy is
one transaction: all of it or nothing. If the other user adds one of the books at the same moment, it is run again
and treats that book as one they already have.

**Sharing a collection.** The details dialog has a "Shared collection" form. For a user with a collection of their
own, the admin picks another user and confirms: the user's books are merged into the other's collection, which both
then share (see "Your collection" for what that means), and the list reloads saying what changed ("1 book added, 2
with more copies"). For a user who shares a collection, it names who with, and "Unlink", confirmed too, gives them
an empty collection again; the books stay with the others. Only admins link and unlink, on the web only.

**Creating a user.** A "Create user" button, on the right of the "Users" heading, opens a dialog asking for the
email, the name and surname (optional) and the password (typed twice). New users are regular users; an admin makes them admins from their details.

**Rules.** Emails and passwords follow the rules used everywhere else: a valid email not used by another user, and
a password of at least `APP_MIN_PASSWORD_LENGTH` characters (12 by default). An admin cannot demote, lock or delete
their own account, so at least one active admin always remains; they may change their own password and stay logged
in. Deleting or demoting an admin is also refused when no other admin would remain ("… is the only admin left"),
which only two admins removing each other at the same moment could otherwise cause.

**Effects.** Changes apply from the user's next request: a locked user, or one whose password changed, is logged out
on every device, "remember me" cookie included, and a demoted admin loses the admin area. After a save, a creation
or a deletion the list reloads with a confirmation message, and the change is logged with the admin who made it.

Status: built at `/admin/users`.

Decisions:

 - Regular users get 403 rather than a redirect. The user is reloaded from the database on every request, which is
   what makes locking, demotion and password changes take effect at once.
 - Without JavaScript the admin area still works: an email link opens the details as a page (`/admin/users/<id>`),
   and a create form posted with errors comes back with its dialog already open.
 - Save writes role, lock and password in one transaction, after all fields are validated.
 - An admin's own details show role and status as text and have no Delete button; requests that would demote, lock
   or delete their own account are refused anyway. Changing their own password renews their session.
 - An error from the server, or no answer at all, closes any open dialog, so the error banner is not hidden behind
   it.

Known limitations:

 - Unlike the CLI, the admin area does not ask for the admin's password again before a change; it relies on the
   login session and CSRF protection.
 - The delete confirmation comes from htmx, so without JavaScript a user is deleted without asking. htmx is vendored
   with the app, so in practice it is always loaded.

The same operations are also available as CLI commands (see README):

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

Every CLI operation except `create-admin` requires valid admin credentials (correct password, `ADMIN` role, not
locked) and is logged with the admin who performed it. An admin cannot lock, demote or delete their own account.

Because every admin operation needs an active (not locked) admin, and no admin can lock, demote or delete
themselves, the admin performing an operation always remains an active admin. Two admins removing each other at the
same moment (from the CLI or the admin area) could still both succeed and leave no admin, and the next process
would then open the setup wizard to anyone (see "First run"). So deleting or demoting an admin first updates the
other admins' rows, unchanged, inside its transaction: two such removals at once conflict, and one fails with an
error instead of both succeeding. With no other admin left it is refused (`LastAdminError`).

Known limitation: two `create-admin` runs at the same moment can both find no admin and both succeed, leaving two
admins. Firebird 3 cannot enforce "only one admin" with a constraint, and `create-admin` is run by hand once at
setup, so this is accepted rather than guarded with an extra table.

### Account menu

Status: built, in the top bar of every page after login.

The upper right corner of the top bar shows who is logged in: their name and surname (or their email, without a
name) next to a round avatar with their initials (or the email's first letter). On a phone only the avatar is
shown. Clicking it opens a menu with the name and the email, "Your account", "Your collection", "Catalogue"
(the main page), "Authors", "Admin" (admins only) and "Log out". The "Bookshelf" title on the left leads to the
first page, the user's collection.

Decisions:

 - The menu is a `<details>` element, so it opens and closes without JavaScript; with JavaScript a click elsewhere
   or Escape also closes it.
 - Initials are the first letters of the name and the surname that are given, upper case.
 - The top bar starts with a "Skip to content" link (WCAG 2.4.1), hidden above the page until the first Tab
   brings it down. It leads to the page's `<main>`, or on the collection, the catalogue and the authors to their
   search, which sits in the hero after the bar and would otherwise be skipped too. Pages without the top bar
   (login, setup, errors) have nothing to skip and no link.

### Your account

Status: built at `/account`.

Every user can change their own name and surname, and their password. The email is shown but cannot be changed (see
Login page). Save applies the changes together, and only if every field is valid. Under the form, the user exports
their collection to CSV or imports a CSV file into it (see "Collection CSV import and export").

Decisions:

 - A new password needs the current one, so a session left open on a shared device cannot be used to take the
   account over. A wrong current password is refused and logged, and counts towards the login limits of the email
   and IP (see "Login page"), so a stolen session cannot guess it without limit: over them the change is
   refused (429) even with the right one. A right one clears the email's failures from that IP, as a login does.
 - Changing the password ends the user's sessions on other devices ("remember me" cookie included), like an admin's
   reset, but keeps this one: the user stays logged in.
 - Role and lock state are not on this page, and saving it never changes them, even if an admin changes them in
   the meantime.
 - Empty name or surname fields clear them.

### Collection CSV import and export

Status: built: "Export CSV" (`/account/export`) and "Import" (`/account/import`), in a "Your collection as CSV"
card under the account form.

Each user exports and imports only their own collection.

Decisions:

 - Columns: `title`, `authors`, `isbn`, `publisher`, `year`, `series`, `volume`, `plot`, `categories`,
   `copies`, `read`, `score`. Authors ("Name Surname", or "Surname" alone, as for "Homer") and categories are both
   separated by ", "; read is `yes` or `no`; score is 1 to 5, or blank for none. On import the last word of an author is the surname,
   and a `year` holding a whole date ("1991-05-12", "12/05/1991", "May 12, 1991") gives its year (its only
   four-digit number); a year that cannot be told ("12/05/91", "1991-2001") is a bad row. An ISBN tolerates
   what spreadsheets and copying do to it, as in the forms (see Books); one in scientific notation
   ("9.78886E+12") has lost its digits, so the row is refused saying so. The export is UTF-8 with a byte order
   mark (so spreadsheets read it as UTF-8), ordered by title.
 - An import needs a header with `title`; the other columns are optional and in any order (missing ones are
   empty, copies 1, not read and no score). Other columns are ignored, and named in the import's summary ("Ignored 2
   columns: colour, shelf.") so that a misspelt one is noticed. A repeated column, an empty file, a file that is
   not UTF-8 or not CSV, or one with more than 1000 books refuses the whole file. Blank rows are skipped.
   The 1000 are per file: a longer list goes in as several imports, with no cap on their total.
 - An import stops after half of gunicorn's timeout (`APP_TIMEOUT`, so 15 of 30 seconds), before its worker is
   killed: what it added stays, and the summary says how many rows are left and to import the same file again, which
   skips the books already added. Each import adds one book at least, so repeating it always ends. On Firebird a new
   book took 60 to 75 ms (a skipped one about 10) on a busy machine, and 1000 new books six imports. A lower limit on
   the books would not hold on a slower server, and a commit every 50 rows, about twice as fast, was still too slow
   for 1000.
 - Each row matches a catalogue book: by ISBN when it has one (ISBN-10 converted); without one, by title and
   authors, ignoring case and the authors' order (the oldest such book). Authors are compared by full name
   ("Name Surname"), so an exported "Ursula K. Le Guin" still matches the book whose author has the surname
   "Le Guin". A row matching no book adds it to the
   catalogue, with the same rules as the add-book form.
 - Import and export are in the account area, not on the collection page: they are occasional tasks on the
   whole collection, and the collection page stays the list.
 - A book already in the collection is skipped, its copies, read and score left as they are; a book repeated in the
   file is added once.
 - Rows are imported one by one: a bad row (no title, invalid ISBN, year, copies, read or score, a value too
   long or with a NUL character) is reported with its row number as in a spreadsheet (the header is row 1), and
   the others are still imported. An invalid ISBN is quoted as written ("Row 4: not a valid ISBN (123)."), so
   it can be found in the file. The card shows the count added (and new to the catalogue) and skipped, and
   the rows not imported; the collection itself is on its own page.
 - A cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return is exported with a `'` before it, so a
   spreadsheet shows it as text instead of running it as a formula (catalogue texts come from every user); the
   import removes that `'` again.
 - With htmx the import replaces only the card. Without JavaScript it shows the account page with its report
   directly instead of redirecting: the report is too long for a flashed message, and posting the same file again
   only skips its books.
 - Request bodies are limited to 1 MiB (`MAX_CONTENT_LENGTH`); a larger upload answers 413.

Known limitations:

 - A new author with a multi-word surname is split at the last word ("Ursula K. Le Guin" becomes surname "Guin",
   name "Ursula K. Le"); fix it afterwards by renaming the author (see "Authors").
 - Matching without an ISBN is exact on title and authors: a different spelling adds another catalogue book.
 - The import does not update catalogue fields of books it matches.

## Books

Status: tables created by `init-db` (`BOOKS`, `AUTHORS`, `BOOK_AUTHORS`, `BOOK_CATEGORIES`, `COLLECTIONS`,
`COLLECTION_ITEMS`, `USER_BOOKS`). Books
can be listed (see Main page, and "One author's books"), added (see "Adding a book"), edited (every field but
the title, see "Editing a book"), kept in a collection (see "Your collection") and deleted by admins (see
"Deleting a book"). Authors are
listed and renamed on their own page (see "Authors").

Decisions:

 - The library is shared: there is one catalogue of books, and every user sees all of it.
 - Each user also has their own collection: the books from the shared catalogue that are theirs. A book a user
   adds goes into their collection automatically.
 - A user can add any book already in the catalogue to their own collection, and remove any book from it;
   removing it leaves the book in the catalogue. Users change only their own collection. Every user can see who
   owns each book and how many copies.
 - Every user, regular or admin, may add a book to the catalogue and edit any book in it, not only the books
   they added; which fields can be edited is in "Editing a book". Only admins may delete a book.
 - A book has a title (required) and optionally authors, ISBN, publisher, publication year, series, volume and
   plot (a summary of the story).
   A book can have several authors, in the order given; each author is a name and a surname.
 - Authors are their own records, shared between books: when a book is added or edited, each author is picked
   from the existing ones by name and surname, or created if new. All books by one author can be listed. A
   misspelled name is fixed once for every book by renaming the author (see "Authors"), or on one book by editing
   it (see "Editing a book").
 - An author is a name and a surname, and that pair is unique: two different authors cannot share both, so
   picking an author is never ambiguous. Authors may share a surname (Charlotte and Emily Brontë). The name (the
   given name) may be empty, for authors known by one name ("Homer"); it is stored as '' rather than NULL so that
   uniqueness still holds. An author used by a book cannot be deleted. An author no book uses any more after a book
   is edited is deleted, and so is an author merged into another by a rename; there is no other way to delete
   one.
 - Books are classified by categories and a series: a book can have any number of categories, typed freely
   (with suggestions of the ones already used), and belong to one series. There are no shelf locations.
   Categories are stored as text on each book (`BOOK_CATEGORIES`), with no list of categories of their own: a
   category exists while a book has it. They replaced the earlier free tags.
 - The series is free text on each book ("Discworld"), ignoring case like the publisher, with no list of series
   of its own. The volume is the book's place in it, free text too ("2", "II", "3/4"), since volumes are numbered
   in many ways. Books have no language.
 - A book is a title: one record in the catalogue however many copies exist. The number of copies belongs to a
   user's collection: each user records how many copies of the book they own (at least one), so two users
   owning the same book is still one catalogue record.
 - Loans (who borrowed a book and when it is due back) are not tracked in the first version.
 - Each user can mark a book in their collection as read (see "Your collection"); a book is not read until they
   do. Other reading statuses (to read, reading) and ratings are not tracked in the first version.
 - Books are entered by hand, or filled in from an online service by their ISBN, typed or scanned from the
   barcode with the phone camera (see "Adding a book").
 - Books have no cover images in the first version.
 - A book whose ISBN is already in the catalogue is refused. Any number of books may have no ISBN, and books
   with the same title and authors are allowed.
 - A book can be deleted only while it is in no user's collection; otherwise deletion is refused. Deleting a
   book removes it for good (it cannot be restored) and asks for confirmation first (see "Deleting a book").
 - Each user's collection can be exported to a CSV file and a CSV file imported into it (see "Collection CSV
   import and export").
 - ISBNs are stored as 13 digits: hyphens and spaces are removed and an ISBN-10 is converted to its ISBN-13, so
   the same book typed either way is caught as a duplicate.
 - Wherever an ISBN is entered (the add and edit forms, the CSV import), it tolerates what spreadsheets and
   copying do to it (`normalise_isbn`): invisible characters (zero-width spaces, byte order marks, any Unicode
   format character) are dropped, and a leading `'` (kept as text) or a trailing `.0` / `,0` (saved as a number)
   taken off. An ISBN in scientific notation ("9.78044E+12") has lost digits a spreadsheet dropped, so it is
   refused with a message saying so (`IsbnLostDigitsError`) rather than "Not a valid ISBN".
 - Serials (magazines, journals) are catalogued by their ISSN, in the same field (see "Serials (ISSN)").
 - Titles, publishers, author names and surnames, and categories ignore case when compared and sorted ("Sci-fi"
   and "sci-fi" are one category), but not accents ("Citta" and "Città" differ). All are trimmed; titles, surnames and
   categories cannot be blank. Empty optional fields (publisher, series, volume, plot, …) are stored as NULL.
 - Deleting a user removes their collection, which may leave books in no collection (and so deletable).
 - Sizes: title and publisher up to 255 characters, author name and surname up to 127 each, volume up to 32,
   series up to 255, category up to 64, plot up to 4000. Name and surname are limited to 127 because the unique index on both must
   fit Firebird's index key limit (8 KB pages). Who added a book is not recorded.

### Serials (ISSN)

Magazines, journals and other serials have an ISSN instead of an ISBN, entered in the same field ("ISBN or ISSN").
Facts, from the ISSN International Centre, the Library of Congress and GS1:

 - An ISSN is 8 characters, `0317-8471`: 7 digits and a check digit (modulo 11; `X` stands for 10).
 - A serial's EAN-13 barcode is `977` (GS1's prefix for serials), the ISSN's 7 digits (its check digit dropped),
   a 2-digit variant (a price or variant code, usually `00`) and the EAN check digit.
 - An optional separate add-on barcode, of 2 or 5 digits (EAN-2, EAN-5), usually carries the issue (for monthly
   magazines, the month number) or the date; in some markets a 5-digit add-on is a price instead.

How Bookshelf handles them:

 - The field takes an ISBN as before, or a serial's barcode (`977…`, 13 digits, then maybe the add-on: 15 or 18
   digits, apart or not), or an ISSN as typed (`0317-8471` or `03178471`, check digit verified) with the issue
   after a space (`0317-8471 05`). Anything else is "Not a valid ISBN or ISSN".
 - A serial is stored as its barcode and add-on (`9770317847001` + `05`): a typed ISSN becomes its barcode with
   variant `00`. The code is unique, as ISBNs are: each issue of a magazine is a catalogue item of its own, told
   apart by its add-on; a serial without an add-on can be catalogued once.
 - It is shown as "ISSN 0317-8471 · issue 05" (the book dialog, suggestions, the duplicate message).
 - Searching by an ISSN (with or without its hyphen) finds the serial's issues; its digits match anywhere, as an
   ISBN's do. Suggestions on the field work the same way.
 - "Look up" finds books by ISBN only (Google Books and Open Library hardly know serials): for an ISSN it
   offers the catalogue's item with that code, if any, else says to fill in the fields by hand.
 - "Scan" reads a serial's barcode; the browser's own reader never reports the add-on, ZXing does when it can,
   so the issue may have to be typed (the note under the field says which ISSN was read).
 - The CSV export writes the stored code; the import takes every form above in the `isbn` column.
 - The database's `BOOKS.ISBN` holds both (revision `0003`: `VARCHAR(18)`, checked by `CHK_BOOKS_ISBN_CODE`).

### Adding a book

Status: built (`/books/new`, with suggestions from `/books/suggestions`, `/authors/suggestions` and
`/publishers/suggestions`).

A round "+" button floats over the bottom-right corner of the main page and of "Your collection". It opens a
dialog with the book's fields and the number of copies the user owns (1 by default); "Add book" saves it to the
catalogue and to the user's collection, and the page it was opened from reloads with a confirmation. Without
JavaScript the button opens the same form as a page (`/books/new`, `/books/new?list=collection` from the
collection).

Decisions:

 - Each author is a row of two fields, name and surname, in order. The first row has a "+" button that adds
   a row; each added row has a "−" button that removes it. Without JavaScript these buttons submit the form,
   and the server shows it again with the row added or removed, saving nothing.
 - The surname is required in a row with a name; the name may be left empty. Empty rows are skipped. The same
   author (name and surname, ignoring case) cannot be listed twice: the repeated row is marked and nothing is
   saved.
 - An author whose name and surname match an existing one (ignoring case) is that author, keeping its
   existing spelling. This holds even when someone else adds the same new author while the book is being saved:
   the book uses theirs. For this a book is saved in its own read-committed transaction; in the request's
   snapshot transaction neither the lookup nor the foreign key check would see an author committed after it
   started, and the save would fail.
 - Typing in an author's name or surname field lists, under the field, up to 10 existing authors whose name
   (or surname) starts with the text, ignoring case, shown as "Name Surname". Picking one fills both fields
   of the row.
 - The publisher field suggests the same way: up to 10 publishers already used in the catalogue that start
   with the text, ignoring case (spellings differing only in case are one publisher). Picking one fills the
   field.
 - Suggestions are the app's own list under the field (an ARIA combobox and listbox), not the browser's
   (`<datalist>`): Firefox opens a datalist's dropdown only for the options there when a key is pressed, so
   options arriving from the server a moment later never showed. The list shows while the field has the
   focus; Up and Down move through it, Enter or a click picks, Escape (closing the list, not the dialog) or
   leaving the field closes it. Without JavaScript the fields are plain inputs, with no suggestions.
 - Publisher and year share a row, and so do series and volume; the year and volume fields are narrow.
 - Categories are rows of one field, like the authors: the first row has a "+" button that adds a row, the
   others a "−" button that removes theirs (without JavaScript both submit the form, and the server adds or
   removes the row). Typing in a row suggests categories already used in the catalogue that start with the
   text, ignoring case (`/categories/suggestions`, as for publishers). Blank rows are skipped, and a category
   repeated (ignoring case) is kept once.
 - The ISBN must be a valid ISBN-10 or ISBN-13, check digit included, so a mistyped ISBN is caught; it is saved
   as ISBN-13. An ISBN already in the catalogue is refused with a message naming it. Under the message the
   form offers to add that book to the user's collection instead, with the copies typed in the form (a button
   posting the form to the collection; without JavaScript through `formaction`). If the book is already in their
   collection, the form says so, with its copies.
 - Typing a title or an ISBN suggests up to 10 catalogue books whose title (ignoring case) or ISBN starts with
   the text (`/books/suggestions?field=title|isbn`); an ISBN ignores hyphens and spaces, and a whole ISBN-10
   matches its ISBN-13. Each suggestion shows the authors and year (for a title) or the title and authors (for
   an ISBN), to tell books apart. Picking one loads the book into the form (`/books/new?book=<id>`): every field
   filled and read-only but the copies, and the button becomes "Add to my collection", which adds it to the
   user's collection like the duplicate-ISBN offer. If the book is already in their collection, the form says
   so, with no button. "Choose another book" empties the form again.
 - Only picking a suggestion loads a book: typing a whole title does not, since another book may have the same
   title. A title several catalogue books share is not loaded even when picked; its ISBN tells them apart.
 - The publication year is between 1 and 9999; copies between 1 and 999.
 - "Look up", next to the ISBN, fills in the form from the book's ISBN online: Google Books first (the best
   coverage, Italian editions included, and a description for the plot), else, for an Italian ISBN (978-88 or
   979-12), OPAC SBN (the catalogue of the Italian libraries), else Open Library (open data, no quota).
   The server asks them (`models/books/lookup.py`), not the browser: the Content-Security-Policy lets pages reach
   only the app. Nothing is saved: the user checks the form and adds the book as usual.
   - Only the fields left empty are filled (title, authors, publisher, year, plot, categories); what the user
     typed stays. Authors and categories are filled only when all their rows are empty. A notice says which
     fields were filled and from where.
   - An author given as one text is split at the last space ("Frank Herbert") or at a comma ("Herbert,
     Frank"); one word is a surname. Names like "Ursula K. Le Guin" come out wrong and are fixed by hand.
   - Google Books' description loses its HTML. Open Library's subjects ("Large type books") are not used as
     categories, and it has no plot.
   - OPAC SBN is asked as its mobile app does (`opac.sbn.it/opacmobilegw`): no credentials, but undocumented, so
     it may change without notice; the lookup then says so, or goes on without it. ICCU's own API
     (`api.iccu.sbn.it`) needs an account for each installation. It is asked for the ISBN, then for its ISBN-10,
     the only one many books from before 2007 have there. Of several printings the earliest is taken. It gives
     the title (without its credits), the main author, the publisher and the year, no plot; other authors are
     added by hand. Its data are reportedly under CC BY 3.0 IT, to be confirmed with ICCU.
   - An ISBN already in the catalogue is not looked up: the form offers that book, as when adding it.
   - Google Books is asked with the API key `APP_GOOGLE_BOOKS_API_KEY` when it is set; without one, Google
     allows fewer lookups a day. The key is sent in the `X-goog-api-key` header, not in the URL: a failed
     request's error, which is logged, shows the URL.
   - Each request gets 5 seconds. A service that fails (unreachable, too slow, an error or over Google's daily
     quota) is logged and the next is asked; if none has the book and one failed,
     the form says which could not be reached, since it may have the book. The server needs outbound HTTPS
     to `www.googleapis.com`, `opac.sbn.it` and `openlibrary.org`, and the ISBN is all it sends them.
   - A lookup can so take 10 seconds, or 20 for an Italian book (OPAC SBN may be asked twice).
     gunicorn's workers have 4 threads each (`APP_THREADS`), so the others go on being answered:
     with one thread, two lookups held both workers of a pod, and the next page took 9 seconds.
 - "Scan", next to "Look up", reads the barcode on the back cover with the camera: the EAN-13 of a book is its
   ISBN-13 (978 or 979), which fills the ISBN and is looked up as above. A serial's (977, its ISSN) fills the
   field too, with its add-on when ZXing reads one, and is not looked up: a note under the field names the
   ISSN and asks for the issue (see "Serials (ISSN)"). Another barcode (a price, a product) is neither, and the
   dialog says so and keeps scanning. Closing the dialog, or the barcode
   being read, stops the camera.
   - The browser reads the barcode itself where it can (`BarcodeDetector` with EAN-13, e.g. Chrome on Android);
     elsewhere (e.g. Firefox) with ZXing (`static/zxing/`, @zxing/library 0.23.0, Apache-2.0), vendored like
     htmx and loaded only the first time Scan is used. It runs in the page: the image never leaves the phone.
   - Browsers give the camera only to secure pages: the app must be served over HTTPS (or on localhost).
     Without a camera to ask for, Scan is not shown, and neither is it without JavaScript: the ISBN is typed.
   - A camera that cannot be used (access denied, none found, already in use) is said in the dialog.

Known limitations:

 - A repeated author is refused when the form is submitted, not while typing; the suggestions still list
   authors already in another row.
 - If two authors have the same full name split differently ("Anne Marie" + "Smith" and "Anne" +
   "Marie Smith"), picking either suggestion fills the row with the first one.
 - Picking a title or ISBN needs JavaScript; without it the form is filled by hand, and a duplicate ISBN is
   still caught when it is submitted.

### Editing a book

Status: built at `/books/<id>`, opened from the titles in the main page and in "Your collection".

Clicking a book's title, in the main page or in "Your collection", opens the book in a modal dialog over the
list. Every field but the title can be changed; "Save" applies the changes, closes the dialog and
reloads the list with a confirmation. Without JavaScript the title is a link to the same form as a page
(`/books/<id>`).

Decisions:

 - Editable: authors, publisher, publication year, series, volume, plot and categories, with the same fields, rules and
   suggestions as when adding a book. Each may be emptied: an empty publisher, year, series, volume or plot is
   stored as NULL, no authors or no categories leave the book with none.
 - Authors are picked again on every save, as when adding: each row is the existing author with that name and
   surname (ignoring case), or a new one. So a misspelled author is fixed on a book by typing the right name
   (or picking it from the suggestions). An author that no book uses any more after a save is deleted, so the
   misspelled name stops being suggested.
 - The ISBN can be set only while the book has none. Once a book has an ISBN, regular users see it shown, not
   editable. A new ISBN follows the rules for adding a book: a valid ISBN-10 or ISBN-13, saved as ISBN-13, refused
   (with a message naming it) if another book in the catalogue has it.
 - Admins can correct a wrong ISBN: for them the ISBN stays a field, filled in, which they can change (same rules)
   or empty to remove the ISBN. A wrong but valid ISBN would otherwise stay forever, and also keep the real book
   with that ISBN out of the catalogue. The log records the old and the new ISBN.
 - The title is never editable: it is shown, not a field.
 - Any user may edit any book, as for adding. While the book is in the user's collection the form also has
   "Copies you own" (between 1 and 999), saved with the book; this is the only place copies are changed, the
   collection's rows show them read-only. A book not in their collection has no copies field, and a save
   without one leaves the copies as they are.
 - Categories are entered as for adding a book: one per row, with suggestions, blank ones skipped, a repeat
   (ignoring case) kept once. Saving replaces the book's categories with the ones entered.
 - Saving changes nothing else, so a save with no changes is harmless. The log records who edited which book and
   which fields changed.
 - If two users edit the same book at once, the last save wins for every field but a new ISBN, including an ISBN
   corrected by admins. When a book had no ISBN, a second save setting one is refused if the first one already
   set it ("This book already has an ISBN or ISSN").

Technical details:

 - `find_book_details` loads every field (`BookDetails`); `update_book` saves in one read-committed transaction,
   like `add_book`. The ISBN is set with `UPDATE BOOKS SET ISBN = ? WHERE ID = ? AND ISBN IS NULL`: no row
   updated means the book already has one (`IsbnAlreadySetError`), so a regular user never changes an ISBN, even
   from a form opened before someone else set it. An admin's correction passes `replace_isbn=True`, which sets the
   ISBN, or NULL, without that condition; an ISBN saved unchanged is not written again, so a save of other fields
   does not undo a correction made meanwhile. The title is in no `UPDATE`, so it cannot change.
 - `EditBookForm` holds every editable field (authors, ISBN, publisher, year, series, volume, categories, plot) with their
   validators and the author-row handling; `BookForm`, for adding a book, adds the title and copies. The author
   rows are `_author_rows.html`, shared by both forms with an `id_prefix` (`book-`, `edit-book-`), since both
   dialogs are on the main page.
 - `update_book` replaces the book's `BOOK_AUTHORS` rows (deleted, then inserted in the new order), then deletes
   each former author with no book left; a foreign-key violation there means a concurrent transaction is linking
   that author, and it is kept.
 - The ISBN field is in the form while the book has none, and always for admins; an ISBN posted by a regular user
   for a book that has one is ignored.
 - The title link carries the list it was opened from (`list=collection`, or the catalogue by default) and its
   search, order and page; the form keeps them in hidden fields, and saving goes back there. Any other `list` value
   goes back to the catalogue, so the form cannot redirect elsewhere.
 - Templates: `book.html` (the page without JavaScript), `_book_details.html` (the dialog's content: the fields
   shown, then the form), `_edit_book_form.html` (the form, swapped alone when it has errors). The dialog is
   `#book-dialog` in `main.html` and `collection.html`.

Known limitations:

 - Changing only the case of an author's name ("frank herbert" to "Frank Herbert") changes nothing: the existing
   author is picked, as spelled. Renaming the author (see "Authors") changes it for every book.
 - An author left without books is kept if a book being added at that same moment already links to it. If
   instead the save deletes the author between the moment adding a book looks it up and the moment it links it,
   adding that book fails with the generic error and has to be submitted again. Both need two people working on
   the same author within milliseconds.

### Deleting a book

Status: built (`POST /books/<id>/delete`), from the "Delete book" button in the book dialog, for admins.

Decisions:

 - Only admins delete books. Regular users have no button, and a request from one is refused (403).
 - Only a book in nobody's collection can be deleted. For such a book the dialog says so, with how many
   collections hold it ("now 2"), instead of showing the button; the book's owners remove it from their
   collections first. A book added to a collection after the dialog was opened is refused when deleting, with
   that message in the error banner: the database's foreign key (`FK_COLLECTION_ITEMS_BOOK`) decides, so no
   book in a collection is ever lost.
 - Deleting asks for confirmation ("Delete “Dune”? This cannot be undone.") and removes the book for good, with
   its author links and categories. An author left without books is deleted too, as when editing a book.
 - Afterwards the list the book was deleted from comes back as it was, with a confirmation and the deletion
   logged with the admin who made it. When the list was one author's books and that author went with the book,
   it comes back as the whole list instead of an author page that no longer exists.

Technical details:

 - `delete_book` runs in its own read-committed transaction, as `update_book`, and returns the title and the
   authors it deleted (`DeletedBook`): the request's own snapshot transaction, started before the delete, would
   still see them.
 - The list's hidden fields (which list, author, search, order, page) are `_book_list_state.html`, shared by the
   edit and delete forms.

Known limitations:

 - As for deleting a user, the confirmation comes from htmx, so without JavaScript a book is deleted without
   asking. htmx is vendored with the app, so in practice it is always loaded.

## Main page

Status: built at `/catalogue`, with the add-book button (see Books, "Adding a book"); linked as "Catalogue" from the account
menu.

Decisions:

 - The main page is the book list, with a search box. There is no separate dashboard page.
 - One search box searches title, author and ISBN together. There are no separate filters (by author or category).
   On PostgreSQL it is a word search (see Decisions): "herbert dune" finds Dune, but "une" finds nothing.
 - The list is sorted by title by default; the user can sort it by author or by date added instead.
 - The list is shown in pages of 10 books; "Show", next to the order, makes them 50 or 100. The size is kept, as
   the search and order are, by the page links, the rows' buttons and the book dialog, and is part of the
   list's address (`size`, left out for 10); changing it goes back to the first page.
 - On the phone, books are shown as a list of rows, not a grid (books have no covers; see Books).
 - Each row shows the title, the authors ("Name Surname", in their order) and the publication year. Each author
   links to their books (see "One author's books"); in "Your collection", to their books in the collection.
 - Under that, a book in the user's collection shows a stamp, "In your collection · 2" (the copies), linking to
   their collection; any other book an "Add to collection" button, which adds it with one copy.
 - Between the authors and that, each row shows the median of every user's score of the book (see "Your
   collection"), as five stars, whole and half (a median between two scores is a half: 3 and 4 give 3.5), then
   the median and the number of scores ("3.5 · 2"); "No scores" when nobody scored it. The stars are one image
   for screen readers ("Median score 3.5 of 5, from 2 scores"). The median, not the mean, so one extreme score
   moves it less. It is computed for the page's books only, after the page's query.
 - Sorting by author uses each book's first author (surname, then name), then the title; books without
   authors come last. Date added sorts newest first.
 - The search ignores case and spaces around it. An author matches on name, surname or both ("Frank
   Herbert"). In ISBNs, hyphens and spaces are ignored, and an ISBN-10 finds the book stored with the
   matching ISBN-13.
 - With htmx, typing in the search box (after a short pause), changing the order and moving between pages
   reload only the list, and the address bar keeps the search, order and page so they can be bookmarked.
   Without JavaScript the search is a plain form and the page links are plain links.
 - A page number out of range shows the nearest page.
 - The search condition lives in one place, the `BOOK_MATCHES` PSQL function (`bookshelf/db/schema/functions.py`, created
   or replaced by `init_db`), called by every list and count query of the catalogue and the collection that has a
   search text or an author. Without either every book matches, so the condition is left out.
   On PostgreSQL it is `MATCHING_BOOKS`, one query for all the matching books, so the search text is parsed once
   and not for every book.
   A stored `tsvector` with a GIN index would be faster still on large catalogues, but needs triggers on three
   tables and a rebuild when `APP_SEARCH_LANGUAGE` changes.
 - Each list query also counts the books: with a search by `COUNT(*) OVER ()`, so a page is one scan; without one
   by a subquery, so PostgreSQL can read just the page from the index on the title or the date added. The
   separate count query runs only for a page past the last, to find the last one.

Known limitations:

 - The search looks for the text anywhere in titles, ISBNs and author names (`CONTAINING`), which no index can
   serve: every page of a search reads every book (in the collection, every book of the user). That
   is fine for a personal or family library; tens of thousands of books would need another kind of search.

Performance, left as it is (decided on 2026-12-25). Page 1 of the catalogue without a search, median, on Firebird
3.0.14 → 5.0.4 and on PostgreSQL 18.7 (synthetic books, warm caches, one user):

| Books | Sort | Firebird 3 → 5 | PostgreSQL 18 |
| - | - | - | - |
| 5,000 | Title | 31 → 27 ms | 2 ms |
| | Date added | 15 → 7 ms | 2 ms |
| | Author | 80 → 75 ms | 39 ms |
| 50,000 | Title | 255 → 188 ms | 4 ms |
| | Date added | 141 → 60 ms | 4 ms |
| | Author | 840 → 759 ms | 439 ms |

- **By title or date added, Firebird sorts every book for each page**: the order ends with `ID`, which the indexes
  do not have (PostgreSQL reads them and sorts only the ties). Only worth fixing from about 20,000 books: then
  start with an index on `(TITLE, ID)`, for Firebird only, which takes page 1 at 50,000 books from 255 to 41 ms on
  Firebird 3 and from 188 to 19 ms on 5. Pages deep in the list gain less.
- **By author, both look up the first author of every book**, which no index can avoid: it would need the
  author's name stored on the book.
- **PostgreSQL's search stores no `tsvector`** (above): `MATCHING_BOOKS` takes about 40 ms with 5,000 books, so
  the triggers are only worth it for far larger catalogues.
- A collection's pages depend on its own size, not the catalogue's: 2 to 7 ms by title with 500 books.

## Your collection

Status: built at `/`, linked from the account menu; the first page, shown after login and by the
"Bookshelf" title.

The books the user owns, from the shared catalogue: the same list as the main page (search, order, pages of 10, 50 or 100),
showing only their books. Each row shows the user's score of the book (five stars), the number of copies
("Copies · 2", read-only: they are changed in the book's dialog, see "Editing a book"), a "Read" checkbox and a
"Remove" button.
When other users share the collection, a "Linked" label stands beside its title, also on one author's books. Its
tooltip, shown on hover and keyboard focus and read by screen readers, names them (name and surname, or email).
It can be limited to one author's books (`/?author=<id>`, see "One author's books").

Decisions:

 - A collection is a row of `COLLECTIONS`, its books and their copies `COLLECTION_ITEMS`; `USERS.COLLECTION_ID` says
   which one is the user's. Several users can have the same one: they share its books and copies, each with their
   own read and score (`USER_BOOKS`, where a user may have no row for a book they neither read nor scored).
   Removing a book removes it for all of them, with those rows.
 - Linking a user to another's collection (`link_collection`) merges their books into it, the
   copies of a book in both added up (999 at most), and deletes their old collection. They keep their read and
   score. A user who already shares a collection has to be unlinked first: its books are not theirs alone to take
   along.
 - Unlinking a user (`unlink_collection`) gives them a new, empty collection and deletes their read and score; the
   books, those they brought included, stay with the others. The last user of a collection keeps it.
 - A book added to a collection, or removed from it, while its user is being linked is neither lost nor brought
   back: whichever comes second waits for the other, and runs again when the database refuses it.
 - Two users leaving a collection at the same instant, one of them deleted, can leave it with no user, and its books
   could not be deleted from the catalogue: every `init-db` deletes such collections (`delete_unused_collections`).
 - `COLLECTION_BOOKS` held all this up to 1.7.0. Revision `0009` (1.9.0) emptied it and dropped the trigger copying
   it to the new tables, and `0010` (1.10.0) drops it, a release later because deleting a catalogue book in 1.8.0
   still deleted the book's rows from it. So databases go through 1.8.0, then 1.9.0, one release at a time.
 - The collection has its own page; the main page stays the whole catalogue.
 - The collection is the first page: logging in, finishing the first-run wizard, the top bar's title and the
   error page's "Back to Bookshelf" lead to it, since a user mostly works with their own books. It is at `/`;
   the catalogue is at `/catalogue`.
 - The collection has the same "+" button as the main page (see "Adding a book"): the form carries
   `list=collection`, so adding a book, or adding the catalogue book whose ISBN was typed, comes back to the
   collection.
 - Books are added to the collection from the main page's rows, or from the add-book form when the ISBN typed is
   already in the catalogue (see "Adding a book"). Adding a book already in the collection changes nothing and
   says so.
 - Removing a book takes one click, with no confirmation: it only leaves the collection, and can be added again
   from the main page (with one copy).
 - Removing a book that is not in the collection (e.g. removed in another tab) shows
   an error saying so.
 - Adding a book that was deleted from the catalogue after the page was loaded answers 404, as for an unknown
   book.
 - Copies are between 1 and 999, as when adding a book. They are shown, not edited, in the rows: changing them
   is part of editing the book, so a row has no form of its own for them.
 - "Read" is the user's own: each user marks their copy (`USER_BOOKS.IS_READ`), and a book starts as not
   read, also when it is added to a collection. With htmx, ticking or unticking the checkbox saves it at once and
   the list reloads with "“Dune” marked as read." (or "not read"). Without JavaScript the row has a Save button
   for it, inside `<noscript>` so it is never shown otherwise. The catalogue shows no read status.
 - The score is the user's own too (`USER_BOOKS.SCORE`, 1 to 5, `NULL` until scored; the database checks
   the range): only books in their collection can be scored, and removing a book removes its score. A book
   starts unscored. The five stars under the authors are submit buttons (`name="score"`, `value` 1 to 5,
   `aria-pressed` on the score's), so they work without JavaScript too; clicking one sets that score ("“Dune”
   scored 4 of 5."), clicking the star of the current score clears it ("Score of “Dune” cleared."). While a score is
   sent, every star of the row is disabled, so a second click cannot send another. Pointing at a
   star previews that score in stamp ink (CSS only). The catalogue shows every user's median instead (see "Main
   page").
 - With htmx, the rows' buttons (add, remove, the stars) and the read checkbox reload only the list, keeping its search, order and page,
   with a message above it. Without JavaScript they are plain forms, and the server redirects back to the list
   with the same search, order and page and the message shown on it.
 - "Date added" orders the collection by when each book entered the catalogue: the collection does not record
   when a book joined it.

Known limitations:

 - Removing a book reloads the list, so the focus goes back to the top of the page.

## Authors

Status: built at `/authors`, linked from the account menu.

Every author in the catalogue, by surname then name ("Herbert, Frank"; "Homer" alone), with how many books are
theirs, a search box (name or surname, ignoring case; words of them on PostgreSQL) and pages of 10, 50 or 100 ("Show", as on the main page). An author's name opens their books; each
row's "Rename" opens a dialog to change the author's name and surname, for every book at once.

Decisions:

 - Any user may rename an author, as any user may edit any book. The rename is logged with who did it.
 - Same rules as an author row: the surname is required, the name optional (empty for authors known by one
   name), both trimmed, at most 127 characters.
 - Changing only the case ("frank herbert" to "Frank Herbert") renames the author in place, which editing a book
   cannot do.
 - Renaming to a name another author already has (ignoring case) merges the two, since a name and surname pair
   is unique: every book of the renamed author gets the other one, as that one is spelled, and the renamed author
   is deleted. A book that had both keeps one, in the other author's place. The confirmation says "merged into"
   instead of "renamed to". There is no separate merge action, and no confirmation step: the dialog says that a
   name already in use joins the two.
 - After renaming, the list reloads with a confirmation, keeping its search and page. Without JavaScript the
   Rename link opens a page (`/authors/<id>`) with the same form.

Technical details:

 - `bookshelf/models/authors/`: `list_authors`, `find_author` (`listing.py`) and `rename_author` (`renaming.py`), which runs in its own
   read-committed transaction (as `add_book`), so an author with the new name committed by someone else meanwhile
   is seen: the rename then becomes a merge into that author.
 - A merge first deletes the renamed author's links to books that already have the other author, then points the
   remaining links at the other author, then deletes the renamed author. If a book being added at that moment
   links the renamed author, it is kept with that book. After a merge a book's author order can skip a number
   (1, 3), which only the order matters for.

Known limitations:

 - A merge cannot be undone: the renamed author's spelling is gone, and splitting the books apart again means
   editing them one by one.

### One author's books

Status: built at `/catalogue?author=<id>` (the catalogue) and `/?author=<id>` (the user's own books by that
author). The first is linked from each name on the authors page and from the authors under each book in the
catalogue; the second from the authors under each book in the collection.

The catalogue limited to one author's books, headed "Books by Frank Herbert", with links to all books and to the
authors page. In the collection, "Your books by Frank Herbert", with links to all your books and to all books by
that author.

Decisions:

 - It is the main page's (or the collection's) list, not a page of its own: search, order, pages, the row buttons
   ("Add to collection"; "Read" and "Remove") and the edit dialog all work as in the whole list, and keep to the
   author. The list's links and forms carry the author
   along with its search, order and page, and saving a book in the dialog goes back to it.
 - The search searches only the author's books (title, any of their authors, ISBN).
 - An unknown or malformed author ID is a 404, as is an author merged away since the link was made.
 - An author under a book links to their books in the list it is shown in, so browsing the collection stays in
   the collection.

Technical details:

 - The filter is the `AUTHOR_FILTER` argument of `BOOK_MATCHES` or `MATCHING_BOOKS` (NULL for every book), so the list and count
   queries are unchanged; `list_books` and `list_collection` take `author_id`, and `author_filter()` in
   `routes/book_lists.py` reads it from a list's query string or form.
 - The book list queries also read each author's ID, for the links: `Author` has an optional `id`, which plays
   no part in comparing authors (still by name and surname).

