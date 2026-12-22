"""SQL for interventions and their history. Nothing here commits."""

from pathlib import Path

QUERIES = Path(__file__).parents[2] / "sql" / "queries"
Q1 = (QUERIES / "q1_interventions.sql").read_text(encoding="utf-8")
Q2 = (QUERIES / "q2_intervention.sql").read_text(encoding="utf-8")
Q5 = (QUERIES / "q5_history.sql").read_text(encoding="utf-8")
Q7 = (QUERIES / "q7_status_counts.sql").read_text(encoding="utf-8")

# The only filter clauses that can be added to Q1 and Q7. The values are always parameters.
FILTERS = {
    "site_id": "AND e.site_id = %(site_id)s",
    "status": "AND i.status = %(status)s",
    "priority": "AND i.priority = %(priority)s",
    "technician_id": "AND i.technician_id = %(technician_id)s",
    "date_from": "AND i.created_at >= %(date_from)s::date",
    "date_to": "AND i.created_at < %(date_to)s::date + 1",
}


def add_filters(query: str, filters: dict) -> str:
    """The final text of Q1 or Q7. The execution plan script uses it too."""
    clauses = [clause for name, clause in FILTERS.items() if name in filters]
    return query.replace("/* FILTERS */", "\n".join(clauses))


def search(conn, filters: dict, limit: int, offset: int) -> list[dict]:
    query = add_filters(Q1, filters)
    return conn.execute(query, {**filters, "limit": limit, "offset": offset}).fetchall()


def count_by_status(conn, filters: dict) -> dict[str, int]:
    """Counts per status with the other filters. The status filter itself is ignored."""
    others = {name: value for name, value in filters.items() if name != "status"}
    rows = conn.execute(add_filters(Q7, others), others).fetchall()
    return {row["status"]: row["total"] for row in rows}


def get(conn, intervention_id) -> dict | None:
    return conn.execute(Q2, {"intervention_id": intervention_id}).fetchone()


def lock(conn, intervention_id) -> dict | None:
    """Locks the intervention row until the end of the transaction."""
    return conn.execute(
        "SELECT id, status, technician_id FROM intervention WHERE id = %s FOR UPDATE",
        (intervention_id,),
    ).fetchone()


def get_site_id(conn, intervention_id) -> int:
    """The site of an intervention is the site of its equipment, never taken from the form."""
    return conn.execute(
        """
        SELECT e.site_id
        FROM intervention i
        JOIN equipment e ON e.id = i.equipment_id
        WHERE i.id = %s
        """,
        (intervention_id,),
    ).fetchone()["site_id"]


def insert(
    conn, creation_key, equipment_id, title, description, priority, external_ref=None
):
    """Returns the new ID, or None if this creation key was already used."""
    row = conn.execute(
        """
        INSERT INTO intervention
            (creation_key, equipment_id, title, description, priority, external_ref)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (creation_key) DO NOTHING
        RETURNING id
        """,
        (creation_key, equipment_id, title, description, priority, external_ref),
    ).fetchone()
    return row["id"] if row else None


def find_by_creation_key(conn, creation_key):
    row = conn.execute(
        "SELECT id FROM intervention WHERE creation_key = %s", (creation_key,)
    ).fetchone()
    return row["id"] if row else None


def find_by_external_ref(conn, external_ref) -> dict | None:
    """The content that an import compares with its record."""
    return conn.execute(
        """
        SELECT s.code AS site_code, e.code AS equipment_code, i.title, i.description, i.priority
        FROM intervention i
        JOIN equipment e ON e.id = i.equipment_id
        JOIN site s ON s.id = e.site_id
        WHERE i.external_ref = %s
        """,
        (external_ref,),
    ).fetchone()


def set_technician(conn, intervention_id, technician_id) -> None:
    conn.execute(
        "UPDATE intervention SET technician_id = %s WHERE id = %s",
        (technician_id, intervention_id),
    )


def set_status(conn, intervention_id, status) -> None:
    conn.execute(
        "UPDATE intervention SET status = %s WHERE id = %s", (status, intervention_id)
    )


def add_event(conn, intervention_id, from_status, to_status, author_id, reason) -> None:
    # clock_timestamp() and not now(): now() is the start of the transaction,
    # which can be earlier than the previous event if we waited for the lock.
    conn.execute(
        """
        INSERT INTO status_event
            (intervention_id, from_status, to_status, author_id, reason, created_at)
        VALUES (%s, %s, %s, %s, %s, clock_timestamp())
        """,
        (intervention_id, from_status, to_status, author_id, reason),
    )


def history(conn, intervention_id) -> list[dict]:
    return conn.execute(Q5, {"intervention_id": intervention_id}).fetchall()
