# syntax=docker/dockerfile:1
FROM python:3.13-slim AS python-base

FROM python-base AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /build
COPY --chmod=644 pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project
COPY codemeticulous ./codemeticulous
COPY schema ./schema
RUN uv sync --locked --no-dev --no-editable
COPY --chmod=644 scripts/smoke_release.py ./smoke_release.py

FROM python-base AS runtime
LABEL org.opencontainers.image.source="https://github.com/SciCodes/codemeticulous" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp
COPY --from=build /opt/venv /opt/venv
WORKDIR /work
USER 65532:65532
RUN --mount=type=bind,from=build,source=/build/smoke_release.py,target=/tmp/smoke_release.py \
    --mount=type=bind,from=build,source=/build/pyproject.toml,target=/tmp/pyproject.toml \
    python /tmp/smoke_release.py "$(python -c 'import tomllib; print(tomllib.load(open("/tmp/pyproject.toml", "rb"))["project"]["version"])')"
ENTRYPOINT ["codemeticulous"]
CMD ["--help"]
