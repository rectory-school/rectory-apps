# Rectory Apps

This is the open-source copy of the internally used Rectory School applications system.

## Deployment

Production runs on DigitalOcean App Platform, from a Docker image built with the [`Dockerfile`](Dockerfile). The image serves the app with gunicorn over WSGI (`core.wsgi`).

Every push to `main` runs the [Build and deploy](.github/workflows/deploy.yml) workflow, which:

1. Builds the image and pushes it to the GitHub Container Registry.
2. Deploys that image using the app spec in [`.do/app.yaml`](.do/app.yaml).
3. Publishes a GitHub release once the deploy succeeds.

Only one deploy runs at a time. If several pushes are waiting, only the newest is deployed.

### Components

All of these run the same image:

| Component | Type | Command |
| --- | --- | --- |
| `web` | Service | The Dockerfile's default (gunicorn) |
| `sis-sync` | Scheduled job, hourly | `python manage.py sis_sync` |
| `tick` | Scheduled job, hourly | `python manage.py tick` |
| `safe-migrate` | Pre-deploy job | `python manage.py safemigrate` |
| `migrate` | Post-deploy job | `python manage.py migrate` |

`sis-sync` runs on the hour. `tick` runs at five past: it queues the report emails that are due, and sends queued mail, so mail waits for the next run. A failed run of either raises a DigitalOcean alert.

Migrations run before the deploy unless they are marked `Safe.after_deploy()`, so an unmarked migration must work with the old version of the code still running. Mark anything that would break it, such as dropping a column, with `Safe.after_deploy()` and it will run in the post-deploy job instead. See [django-safemigrate](https://github.com/aspiredu/django-safemigrate) for details.

### Configuration

Environment variables are set in `.do/app.yaml` and read in [`core/settings.py`](core/settings.py). Changes made in the DigitalOcean control panel are overwritten by the next deploy.

`LOG_FORMAT` (`json` or `console`) and `LOG_LEVEL` control logging, which [`core/logging.py`](core/logging.py) describes along with the conventions for log calls.

[`gunicorn.conf.py`](gunicorn.conf.py) configures the web server. `GUNICORN_WORKERS` and `GUNICORN_THREADS` set the number of worker processes and the threads in each; both default to 1.

### Telemetry

Production sends traces, metrics and logs to [Dash0](https://www.dash0.com/) using OpenTelemetry, from the web service and both scheduled jobs. Logs still go to stdout as well, with the `trace_id` and `span_id` of the request or job that wrote them. [`core/telemetry.py`](core/telemetry.py) does the setup.

| Variable | Value in production |
| --- | --- |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | The Dash0 ingress for our region. Telemetry is off when this is unset, as it is locally. |
| `OTEL_EXPORTER_OTLP_HEADERS` | The Dash0 token, from the `DASH0_TOKEN` GitHub secret, and the dataset |
| `OTEL_SERVICE_NAME` | `rectory-apps` |
| `OTEL_RESOURCE_ATTRIBUTES` | The environment name, and the version, which is the release's tag |

Beyond what the OpenTelemetry libraries record, [`core/instrumentation.py`](core/instrumentation.py) adds what helps explain time spent outside the database:

- a span for each function decorated with `traced`, from [`core/tracing.py`](core/tracing.py), named for the function
- a `template.render` span around each template response (not around `render()` or `render_to_string()`)
- `app.cpu_time_ms` on each request span. Far less than the duration means the request was waiting, or waiting for a CPU.
- `code.file.path`, `code.line.number` and `code.function.name` on each query and outgoing request made by our own code

Each process also reports its memory, CPU, thread and garbage collection metrics.

Set `OTEL_SDK_DISABLED=true` to turn telemetry off. `runserver` is not instrumented; to try it locally, set the endpoint and run gunicorn.

### Secrets

This repository is public, so never commit secrets. To add one:

1. Add it as a GitHub Actions secret.
2. Pass it to the `deploy` job's `env` in `.github/workflows/deploy.yml`.
3. Reference it as `${NAME}` in `.do/app.yaml`, with `type: SECRET`.

## Admin access

The Django admin is patched so that the `accounts.admin_login` permission ("Can log into admin site") lets a user in, as `is_staff` does.

**Why:** `is_staff` is a flag on each user, so a group can't grant it. A permission can be given to a group, which makes admin access part of the role.

**How:** [`core/urls.py`](core/urls.py) replaces `admin.site.has_permission` with `patched_has_permission` from [`accounts/admin_staff_monkeypatch.py`](accounts/admin_staff_monkeypatch.py). The navigation bar and the `has_admin_access` template variable call the same function, so use it for any new "can this user reach the admin?" check.

**Limits:**

- It only gets a user into the admin. What they can see and change there still depends on their model permissions.
- Code that checks `is_staff` directly ignores the permission. That includes Django's `staff_member_required` decorator and hijack's default rule for who can impersonate users.
- Django's admin login form also requires `is_staff`. It isn't used here, because `core/urls.py` sends `/admin/login/` to the app's own login page.

The original reason for patching, rather than using a custom `AdminSite` subclass, was that admin autodiscovery didn't work with one. Django supports this through [`AdminConfig.default_site`](https://docs.djangoproject.com/en/5.2/ref/contrib/admin/#overriding-the-default-admin-site), which would be the way to replace the patch.
