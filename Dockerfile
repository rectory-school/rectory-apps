FROM python:3.14-bookworm AS python-builder

WORKDIR /app

RUN pip install pip==26.2.1
RUN pip install uv==0.12.5

COPY pyproject.toml uv.lock /app/

RUN python -m venv --copies /app/.venv
RUN . /app/.venv/bin/activate && uv sync --locked --no-dev

FROM python:3.14-slim-bookworm AS prod
RUN apt-get update && apt-get install -y postgresql-client

COPY --from=python-builder /app/.venv /app/.venv/

ENV PATH=/app/.venv/bin:$PATH

WORKDIR /app
COPY . ./

RUN python manage.py collectstatic --no-input
EXPOSE 8000

CMD ["gunicorn"]