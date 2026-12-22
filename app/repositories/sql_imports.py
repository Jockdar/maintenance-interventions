"""SQL for import runs and their lines. Nothing here commits."""

# Any fixed number, used only by the imports.
IMPORT_LOCK = 501


def lock_imports(conn) -> None:
    """Waits until no other import is running. Released by the commit or the rollback."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (IMPORT_LOCK,))


def insert_run(conn, kind, filename, author_id, file_error=None) -> int:
    return conn.execute(
        """
        INSERT INTO import_run (kind, filename, accepted, file_error, author_id)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (kind, filename, file_error is None, file_error, author_id),
    ).fetchone()["id"]


def insert_line(conn, run_id, position, record_key, outcome, reason) -> None:
    conn.execute(
        """
        INSERT INTO import_line (import_run_id, position, record_key, outcome, reason)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (run_id, position, record_key, outcome, reason),
    )


RUNS = """
    SELECT r.id, r.kind, r.filename, r.accepted, r.file_error, r.created_at,
           u.full_name AS author_name,
           count(*) FILTER (WHERE l.outcome = 'inserted') AS inserted,
           count(*) FILTER (WHERE l.outcome = 'updated') AS updated,
           count(*) FILTER (WHERE l.outcome = 'skipped') AS skipped,
           count(*) FILTER (WHERE l.outcome = 'rejected') AS rejected
    FROM import_run r
    JOIN app_user u ON u.id = r.author_id
    LEFT JOIN import_line l ON l.import_run_id = r.id
"""


def list_runs(conn, limit: int) -> list[dict]:
    return conn.execute(
        RUNS + "GROUP BY r.id, u.full_name ORDER BY r.id DESC LIMIT %s", (limit,)
    ).fetchall()


def get_run(conn, run_id) -> dict | None:
    return conn.execute(
        RUNS + "WHERE r.id = %s GROUP BY r.id, u.full_name", (run_id,)
    ).fetchone()


def list_lines(conn, run_id) -> list[dict]:
    return conn.execute(
        """
        SELECT position, record_key, outcome, reason
        FROM import_line WHERE import_run_id = %s ORDER BY position
        """,
        (run_id,),
    ).fetchall()
