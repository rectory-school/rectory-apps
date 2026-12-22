# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Internal applications for Rectory School (Django 5.2, Python 3.14, Bootstrap 4). This repository is public: never commit secrets or real student or staff data.

## Working agreements

- When asked to do work, always open a draft pull request for it.
- Write PR descriptions for human readers, not LLMs.
- Leave out of PR descriptions anything CI enforces, such as tests passing. Do say when new tests have been added.
- Always write tests with pytest.
- Never mock in tests unless there is no other feasible option.

## Commands

Python dependencies are managed with `uv`, front-end libraries with `yarn`.

```sh
uv sync                          # includes dev dependencies
yarn install --frozen-lockfile   # needed for collectstatic, and so for tests using `static_files`

uv run python manage.py migrate  # SQLite (db.sqlite3) unless DATABASE_URL is set
uv run python manage.py createsuperuser
DEBUG=true uv run python manage.py runserver
uv run python manage.py email_all_signups --days-ahead 0 --no-send # queue a report email without sending
```

These are the PR checks, along with a Docker image build:

```sh
uv run ruff format --check .
uv run ruff check .
uv run python manage.py makemigrations --dry-run --check
uv run pytest
```

A single test: `uv run pytest enrichment/test_signups.py::test_facilitator_skips_unavailable_signup`. `-k <expr>` also works.

`mypy` is configured but is not part of CI and does not currently pass.

Settings come from environment variables or a `.env` file (see `core/settings.py`). Locally, email is written to `scratch/emails/`, and login is native username and password when `GOOGLE_OAUTH_CLIENT_ID` is unset.

Other management commands: `sis_sync` (needs the `BLACKBAUD_*` settings), `make_sample_emails` (renders every enrichment email, then rolls back its sample data), `show_permissions`.

## Architecture

- `blackbaud`: a read-only mirror of the school's SIS, plus queries over it. Other apps build on these models.
- `enrichment`: advisors assign their advisees to teachers' options for dated time slots, with scheduled email reports.
- `stored_mail`: a database-backed outgoing mail queue.
- `accounts`: an email-keyed `User` (no username), with Google, emailed-link and native login.
- `nav`: template tags for the permission-aware navigation bar.

### SIS data

`blackbaud/sync.py` pulls from Blackbaud's OneRoster API. Records are matched on `sis_id` and are never deleted, only marked `active=False`, so queries usually need to filter on `active`. Enrollments are also date-bounded (`begin_date`/`end_date`).

"Advisory" is not a SIS concept. Staff mark courses (`AdvisoryCourse`) and schools (`AdvisorySchool`) in the admin, and `blackbaud/advising.py:get_advisees` derives advisor/advisee pairs from them.

SIS records link to logins only by email: `AcademicRequestMiddleware` sets `request.student` and `request.teacher` that way. If `SyncConfig.teacher_group` is set, the sync creates users for active teachers and makes the group exactly those users.

### Enrichment

`enrichment/slots.py:GridGenerator` is the single place that works out which options are available for each student and slot, which are "preferred" (taught by one of the student's teachers), and whether a cell is editable (lockout time, admin lock, admin-only options). The assignment views, the save endpoint (`views.assign`), the weekly report and the emails all go through it, so change these rules there. It works on immutable `Grid*` NamedTuples rather than model instances. Passing `user=None` (as emails do) grants no permissions.

A `Signup` can become invalid after the fact, when its option is later made unavailable, so consumers check `GridSignup.assignment_is_valid`.

### Jobs and email

Periodic work is management commands run by DigitalOcean scheduled jobs (`.do/app.yaml`). `sis_sync` runs daily at 7:00 Eastern, an hour before the Monday rush of enrichment assignments. Each report email has a `queue_*(start, end)` function in `enrichment/emails.py` that only creates `OutgoingMessage` rows. Its `email_*` management command (scheduled in `.do/app.yaml`, which is where send times live) and the admin's "Send now" call it, then `stored_mail/sending.py:send_queued`, which sends everything ready one message at a time. `send_queued_mail` retries failures (at least an hour apart) until `discard_after`. Sender, additional addresses and whether a report sends on schedule are a `django-solo` settings page per report. Nothing polls the database, so it can scale to zero. Feature code should queue mail this way rather than send it directly (login links are the exception).

### Permissions and admin

Most management happens in the Django admin. `core/urls.py` monkeypatches `admin.site.has_permission` so that `accounts.admin_login` grants access as `is_staff` does, and routes admin login to the app's own login page. Custom admin actions must declare `permissions=["change"]`; add new ones to `core/test_admin_actions.py`.

## Migrations and deployment

Every push to `main` deploys to DigitalOcean. Migrations run *before* the new code is live (`safemigrate`), so they must work with the old code unless marked `safe = Safe.after_deploy()` (for example, when dropping a column).

Production environment variables live in `.do/app.yaml`, which overwrites control panel changes on each deploy. See `Readme.md` for how to add a secret.
