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

`sis-sync` runs on the hour. `tick` runs at five past: it queues the report emails that are due, and sends queued mail, so mail waits for the next run. It also deletes mail that is over a year old. A failed run of either raises a DigitalOcean alert.

`sis-sync` fails, and changes nothing, if Blackbaud leaves out all of the records of some type that are in use, or more than half of them. Courses, classes and enrollments are replaced each school year, and many students leave, so they only count as in use until their enrollments end. If the records really have gone, run `BLACKBAUD_ALLOW_MASS_DEACTIVATION=true python manage.py sis_sync` once from the console.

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
