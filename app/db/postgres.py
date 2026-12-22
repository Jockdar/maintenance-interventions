"""PostgreSQL connection pool."""

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from app.config import MOROCCO


def create_pool(database_url: str) -> ConnectionPool:
    # The pool is opened when the application starts, not when it is created.
    # check: a connection broken by a database restart is replaced before use.
    return ConnectionPool(
        database_url,
        kwargs={"row_factory": dict_row, "options": f"-c timezone={MOROCCO.key}"},
        min_size=1,
        max_size=10,
        timeout=5,
        open=False,
        check=ConnectionPool.check_connection,
    )


def is_available(pool: ConnectionPool) -> bool:
    try:
        with pool.connection() as conn:
            conn.execute("SELECT 1")
        return True
    except (psycopg.Error, PoolTimeout):
        return False
