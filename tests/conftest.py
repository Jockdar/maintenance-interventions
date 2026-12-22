"""Fixtures. The tests use real databases, separate from the demo databases."""

import os

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.db.mongo import create_client
from app.db.postgres import create_pool
from scripts import test_database as database
from scripts.init_mongo import create_indexes
from scripts.test_database import SQL_DIR, TEST_DATABASE_URL  # noqa: F401 (used by test_schema)

TEST_MONGO_DB = os.environ["TEST_MONGO_DB"]
if not TEST_MONGO_DB.endswith("_test"):
    raise RuntimeError(f"Refusing to run tests on database '{TEST_MONGO_DB}'")

# From here on, the application itself also uses the test databases.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["MONGO_DB"] = TEST_MONGO_DB
os.environ["DEMO_MODE"] = "false"  # the tests that need it turn it on


@pytest.fixture(scope="session")
def test_database():
    """Creates the PostgreSQL test database if it does not exist."""
    database.create_if_missing()


@pytest.fixture
def empty_db(test_database):
    """Connection to a PostgreSQL test database without any table."""
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        database.erase(conn)
        yield conn


@pytest.fixture
def seeded_db(empty_db):
    """Connection to a test database with the schema and the demo data."""
    database.load_demo_data(empty_db)
    return empty_db


@pytest.fixture
def pool(seeded_db):
    """The same pool as the application, on the test database. For the service tests."""
    with create_pool(TEST_DATABASE_URL) as test_pool:
        yield test_pool


@pytest.fixture
def mongo_db():
    """Empty MongoDB test database."""
    with create_client(os.environ["MONGO_URL"]) as client:
        client.drop_database(TEST_MONGO_DB)
        yield client[TEST_MONGO_DB]


@pytest.fixture
def reports(mongo_db):
    """The empty collection of reports, with its indexes."""
    create_indexes(mongo_db)
    return mongo_db.reports


@pytest.fixture
def client(seeded_db, mongo_db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
