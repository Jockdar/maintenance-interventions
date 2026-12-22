"""Preparation of the PostgreSQL test database, for the tests and the concurrency demo."""

import os
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

SQL_DIR = Path(__file__).parent.parent / "sql"
TEST_DATABASE_URL = os.environ["TEST_DATABASE_URL"]
TEST_DATABASE_NAME = conninfo_to_dict(TEST_DATABASE_URL)["dbname"]

# This database is erased, so refuse anything that is not clearly a test database.
if not TEST_DATABASE_NAME.endswith("_test"):
    raise RuntimeError(f"Refusing to erase database '{TEST_DATABASE_NAME}'")


def create_if_missing() -> None:
    admin_url = make_conninfo(TEST_DATABASE_URL, dbname="postgres")
    with psycopg.connect(admin_url, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DATABASE_NAME,)
        ).fetchone()
        if not exists:
            conn.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DATABASE_NAME))
            )


def erase(conn) -> None:
    conn.execute("DROP SCHEMA public CASCADE")
    conn.execute("CREATE SCHEMA public")


def load_demo_data(conn) -> None:
    for name in ("001_schema.sql", "002_seed.sql"):
        conn.execute((SQL_DIR / name).read_text(encoding="utf-8"))
