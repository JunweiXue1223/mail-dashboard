"""Offline DB checks: models compile for Postgres and the migration matches them."""
import io
import re
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

import app.db.models  # noqa: F401
from app.db.base import Base

BACKEND = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {"users", "jobs", "email_logs", "interview_preps"}


def _migration_sql() -> str:
    buf = io.StringIO()
    cfg = Config(str(BACKEND / "alembic.ini"), output_buffer=buf)
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("sqlalchemy.url", "postgresql+asyncpg://u:p@localhost/x")
    command.upgrade(cfg, "head", sql=True)
    return buf.getvalue()


def _tables(sql: str) -> dict[str, set[str]]:
    """table -> column names and constraint names from CREATE TABLE statements."""
    out = {}
    for name, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\)", sql, re.S):
        items = set()
        for line in body.strip().splitlines():
            line = line.strip().rstrip(",")
            m = re.match(r"CONSTRAINT (\w+)", line)
            items.add(m.group(1) if m else line.split()[0])
        out[name] = items
    for name, item in re.findall(r"ALTER TABLE (\w+) ADD (?:COLUMN|CONSTRAINT) (\w+)", sql):
        out[name].add(item)
    return out


def _indexes(sql: str) -> set[str]:
    return set(re.findall(r"CREATE (?:UNIQUE )?INDEX (\w+)", sql))


def test_models_define_expected_tables():
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_vector_and_jsonb_columns_compile_for_postgres():
    ddl = str(CreateTable(Base.metadata.tables["users"]).compile(dialect=postgresql.dialect()))
    assert "resume_embedding VECTOR(768)" in ddl
    ddl = str(CreateTable(Base.metadata.tables["interview_preps"])
              .compile(dialect=postgresql.dialect()))
    assert "questions_and_answers JSONB NOT NULL" in ddl


def test_migration_matches_models():
    sql = _migration_sql()
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql

    model_sql = "\n".join(
        str(CreateTable(t).compile(dialect=postgresql.dialect())) + ";"
        for t in Base.metadata.sorted_tables
    )
    migrated = {k: v for k, v in _tables(sql).items() if k != "alembic_version"}
    assert migrated == _tables(model_sql)

    model_indexes = {i.name for t in Base.metadata.tables.values() for i in t.indexes}
    assert _indexes(sql) == model_indexes
