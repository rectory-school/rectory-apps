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
| `sis-sync` | Scheduled job, daily at 7:00 Eastern | `python manage.py sis_sync` |
| `email-*` | Scheduled jobs, one for each report email and send time | `python manage.py email_<report> --days-ahead <days>` |
| `send-queued-mail` | Scheduled job, 7:00 and 12:00 Eastern | `python manage.py send_queued_mail` |
| `safe-migrate` | Pre-deploy job | `python manage.py safemigrate` |
| `migrate` | Post-deploy job | `python manage.py migrate` |

Migrations run before the deploy unless they are marked `Safe.after_deploy()`, so an unmarked migration must work with the old version of the code still running. Mark anything that would break it, such as dropping a column, with `Safe.after_deploy()` and it will run in the post-deploy job instead. See [django-safemigrate](https://github.com/aspiredu/django-safemigrate) for details.

### Configuration

Environment variables are set in `.do/app.yaml` and read in [`core/settings.py`](core/settings.py). Changes made in the DigitalOcean control panel are overwritten by the next deploy.

This repository is public, so never commit secrets. To add one:

1. Add it as a GitHub Actions secret.
2. Pass it to the `deploy` job's `env` in `.github/workflows/deploy.yml`.
3. Reference it as `${NAME}` in `.do/app.yaml`, with `type: SECRET`.
