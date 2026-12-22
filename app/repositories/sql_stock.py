"""SQL for stock, reservations and movements. Nothing here commits."""

from pathlib import Path

QUERIES = Path(__file__).parents[2] / "sql" / "queries"
Q3 = (QUERIES / "q3_site_stock.sql").read_text(encoding="utf-8")
Q6 = (QUERIES / "q6_part_movements.sql").read_text(encoding="utf-8")


def site_stock(conn, site_id) -> list[dict]:
    return conn.execute(Q3, {"site_id": site_id}).fetchall()


def part_movements(conn, site_id, part_id, limit: int, offset: int) -> list[dict]:
    values = {"site_id": site_id, "part_id": part_id, "limit": limit, "offset": offset}
    return conn.execute(Q6, values).fetchall()


# Stock rows ------------------------------------------------------------------


def lock_rows(conn, site_id, part_ids: list[int]) -> list[dict]:
    """Locks the stock rows of these parts, always in the same order."""
    return conn.execute(
        """
        SELECT part_id, physical_qty, reserved_qty
        FROM stock
        WHERE site_id = %s AND part_id = ANY(%s)
        ORDER BY site_id, part_id
        FOR UPDATE
        """,
        (site_id, part_ids),
    ).fetchall()


def lock_reserved_rows(conn, intervention_id) -> None:
    """Locks the stock rows of the active reservations, always in the same order."""
    conn.execute(
        """
        SELECT 1
        FROM stock
        WHERE (site_id, part_id) IN (
            SELECT l.site_id, l.part_id
            FROM reservation_line l
            JOIN reservation r ON r.id = l.reservation_id
            WHERE r.intervention_id = %s AND r.status = 'active'
        )
        ORDER BY site_id, part_id
        FOR UPDATE
        """,
        (intervention_id,),
    )


def create_missing_row(conn, site_id, part_id) -> None:
    conn.execute(
        "INSERT INTO stock (site_id, part_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (site_id, part_id),
    )


def change(
    conn, *, site_id, part_id, kind, physical_delta, reserved_delta,
    operation_key, author_id, reservation_id=None,
) -> None:
    """Changes a stock row and records the movement: one never goes without the other."""
    conn.execute(
        """
        UPDATE stock
        SET physical_qty = physical_qty + %s, reserved_qty = reserved_qty + %s
        WHERE site_id = %s AND part_id = %s
        """,
        (physical_delta, reserved_delta, site_id, part_id),
    )
    # clock_timestamp() and not now(), for the same reason as the status events.
    conn.execute(
        """
        INSERT INTO stock_movement
            (operation_key, site_id, part_id, kind, physical_delta, reserved_delta,
             reservation_id, author_id, created_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp())
        """,
        (operation_key, site_id, part_id, kind, physical_delta, reserved_delta,
         reservation_id, author_id),
    )


def find_movement(conn, operation_key) -> dict | None:
    return conn.execute(
        """
        SELECT site_id, part_id, kind, physical_delta
        FROM stock_movement WHERE operation_key = %s LIMIT 1
        """,
        (operation_key,),
    ).fetchone()


# Reservations ----------------------------------------------------------------


def find_reservation(conn, reservation_id) -> dict | None:
    """The intervention and the quantities, as {part_id: quantity}."""
    rows = conn.execute(
        """
        SELECT r.intervention_id, l.part_id, l.quantity
        FROM reservation r
        JOIN reservation_line l ON l.reservation_id = r.id
        WHERE r.id = %s
        """,
        (reservation_id,),
    ).fetchall()
    if not rows:
        return None
    return {
        "intervention_id": rows[0]["intervention_id"],
        "quantities": {row["part_id"]: row["quantity"] for row in rows},
    }


def insert_reservation(conn, reservation_id, intervention_id, author_id) -> bool:
    """Returns False if this ID was already used."""
    return conn.execute(
        """
        INSERT INTO reservation (id, intervention_id, author_id) VALUES (%s, %s, %s)
        ON CONFLICT (id) DO NOTHING
        RETURNING id
        """,
        (reservation_id, intervention_id, author_id),
    ).fetchone() is not None


def insert_reservation_line(conn, reservation_id, site_id, part_id, quantity) -> None:
    conn.execute(
        """
        INSERT INTO reservation_line (reservation_id, site_id, part_id, quantity)
        VALUES (%s, %s, %s, %s)
        """,
        (reservation_id, site_id, part_id, quantity),
    )


def active_lines(conn, intervention_id) -> list[dict]:
    return conn.execute(
        """
        SELECT l.reservation_id, l.site_id, l.part_id, l.quantity
        FROM reservation_line l
        JOIN reservation r ON r.id = l.reservation_id
        WHERE r.intervention_id = %s AND r.status = 'active'
        ORDER BY l.site_id, l.part_id, l.reservation_id
        """,
        (intervention_id,),
    ).fetchall()


def end_active_reservations(conn, intervention_id, status) -> None:
    conn.execute(
        "UPDATE reservation SET status = %s WHERE intervention_id = %s AND status = 'active'",
        (status, intervention_id),
    )


def intervention_parts(conn, intervention_id) -> list[dict]:
    """All the parts of an intervention, for the detail page."""
    return conn.execute(
        """
        SELECT p.reference, p.name, l.quantity, r.status, r.created_at,
               u.full_name AS author_name
        FROM reservation r
        JOIN reservation_line l ON l.reservation_id = r.id
        JOIN part p ON p.id = l.part_id
        JOIN app_user u ON u.id = r.author_id
        WHERE r.intervention_id = %s
        ORDER BY r.created_at, r.id, p.reference
        """,
        (intervention_id,),
    ).fetchall()
