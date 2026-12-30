# syntax=docker/dockerfile:1

FROM python:3.13-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
# Copy only runtime source. Avoid leaking local .env/database files into the image.
COPY manage.py ./
COPY docker-entrypoint.sh ./
COPY config ./config
COPY apps ./apps
RUN chmod 0755 /app/docker-entrypoint.sh
RUN DJANGO_SECRET_KEY=collectstatic-build-only-0123456789 \
    BETTER_AUTH_SECRET=collectstatic-build-only-0123456789 \
    .venv/bin/python manage.py collectstatic --noinput

FROM python:3.13-slim
RUN groupadd --system gymlog && useradd --system --gid gymlog --home-dir /app gymlog
WORKDIR /app
COPY --from=build --chown=gymlog:gymlog /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PORT=8000
EXPOSE 8000
USER gymlog
ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["serve"]
