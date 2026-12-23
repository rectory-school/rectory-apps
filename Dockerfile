FROM python:3.14-bookworm AS uv-base

WORKDIR /app

RUN pip install pip==26.2.1
RUN pip install uv==0.12.5

FROM uv-base AS python-builder

COPY pyproject.toml uv.lock /app/

RUN python -m venv --copies /app/.venv
RUN . /app/.venv/bin/activate && uv sync --locked --no-dev

# For local development with compose.yaml, which mounts the source over /app.
# The virtualenv is outside of it, so the mount can't hide it.
FROM uv-base AS dev

ENV UV_PROJECT_ENVIRONMENT=/opt/venv
ENV PATH=/opt/venv/bin:$PATH
# Compiled files record source paths, so ones shared with the host through the
# mount would point tracebacks at files that aren't there
ENV PYTHONPYCACHEPREFIX=/var/cache/pycache

COPY pyproject.toml uv.lock /app/
RUN uv sync --locked
# The browser for the end-to-end tests, and the system libraries it needs
RUN playwright install --with-deps --only-shell chromium

# Keep this stage last, so that it is what gets built when no target is named
FROM python:3.14-slim-bookworm AS prod

COPY --from=python-builder /app/.venv /app/.venv/

ENV PATH=/app/.venv/bin:$PATH

WORKDIR /app
COPY . ./

RUN python manage.py collectstatic --no-input
EXPOSE 8000

CMD ["gunicorn"]