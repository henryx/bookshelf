# Bookshelf library webapp

## Project Overview
Bookshelf library webapp is a webapp to manage a book library built with Flask using Python.

## Stack
- **Frontend**: HTMX
- **Backend**: Flask
- **Language**: Python
- **Package** manager: uv
- **Styling**: Plain CSS
- **Database**: Firebird or PostgreSQL 18+ (`APP_DB_BACKEND`), through the SQLAlchemy ORM (`sqlalchemy-firebird` on `firebird-driver`, psycopg 3); migrations with Alembic
- **Hosting**: Self-hosted
- **Testing**: tox (run via `uv run tox`)

## Common Commands
- `uv sync`: Install dependencies
- `uv run dotenv -f dev.env run flask --app bookshelf run --debug`: Start the development server (needs the local Firebird from README.md)
- `uv run dotenv -f dev.env run flask --app bookshelf <command>`: Run a CLI command (`init-db`, `setup-token`, `create-admin`, `list-users`, …)
- `uv run alembic revision -m "<what it does>" --rev-id <next number, e.g. 0011>`: Make a migration revision (applied by `init-db`; `alembic upgrade` refuses)
- `uv run tox -e py3`: Run the test suite in parallel (pytest-xdist, up to 8 workers; Docker must be running: each worker starts its own Firebird via testcontainers; `-- -n0 <path>` for one process)
- `uv run tox -e py3-postgres`: The same test suite on PostgreSQL 18 (`TEST_DB_BACKEND=postgresql`; a container per worker). Run both for any database change
- `uv run tox -e e2e`: Run the browser tests of the scripts in `static/js/` (Playwright with Chromium, installed by the env; Docker must be running). Passing posargs replaces the default path: `uv run tox -e e2e -- tests/e2e -k banner`
- `uv run tox -e e2e-firefox`: The same browser tests in Firefox (the offline tests skip it: `skip_browser("firefox")`); run both for browser behaviour (e.g. events, `<dialog>`, suggestions)
- `uv run tox -e lint`: Run linter
- `uv run tox -e format`: Run formatter (`-- --check .` to only check, as CI does)
- `uv run tox -e type`: Run type check
- `uv run tox -e audit`: Run auditing
- `uv run tox -e report`: Run report coverage
- `gh run list --commit <sha>` / `gh run view <id>` / `gh run watch <id>`: Check a push's CI run (`tests.yml`, then the image and chart jobs); use `gh`, logged in, not the unauthenticated REST API (60 requests an hour). A newer push to the same branch cancels a running one (`cancel-in-progress`)

