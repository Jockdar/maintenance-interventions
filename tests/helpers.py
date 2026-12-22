"""Helpers to prepare interventions. They call the services, never the web pages."""

from uuid import uuid4

from app.schemas.reports import Closure
from app.services import closure, lifecycle, stock

CLOSED_ID = "10000000-0000-4000-8000-000000000001"  # from 002_seed.sql


def fetch_one(pool, query, params=()):
    with pool.connection() as conn:
        return conn.execute(query, params).fetchone()


def user_id(pool, username="n.khender"):
    return fetch_one(pool, "SELECT id FROM app_user WHERE username = %s", (username,))["id"]


def technician_id(pool, code="T-001"):
    return fetch_one(pool, "SELECT id FROM technician WHERE employee_code = %s", (code,))["id"]


def equipment_id(pool, site="FES", code="PUMP-01"):
    return fetch_one(
        pool,
        """
        SELECT e.id FROM equipment e JOIN site s ON s.id = e.site_id
        WHERE s.code = %s AND e.code = %s
        """,
        (site, code),
    )["id"]


def create(pool, **changes):
    values = {
        "creation_key": uuid4(),
        "equipment_id": equipment_id(pool),
        "title": "Test intervention",
        "description": "",
        "priority": "medium",
        "author_id": user_id(pool),
        "reason": "Created by a test",
        **changes,
    }
    return lifecycle.create(pool, **values)


def assign(pool, intervention_id, code="T-001", reason="Assigned by a test"):
    return lifecycle.assign(
        pool,
        intervention_id,
        technician_id=technician_id(pool, code),
        author_id=user_id(pool),
        reason=reason,
    )


def start(pool, intervention_id, reason="Started by a test"):
    return lifecycle.start(pool, intervention_id, author_id=user_id(pool), reason=reason)


def cancel(pool, intervention_id, reason="Cancelled by a test"):
    return lifecycle.cancel(pool, intervention_id, author_id=user_id(pool), reason=reason)


def intervention_in(pool, status):
    """Returns the ID of an intervention in this status."""
    if status == "closed":
        return CLOSED_ID  # already closed in the demo data
    intervention_id = create(pool).intervention_id
    if status in ("assigned", "in_progress"):
        assign(pool, intervention_id)
    if status == "in_progress":
        start(pool, intervention_id)
    if status == "cancelled":
        cancel(pool, intervention_id)
    return intervention_id


def part_id(pool, reference):
    return fetch_one(pool, "SELECT id FROM part WHERE reference = %s", (reference,))["id"]


def reserve(pool, intervention_id, *lines, reservation_id=None):
    """reserve(pool, id, ("BRG-6204", 1), ("SEAL-40", 2))"""
    return stock.reserve(
        pool,
        intervention_id,
        reservation_id=reservation_id or uuid4(),
        lines=[{"part_id": part_id(pool, ref), "quantity": quantity} for ref, quantity in lines],
        author_id=user_id(pool),
    )


def quantities(pool, reference, site="FES"):
    """(physical, reserved)"""
    row = fetch_one(
        pool,
        """
        SELECT physical_qty, reserved_qty FROM stock
        JOIN site ON site.id = site_id JOIN part ON part.id = part_id
        WHERE site.code = %s AND part.reference = %s
        """,
        (site, reference),
    )
    return row["physical_qty"], row["reserved_qty"]


def stock_differences(pool):
    """Stock rows that are not the sum of their movements. Must always be empty."""
    with pool.connection() as conn:
        return conn.execute(
            """
            SELECT site_id, part_id, s.physical_qty, s.reserved_qty,
                   sum(m.physical_delta) AS physical, sum(m.reserved_delta) AS reserved
            FROM stock s
            LEFT JOIN stock_movement m USING (site_id, part_id)
            GROUP BY site_id, part_id
            HAVING s.physical_qty <> coalesce(sum(m.physical_delta), 0)
                OR s.reserved_qty <> coalesce(sum(m.reserved_delta), 0)
            """
        ).fetchall()


def inspection(**changes):
    return {
        "type": "inspection",
        "performed_at": "2026-12-20T10:30",
        "summary": "Quarterly inspection",
        "checklist": [{"item": "Guard in place", "ok": "true", "comment": ""}],
        "measurements": [
            {"name": "temperature", "unit": "C", "value": "92", "min": "20", "max": "80"}
        ],
        **changes,
    }


def repair(**changes):
    return {
        "type": "repair",
        "performed_at": "2026-12-20T10:30",
        "summary": "Bearing replaced",
        "symptoms": ["Abnormal noise"],
        "diagnosis": "Worn bearing",
        "actions": [{"description": "Bearing replaced", "duration_min": "45"}],
        **changes,
    }


def closing_form(report=None, **changes):
    values = {"operation_id": str(uuid4()), "reason": "Closed by a test"}
    return {**values, "report": report or repair(), **changes}


def close(pool, reports, intervention_id, form=None, username="n.khender"):
    return closure.close(
        pool, reports, intervention_id, form or closing_form(), user_id(pool, username)
    )


def add_pending_closure(pool, intervention_id, form=None):
    """Only step 1 of the closure, as if the application had stopped there."""
    data = Closure.model_validate(form or closing_form())
    return closure.open_closure(pool, intervention_id, data, user_id(pool))


def snapshot(pool, intervention_id):
    """Everything that a refused operation must leave unchanged."""
    with pool.connection() as conn:
        return {
            "intervention": conn.execute(
                "SELECT * FROM intervention WHERE id = %s", (intervention_id,)
            ).fetchone(),
            "events": conn.execute(
                "SELECT * FROM status_event WHERE intervention_id = %s ORDER BY id",
                (intervention_id,),
            ).fetchall(),
            **{
                table: conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
                for table in (
                    "stock", "reservation", "reservation_line", "stock_movement",
                    "closure_operation",
                )
            },
        }
