"""SQL for closure operations. Nothing here commits."""

from psycopg.types.json import Jsonb


def lock(conn, intervention_id) -> dict | None:
    """Locks the closure operation of an intervention, if there is one."""
    return conn.execute(
        """
        SELECT id, status, author_id, reason
        FROM closure_operation WHERE intervention_id = %s FOR UPDATE
        """,
        (intervention_id,),
    ).fetchone()


def get(conn, intervention_id) -> dict | None:
    """Reads the closure operation without locking it."""
    return conn.execute(
        "SELECT id, status, report_payload FROM closure_operation WHERE intervention_id = %s",
        (intervention_id,),
    ).fetchone()


def list_for_reports(conn, operation_ids: list[str]) -> list[dict]:
    """The state of the closures of a whole page of reports, in one query."""
    return conn.execute(
        """
        SELECT c.id::text AS id, c.status, i.title, u.full_name AS author_name
        FROM closure_operation c
        JOIN intervention i ON i.id = c.intervention_id
        JOIN app_user u ON u.id = c.author_id
        WHERE c.id = ANY(%s::uuid[])
        """,
        (operation_ids,),
    ).fetchall()


def insert_pending(
    conn, operation_id, intervention_id, report_type, payload: dict, reason, author_id
) -> bool:
    """Returns False if this operation ID was already used."""
    return conn.execute(
        """
        INSERT INTO closure_operation
            (id, intervention_id, report_type, report_payload, reason, author_id)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO NOTHING
        RETURNING id
        """,
        (operation_id, intervention_id, report_type, Jsonb(payload), reason, author_id),
    ).fetchone() is not None


def complete(conn, operation_id) -> None:
    """The temporary copy of the report is erased: the final one is in MongoDB."""
    conn.execute(
        """
        UPDATE closure_operation
        SET status = 'completed', report_payload = NULL, completed_at = clock_timestamp()
        WHERE id = %s
        """,
        (operation_id,),
    )