## Project Layout
- `bookshelf/__init__.py`: `create_app()`, error handlers, `SECURITY_HEADERS` (the CSP); `config.py`: `Config` (every `APP_*` variable); `wsgi.py`: gunicorn's `bookshelf.wsgi:app` (never debug mode); `gunicorn.conf.py` at the root, loaded from the working directory
- `bookshelf/cli/`: Flask CLI commands (`init-db` and `prune-login-failures` are the Helm chart's jobs); admin operations go through `common.require_admin`
- `bookshelf/db/`: `__init__.py` exports what the app uses. `engine.py` (Firebird as `firebird+bookshelf://`, PostgreSQL repeatable read by default; `backend_of()`), `app.py` (`get_session`, rolled back at teardown), `writes.py` (`execute_change`, `try_change`, `read_committed`, `retry_after_concurrent_change`, `retry_conflicts`), `errors.py` (`is_unique_violation`, `is_update_conflict`, …), `sql.py` (constructs compiled per backend), `orm.py` (the `*Row` tables; `SettingRow`'s `"VALUE"` is quoted, a reserved word), `baseline.py` (frozen 1.0.0 DDL), `changes.py` (`SchemaChange`, `KeyedChange`: Firebird changes needing a key dropped), `catalog.py` (catalog lookups per backend). `schema/`: `init_db` with its upgrade lock, `revisions.py` (one revision at a time; stamps pre-1.5.0 Firebird databases; `schema_behind`, the 503 check; `MIGRATIONS`, imported from here because the `migrations` fixture patches it here), `functions.py` (`FUNCTIONS`, per backend), `server.py` (PostgreSQL 18+ check)
- `bookshelf/migrations/`: Alembic revisions in `versions/` (`0001`…`0010`), `script.py.mako`, `env.py` (refuses `alembic upgrade`); `alembic.ini` at the root
- `bookshelf/models/`: domain logic in packages whose `__init__.py` is the API (`users`, `books`, `authors`, `collection_csv`). Non-obvious: user edits never leave no admin; `record_login` stores UTC; a login is a `USER_SESSIONS` row (`users/sessions.py`; routes log in and out through `routes/sessions.py`, never `login_user` directly); `books/isbn.py` holds ISBNs and serials' ISSNs (as their 977 barcode with add-on) and also gives Jinja filters; a collection is shared by the users with its `COLLECTION_ID` (`books/entries.py`, `books/linking.py`), read and score are each user's (`USER_BOOKS`, maybe no row); `books/lookup.py` asks Google Books, then OPAC SBN (Italian ISBNs, an undocumented endpoint), then Open Library; `collection_csv/columns.py` guards against spreadsheet formulas
- `bookshelf/routes/`: blueprints (`auth`, `main`, `suggestions`, `collection`, `authors`, `account`, `setup`, `admin`, `pwa`); `__init__.py` has `is_htmx()` / `htmx_redirect()`; `forms/` the Flask-WTF forms. `main/`'s modules register routes on import; `main/book_form.py` is what add and edit share (`change_rows()`: + and − rows without JS); `/books/new?book=<id>` adds a picked catalogue book to the collection. `book_lists.py`: list state (search, order, page, `?author=<id>`) shared by catalogue and collection. `setup.py` redirects everything (but static and `pwa`) to `/setup` until an admin exists. Google login only when `APP_GOOGLE_CLIENT_ID` / `_SECRET` are set
- `bookshelf/setup_token.py`: HMAC of `APP_SECRET_KEY`, so the same in every worker and pod; `flask setup-token` prints it
- `bookshelf/static/`: vendored htmx 2.0.11, `zxing/` (0.23.0, loaded on first scan) and `fonts/`; `sw.js` (service worker, read-only offline copies). `js/`: one independent IIFE per feature, deferred in `base.html`'s order (`errors.js` first, so a request clears the banner); a new script also goes in `sw.js`'s `PRECACHE`
- `bookshelf/templates/`: `_*.html` partials; those used by both book forms take `id_prefix` (`book-` add, `edit-book-` edit); `_book_list.html` / `_book_search.html` serve the catalogue and the collection; `_hero.html` the `hero(tall=False)` macro (tall, with the page-load reveal, on main, login and setup)
- `tests/conftest.py`: database container per worker (`TEST_DB_BACKEND`), `app` / `db_app` / `empty_db_app`, `other_conn`, `race` / `waiting`, `fail_statement`, `migrations(last=…)`; autouse `setup_complete` skips the wizard. `tests/raw_db.py`: `raw(session)` for the tests' own SQL on either backend (`?` parameters)
- `tests/e2e/`: Playwright against a live server (`live_server`, `reader_page`, `admin_page`); `base_url` comes from pytest-base-url (`pytest-playwright[base-url]`), not pytest-playwright's deprecated fallback. CI runners are slower: `wait_for_url` after following a link before typing into an htmx form, and assert only lasting states (not a dialog a quick action closes)
- `.github/`: `tests.yml` on every push, tag and pull request, then `docker.yml` (image: `latest` for `main`, plus version tags) and `helm.yml` (chart published on version tags only); `audit.yml` runs the audit alone every week; Dependabot updates weekly, with a one-week delay
- `deploy/helm/bookshelf-chart/`: the chart's `version` and `appVersion` must match `pyproject.toml` and the tag (the `versions` job): bump them together on release; resource names stay `bookshelf`; at most one in-cluster database (`firebird.enabled` or `postgresql.enabled`). Check with `helm lint` / `helm template` (needs `secretKey`, `database.password`, and `database.dsn` or an in-cluster database)
- `docs/`: requirements and decisions, in prose: `README.md` (index), `general.md`, `books.md`, `comics.md` (draft of a feature not built)
- `dev.env` (dev server) and `test.env` (tests) are deliberately separate: tests wipe tables

## Code Style
- Python:
  - Project uses 3.14 or greater (see `requires-python` in `pyproject.toml`). Use modern syntax:
    - `X | None` instead of `Optional[X]`
    - `list[str]` instead of `List[str]`
    - `dict[str, Any]` instead of `Dict[str, Any]`
    - `tuple[int, str]` instead of `Tuple[int, str]`
    - `type X = ...` for type aliases (Python 3.12)
  - Follow PEP 8 style guidelines
  - Use type hints for function signatures
  - Prefer f-strings for string formatting
  - Keep functions small and focused on a single responsibility
  - Remove imports, variables, or functions made unused by your own changes.
  - Avoid speculative abstractions for single-use code.
  - Match statements for enum/type dispatch where appropriate
  - No `Any` types - use proper type hints or `object`
  - Use early returns, avoid nested conditionals
  - Prefer composition to inheritance
- Docker:
  - Limit layers in Dockerfile
- Database (SQLAlchemy ORM, see README "Schema changes"):
  - Models query with the ORM on the mapped `*Row` classes of `bookshelf/db/orm.py` (`select()`, and `insert()`/`update()`/`delete()` through `execute_change`); they take a `Session`, commit their own writes, and return the dataclasses of `bookshelf/models/`, never ORM objects.
  - Use ORM statements, not `session.add()`, for writes whose errors are caught, and run them with `try_change` (a savepoint): a failed flush ends the transaction, and PostgreSQL also ends it at a failed statement.
  - No `text()` or raw SQL in models, and no backend's own syntax: what Firebird and PostgreSQL write differently is a construct of `bookshelf/db/sql.py` (add one there, compiled for both). `text()` is for migrations, `catalog.py`, `schema/` and tests only.
  - Never interpolate names or clauses into SQL; values only as bound parameters. Bind a Python string compared with no column as `literal(value, String(n))`: the dialect casts every parameter, and `VARCHAR` without a length is invalid.
  - Mapped column types carry no collation (the dialect would put it in each parameter's `CAST`, which Firebird refuses); the DDL keeps it (`UNICODE_CI`, on PostgreSQL a nondeterministic ICU collation of that name). Names are lower case (unquoted, so upper case in Firebird and lower case in PostgreSQL, as the DDL's unquoted names).
  - The schema changes only through Alembic revisions in `bookshelf/migrations/versions/`, made from `script.py.mako`: a list of guarded `SchemaChange`s (`upgrade` and `downgrade`, both rerunnable), compatible with the previous release's code. Never change a released revision, nor the frozen 1.0.0 DDL in `bookshelf/db/baseline.py`. Update `orm.py` to match, and test the revision on a database at the previous one (as `tests/test_migration_0002.py`), knowing the revisions up to its own only (`migrations(last="<its number>")`), so later ones do not break its checks.
  - `FUNCTIONS` (per backend, such as the book lists' search: `BOOK_MATCHES` on Firebird, `MATCHING_BOOKS` on PostgreSQL) are created or replaced on every `init_db`: edit them in place at any time, for both backends.
  - Every database change is tested on both backends (`py3` and `py3-postgres`); a test of one backend's own behaviour is marked `@pytest.mark.firebird` or `@pytest.mark.postgresql`.
- Other:
  - Write clear, descriptive commit messages

## Frontend aesthetics

Avoid generic AI aesthetics. Make creative, distinctive choices.

### Typography
- Never use Inter, Roboto, Open Sans, Lato, Arial, or system fonts.
- Body: Bricolage Grotesque. Display: Fraunces. Mono: JetBrains Mono.
- Use weight extremes: 200 vs 800, not 400 vs 600.
- Size jumps of 3x+, not 1.5x.

### Color & theme
- Commit to a single dominant color with one sharp accent.
- All colors live in CSS variables in `bookshelf/static/style.css`.
- Forbidden: purple-to-blue gradients on white backgrounds.

### Backgrounds
- Layered CSS gradients or geometric patterns over solid colors.
- Hero sections must have atmospheric depth.

### Motion
- CSS-only for non-React. Motion (formerly Framer Motion) for React.
- One well-orchestrated page-load reveal beats scattered micro-interactions.

## Working Style
- State assumptions before editing.
- If the task is ambiguous, ask one clarifying question.
- Turn each task into verifiable goals before coding.
- Prefer the smallest change that solves the problem.
- Touch only files needed for the requested change.
- Do not refactor unrelated code unless asked.
- Before finishing, verify with the narrowest relevant test.
- Do not commit files unless asked.
- When asked, format code before commit.
- do not touch `uv.lock` manually but use `uv` command to modify it.

## Critical Rules

### Error Handling
- NEVER swallow errors silently
- Always show user feedback for errors (Flask messages, HTMX response headers)
- Log errors with proper context for debugging

### Templates & HTMX
- Use template inheritance (`{% extends %}`, `{% block %}`)
- No inline `<script>`, `<style>`, `style=""` or `on*=` handlers: the Content-Security-Policy (`SECURITY_HEADERS` in `bookshelf/__init__.py`) blocks them. Put JS in `static/js/` (a file per feature, listed in `base.html` and `sw.js`'s `PRECACHE`) and CSS in `style.css`; `tests/e2e/test_csp.py` fails on any violation
- Create partial templates for HTMX responses (`_partial.html` naming)
- `_topbar.html` starts with the skip link, to `<main id="main">`; a page with more content in its hero after the bar (a search) sets `skip_to` to that element's id before including it
- Modal dialogs use `<dialog>` with `js/dialogs.js`: `data-dialog-open="<id>"` opens one, `data-dialog-close` closes it, content swapped by htmx into a closed dialog opens it, and `data-dialog-reset` on a dialog brings back the content it first opened with when the user closes it. Keep a no-JS fallback (a page or a dialog rendered `open`)
- When two forms can share a page (e.g. two dialogs), give their element ids a prefix (`_new_password_fields.html` takes `id_prefix`)
- Always include `hx-indicator` for loading states
- Handle `HX-Request` header for partial vs full page responses
- Elements inside an htmx form inherit its `hx-*` attributes (e.g. `hx-swap="outerHTML"`): give inner htmx elements their own `hx-target` and `hx-swap`
- Repeatable rows: a `[data-rows]` container with `[data-row]` rows, a `<template data-row-template>` (`__index__` placeholder), `[data-row-add]` / `[data-row-remove]` submit buttons (the server adds or removes the row without JavaScript)
- Suggestions: an input with `data-suggest`, `role="combobox"`, `aria-controls` and `hx-get` filling its `_suggestion_list.html` listbox with `<li role="option" data-value>` options, inside a `.suggest` wrapper (the form macros' `suggest=True` does this); `js/suggestions.js` sends the text as `q`, shows the list and handles the keys and the pick. Never a `<datalist>`: Firefox opens its dropdown only for the options there at the keystroke, not for those htmx adds after
- WTForms renders `data_*` / `aria_*` keyword arguments with hyphens but not `hx_*`: pass htmx attributes as a dict (`**{"hx-get": ...}`)

### Forms
- Use Flask-WTF (`FlaskForm`) for forms; keep CSRF protection enabled
- Validate with WTForms validators and `validate_<field>()` methods
- Always handle form errors in templates: a field's with `field_errors(id, errors)` (`_field_errors.html`) and its input given `**field_aria(id, errors, hint_id)` (`| xmlattr` on a plain tag), so screen readers tie them (`tests/test_field_errors.py`); the form's own in `role="alert"`
- Disable submit buttons during HTMX requests

## Testing
- Write failing test first (TDD)
- Use pytest fixtures in `conftest.py`
- Test behavior, not implementation
- Run tests before committing

## Communication
- Be concise.
- Call out trade-offs when multiple reasonable approaches exist.
- Push back if a safer or smaller approach would meet the goal.

## Releasing

A version is a git tag `vX.Y.Z` on `main`; its number has no `v` everywhere else (`pyproject.toml`, chart, image tag, about dialog). Only commit a release, tag or push when asked.

1. Set the version everywhere: `uv version X.Y.Z` (`pyproject.toml` and `uv.lock`), `version` and `appVersion` in `deploy/helm/bookshelf-chart/Chart.yaml`, and the two mentions in `README.md` (the `helm install … --version` example and the `APP_VERSION` example). The `versions` job fails if `pyproject.toml`, the chart and the tag differ.
2. In `CHANGELOG.md`, rename `## Unreleased` to `## X.Y.Z (YYYY-MM-DD)`. The next change that needs an entry opens a new `## Unreleased` above it.
3. Commit as `Release X.Y.Z`, push `main` and wait for its CI run to pass (`gh run watch <id>`).
4. Tag that commit and push the tag: `git tag vX.Y.Z`, `git push origin vX.Y.Z`. Once every check has passed, its run publishes the image `quay.io/enricobianchi/bookshelf:X.Y.Z` (also `X.Y` and `X`; `latest` follows `main`), then the chart `oci://quay.io/enricobianchi/bookshelf-chart`.
5. When that run has passed, create the GitHub release, which no workflow does: `gh release create vX.Y.Z --verify-tag --title "Bookshelf X.Y.Z" --notes-file <file>`. Its notes are the version's changelog entry, then "Install" (the image and the `helm install` command) and what upgrading needs (`init-db`, any new schema revision).

The quay.io login is in the repository's Actions secrets `QUAY_USERNAME` and `QUAY_PASSWORD`. Pre-releases are not set up.

## Ticket tracking

Every activity (feature, fix, refactoring, tooling, documentation) has a GitHub issue on `origin` (`henryx/bookshelf`, used with `gh`). The repository is public, so never put secrets or personal data in an issue, and ask before opening one that describes an unfixed vulnerability.

1. **Check** before starting: look for an issue covering the activity (`gh issue list --state all --search "<words>"`). Don't start any work (no code, tests or file changes) until this check is done. If GitHub is unreachable or `gh` is not logged in, stop and tell the user; don't work around it by preparing issues offline or fixing first.
2. **Open** one if none exists (`gh issue create --label enhancement`, or `bug`, `documentation`, `accessibility`): title, scope and an acceptance checklist, linking the section of `docs/` or `README.md` it concerns. If it comes from `TODO.md`, put the issue's number on its item there.
3. **Accept** it when work starts: assign it (`gh issue edit <N> --add-assignee @me`) and comment that the work has started. An open issue with no assignee is the backlog.
4. **Track** the status in the issue while working:
   - comment at each milestone: failing tests written, implementation done, commits pushed (with their hashes), and any decision or change of scope;
   - tick the acceptance checklist items as they are done (`gh issue edit <N> --body-file <file>`);
   - comment when it is blocked by another activity or waiting on someone (label `question` for the latter), and when work resumes.
5. **Close** it when every acceptance item is done and the commits are pushed: `gh issue close <N> --comment "<summary>"`, and remove its item from `TODO.md`. Reference it in each commit message as `Refs #N`, not `Fixes #N`, which would close it at the push.
