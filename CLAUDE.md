# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Enrichment management for Rectory School (Django 5.2, Python 3.14). This repository is public: never commit secrets or real student or staff data.

## Working agreements

- When asked to do work, always open a draft pull request for it.
- Write PR descriptions for human readers, not LLMs.
- Leave out of PR descriptions anything CI enforces, such as tests passing. Do say when new tests have been added.
- Always write tests with pytest.
- Never mock in tests unless there is no other feasible option.

## Commands

Development runs in Docker (`compose.yaml`), so run commands in the `web` service, not on the host. A host `uv run pytest` uses SQLite, and doesn't get the settings that Compose provides. Third-party front-end libraries are committed under `static/vendor/`, each with a README saying how to update it.

```sh
docker compose up --build  # the site on http://localhost:8000, traces on http://localhost:18898 (WEB_PORT, ASPIRE_PORT)

docker compose run --rm web <command>  # anything else, whether or not the site is up
docker compose run --rm web python manage.py createsuperuser
docker compose run --rm web python manage.py tick      # the hourly email job: due report emails, mail sending
docker compose run --rm web python manage.py sis_sync  # hourly in production; needs the BLACKBAUD_* settings
docker compose down  # stop everything; -v also deletes the database
```

Dependencies are managed with `uv`, including dev dependencies. After changing them, run `docker compose build`.

These are the PR checks, along with a Docker image build. Prefix each with `docker compose run --rm web`:

```sh
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run deptry .
uv run python manage.py makemigrations --dry-run --check
uv run pytest
```

CI and Compose both run the tests on Postgres, which production uses.

A single test: `docker compose run --rm web uv run pytest enrichment/test_signups.py::test_facilitator_skips_unavailable_signup`. `-k <expr>` also works.

`e2e/` drives the site in a headless browser, and runs as part of `pytest`. The `screenshot` fixture saves pages to `scratch/e2e/screenshots/`, which CI shows in a comment on the PR, with the images held in a `screenshots-pr-<number>` pre-release until the PR closes. A failed test leaves a Playwright trace under `scratch/e2e/`.

`mypy` requires annotations everywhere but tests and migrations. A new test module has to be added to the list of them in `pyproject.toml`, or mypy asks for annotations in it too. Keep `django-stubs` on the same minor version as Django.

Settings come only from environment variables, each declared in `core/env.py`. Compose sets them, filling some in from the shell or a `.env` file that the application itself never reads; add a new setting to `compose.yaml` if it is needed locally. Locally, email is written to `scratch/emails/`, and login is native username and password when `GOOGLE_OAUTH_CLIENT_ID` is unset.

To see what a request or job did, query the local Aspire dashboard, which holds the traces and logs from the running stack:

```sh
curl 'http://localhost:18898/api/telemetry/traces?limit=5'  # also hasError=true
curl 'http://localhost:18898/api/telemetry/traces/<trace id>'
curl 'http://localhost:18898/api/telemetry/logs?limit=50'
```

Other management commands: `make_sample_emails` (renders every enrichment email, then rolls back its sample data), `show_permissions`.

## Architecture

- `blackbaud`: a read-only mirror of the school's SIS, plus queries over it. Other apps build on these models.
- `enrichment`: advisors assign their advisees to teachers' options for dated time slots, with scheduled email reports.
- `stored_mail`: a database-backed outgoing mail queue.
- `accounts`: an email-keyed `User` (no username), with Google and native login.

### SIS data

`blackbaud/sync.py` pulls from Blackbaud's OneRoster API. Records are matched on `sis_id` and are never deleted, only marked `active=False`, so queries usually need to filter on `active`. Enrollments are also date-bounded (`begin_date`/`end_date`).

"Advisory" is not a SIS concept. Staff mark courses (`AdvisoryCourse`) and schools (`AdvisorySchool`) in the admin, and `blackbaud/advising.py:get_advisees` derives advisor/advisee pairs from them.

SIS records link to logins only by email. If `SyncConfig.teacher_group` is set, the sync creates users for active teachers and makes the group exactly those users.

### Enrichment

`enrichment/slots.py:GridGenerator` is the single place that works out which options are available for each student and slot, which are "preferred" (taught by one of the student's teachers), and whether a cell is editable (lockout time, admin lock, admin-only options). The assignment views, the save endpoint (`views.assign`), the reports and the emails all go through it, so change these rules there. It works on immutable `Grid*` NamedTuples rather than model instances. Passing `user=None` (as emails do) grants no permissions.

A `Signup` can become invalid after the fact, when its option is later made unavailable, so consumers check `GridSignup.assignment_is_valid`.

### Jobs and email

There is no background worker. DigitalOcean runs two scheduled jobs, which leaves the database idle in between: `sis_sync` on the hour, and `tick` (`core/management/commands/tick.py`) at five past. `tick` turns each due `EmailConfig` into `OutgoingMessage` rows (at most once a day, at a whole hour), and sends the queue, retrying failures on later ticks until `discard_after`. It deletes messages after a year. Feature code should queue mail this way rather than send it directly.

### Logging

The access log (`core/middleware.py`) records the full URL path of each request, so don't put secrets in URL paths.

In production, logs, traces and metrics also go to Dash0 (`core/telemetry.py`). Don't put names or email addresses in log fields or span attributes; add any field that holds them to `PERSONAL_LOG_FIELDS`.

### Permissions and admin

Most management happens in the Django admin. Admin access needs `is_staff`, superusers included, and `core/urls.py` routes admin login to the app's own login page. Custom admin actions must declare `permissions=["change"]`; add new ones to `core/test_admin_actions.py`.

## Migrations and deployment

Every push to `main` deploys to DigitalOcean. Migrations run *before* the new code is live (`safemigrate`), so they must work with the old code unless marked `safe = Safe.after_deploy()` (for example, when dropping a column).

Each app's `migrations/max_migration.txt` names its latest migration (`django-linear-migrations`), so two branches that add a migration to the same app conflict in git. `makemigrations` keeps the file up to date. To resolve a conflict, run `uv run python manage.py rebase_migration <app_label>`.

Production environment variables live in `.do/app.yaml`, which overwrites control panel changes on each deploy. See `Readme.md` for how to add a secret.
