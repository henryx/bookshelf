# General

The frontend is built with the HTMX library and works as a PWA, so that it can be installed on mobile devices.

## Database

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
the matching revision (see the [main README](../README.md), "Schema changes").

## Responses and security headers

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

## JavaScript and accessibility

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

## Installation and offline use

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
collection is shown (see "[Your collection](books.md#your-collection)"); otherwise the login page shows an error. A
persistent cookie then lets the user move around the webapp without logging in again, until it expires or the user logs
out, after which the next page shown is the login page.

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
`APP_LOGIN_BLOCK_MINUTES` (see the [main README](../README.md)). The CLI is not limited.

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

For the books the other user already has, the admin has three choices. *Keep theirs*, the default, adds only the books
they lack and leaves theirs as they are, so copying twice changes nothing. *Add these copies to theirs* makes their
copies of a book both have the sum of the two, up to 999 (the most a form takes). *Replace their whole collection*
removes their books first, so their collection becomes a copy of this one.

The list then reloads saying what changed ("2 books added, 1 book removed"), and the copy is logged with the admin who
made it. A collection cannot be copied to its own user, nor to one who shares it, and neither is offered. The copy is one
transaction: all of it or nothing. If the other user adds one of the books at the same moment, it is run again and treats
that book as one they already have.

**Sharing a collection.** The details dialog has a "Shared collection" form. For a user with a collection of their own,
the admin picks another user and confirms: the user's books are merged into the other's collection, which both then
share (see "[Your collection](books.md#your-collection)" for what that means), and the list reloads saying what changed
("1 book added, 2 with more copies"). For a user who shares a collection, the form names who with, and "Unlink",
confirmed too, gives them an empty collection again while the books stay with the others. Only admins link and unlink,
and on the web only.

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

Most of these operations are also available as CLI commands (see the [main README](../README.md)):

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
"[Collection CSV import and export](books.md#collection-csv-import-and-export)").

A new password needs the current one, so a session left open on a shared device cannot be used to take the account over. A
wrong current password is refused and logged, and counts towards the login limits of the email and IP (see "Login page"),
so a stolen session cannot guess it without limit: over them the change is refused (429) even with the right password. A
right one clears the email's failures from that IP, as a login does. Changing the password ends the user's sessions on
other devices ("remember me" cookie included), like an admin's reset, but keeps this one, so the user stays logged in.

Role and lock state are not on this page, and saving it never changes them, even if an admin changes them in the meantime.
