FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir .
COPY alembic.ini ./
COPY alembic ./alembic

# Run as a non-root user.
RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000
# The server does not migrate on startup: several instances starting together would race.
# Migrations run once per deploy instead (Cloud Run Job: `alembic upgrade head`; locally,
# docker-compose.yml overrides the command). Cloud Run sets $PORT.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
