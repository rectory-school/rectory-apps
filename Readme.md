# Rectory Apps

This is the open-source copy of the Rectory School enrichment system.

## Local development

Development runs in Docker, from [`compose.yaml`](compose.yaml): the app, with your source mounted into it, a Postgres database, and an [Aspire dashboard](https://aspire.dev/dashboard/standalone/) for telemetry.

```sh
docker compose up --build
docker compose exec web python manage.py createsuperuser  # while it is up
```

The site is at http://localhost:8000. Migrations are applied each time the `web` service starts. It runs gunicorn, as production does, and reloads when you change the code.

The application only reads environment variables, which `compose.yaml` sets. To change one that it takes from your environment, such as the Blackbaud credentials, set it in your shell or in a `.env` file at the root of the repository. Only Compose reads that file. A variable that `compose.yaml` doesn't list is not passed to the app.

Anything else runs in a new container, whether or not the site is up:

```sh
docker compose run --rm web python manage.py tick      # the hourly email job: due report emails, mail sending
docker compose run --rm web python manage.py sis_sync  # needs the BLACKBAUD_* variables
docker compose run --rm web uv run pytest
```

Nothing runs `tick` or `sis_sync` on a schedule locally. Email is written to `scratch/emails/`.

### Traces and logs

The app is instrumented as it is in production, and sends to the Aspire dashboard at http://localhost:18898, which needs no login. Anything it holds is lost when it stops. `tick` and `sis_sync` report to it too, while it is running; without it they log export errors and take a few seconds longer to exit.

Its HTTP API returns the same data as JSON, which suits scripts and coding agents:

```sh
curl 'http://localhost:18898/api/telemetry/traces?limit=5'
curl 'http://localhost:18898/api/telemetry/traces?hasError=true'
curl 'http://localhost:18898/api/telemetry/traces/<trace id>'
curl 'http://localhost:18898/api/telemetry/logs?limit=50'
```

Logs also go to `docker compose logs web`. Set `LOG_FORMAT=json` for one JSON object per line, or `OTEL_SDK_DISABLED=true` to turn telemetry off.

- After changing dependencies, rebuild with `docker compose build`.
- `docker compose down` stops everything, and `docker compose down -v` also deletes the database.
- Each git worktree has its own containers and database. To have a second site up at the same time, give it other ports: `WEB_PORT=8001 ASPIRE_PORT=18899 docker compose up`. Delete a worktree's database with `docker compose down -v` before removing the worktree.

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

Environment variables are set in `.do/app.yaml` and declared in [`core/env.py`](core/env.py). An empty variable counts as unset, and a value that can't be read, such as `ture` for a boolean, stops the app from starting. Changes made in the DigitalOcean control panel are overwritten by the next deploy.

`LOG_FORMAT` (`json` or `console`) and `LOG_LEVEL` control logging, which [`core/logging.py`](core/logging.py) describes along with the conventions for log calls.

[`gunicorn.conf.py`](gunicorn.conf.py) configures the web server. `GUNICORN_WORKERS` and `GUNICORN_THREADS` set the number of worker processes and the threads in each; both default to 1.

### Telemetry

Production sends traces, metrics and logs to [Dash0](https://www.dash0.com/) using OpenTelemetry, from the web service and both scheduled jobs. Logs still go to stdout as well, with the `trace_id` and `span_id` of the request or job that wrote them. [`core/telemetry.py`](core/telemetry.py) does the setup.

| Variable | Value in production |
| --- | --- |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | The Dash0 ingress for our region. Telemetry is off when this is unset. |
| `OTEL_EXPORTER_OTLP_HEADERS` | The Dash0 token, from the `DASH0_TOKEN` GitHub secret, and the dataset |
| `OTEL_SERVICE_NAME` | `rectory-apps` |
| `OTEL_RESOURCE_ATTRIBUTES` | The environment name, and the version, which is the release's tag |

Beyond what the OpenTelemetry libraries record, [`core/instrumentation.py`](core/instrumentation.py) adds what helps explain time spent outside the database:

- a span for each function decorated with `traced`, from [`core/tracing.py`](core/tracing.py), named for the function
- a `template.render` span around each template response (not around `render()` or `render_to_string()`)
- `app.cpu_time_ms` on each request span. Far less than the duration means the request was waiting, or waiting for a CPU.
- `code.file.path`, `code.line.number` and `code.function.name` on each query and outgoing request made by our own code

Each process also reports its memory, CPU, thread and garbage collection metrics.

Set `OTEL_SDK_DISABLED=true` to turn telemetry off. `runserver` is not instrumented, so local development [runs gunicorn](#traces-and-logs).

### Secrets

This repository is public, so never commit secrets. To add one:

1. Add it as a GitHub Actions secret.
2. Pass it to the `deploy` job's `env` in `.github/workflows/deploy.yml`.
3. Reference it as `${NAME}` in `.do/app.yaml`, with `type: SECRET`.
