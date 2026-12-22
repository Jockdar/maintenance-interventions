"""Lifecycle of an intervention: create, assign, start, cancel.

Closing also involves MongoDB: see closure.py.

Each function opens one PostgreSQL transaction with "with pool.connection()":
it commits at the end of the block, and rolls back if an error is raised.
"""

from app.repositories import sql_interventions, sql_reference
from app.services import stock
from app.services.errors import BusinessError
from app.services.shared import Result, lock_intervention, refuse_if_closure_pending

ALLOWED_TRANSITIONS = {
    ("open", "assigned"),
    ("assigned", "in_progress"),
    ("in_progress", "closed"),
    ("open", "cancelled"),
    ("assigned", "cancelled"),
    ("in_progress", "cancelled"),
}

# Proposed in the forms and editable. Cancelling has none: the user must type it.
DEFAULT_REASONS = {
    "create": "Intervention created",
    "assign": "Technician assigned",
    "start": "Work started",
    "close": "Work completed",
}

# How a refusal names each target status.
ACTION_WORDS = {
    "assigned": "assigned",
    "in_progress": "started",
    "closed": "closed",
    "cancelled": "cancelled",
}


def create(
    pool, *, creation_key, equipment_id, title, description, priority, author_id, reason
) -> Result:
    _require_reason(reason)
    with pool.connection() as conn:
        if not sql_reference.equipment_exists(conn, equipment_id):
            raise BusinessError(
                "equipment_not_found",
                "This equipment does not exist. No intervention was created.",
            )
        new_id = sql_interventions.insert(
            conn, creation_key, equipment_id, title, description, priority
        )
        if new_id is None:
            existing_id = sql_interventions.find_by_creation_key(conn, creation_key)
            return Result(existing_id, already_done=True)
        sql_interventions.add_event(conn, new_id, None, "open", author_id, reason)
        return Result(new_id)


def assign(pool, intervention_id, *, technician_id, author_id, reason) -> Result:
    _require_reason(reason)
    with pool.connection() as conn:
        intervention = lock_intervention(conn, intervention_id)
        if intervention["status"] == "assigned":
            if intervention["technician_id"] == technician_id:
                return Result(intervention_id, already_done=True)
            raise BusinessError(
                "already_assigned",
                "This intervention is already assigned to another technician, "
                "and it cannot be reassigned. Nothing was changed.",
            )
        check_transition(intervention["status"], "assigned")

        technician = sql_reference.get_technician(conn, technician_id)
        if technician is None:
            raise BusinessError(
                "technician_not_found", "This technician does not exist. Nothing was changed."
            )
        if not technician["is_active"]:
            raise BusinessError(
                "technician_inactive",
                f"{technician['full_name']} is not active and cannot be assigned. "
                "Nothing was changed.",
            )
        sql_interventions.set_technician(conn, intervention_id, technician_id)
        change_status(conn, intervention, "assigned", author_id, reason)
        return Result(intervention_id)


def start(pool, intervention_id, *, author_id, reason) -> Result:
    _require_reason(reason)
    with pool.connection() as conn:
        intervention = lock_intervention(conn, intervention_id)
        if intervention["status"] == "in_progress":
            return Result(intervention_id, already_done=True)
        check_transition(intervention["status"], "in_progress")
        change_status(conn, intervention, "in_progress", author_id, reason)
        return Result(intervention_id)


def cancel(pool, intervention_id, *, author_id, reason) -> Result:
    _require_reason(reason)
    with pool.connection() as conn:
        # Lock order: the intervention, its closure operation, then the stock rows.
        intervention = lock_intervention(conn, intervention_id)
        if intervention["status"] == "cancelled":
            return Result(intervention_id, already_done=True)
        check_transition(intervention["status"], "cancelled")
        refuse_if_closure_pending(
            conn, intervention_id, "it cannot be cancelled. Nothing was changed."
        )
        stock.release_parts(conn, intervention_id, author_id)
        change_status(conn, intervention, "cancelled", author_id, reason)
        return Result(intervention_id)


def available_actions(status: str, *, closure_pending: bool) -> list[str]:
    """Actions that the detail page can offer. The services check again."""
    if closure_pending:
        return ["resume"]
    return {
        "open": ["assign", "cancel"],
        "assigned": ["start", "reserve", "cancel"],
        "in_progress": ["reserve", "close", "cancel"],
    }.get(status, [])


def _require_reason(reason: str) -> None:
    if not reason.strip():
        raise BusinessError("reason_required", "A reason is required. Nothing was changed.")


def check_transition(from_status: str, to_status: str) -> None:
    if (from_status, to_status) not in ALLOWED_TRANSITIONS:
        raise BusinessError(
            "transition_refused",
            f"This intervention is {from_status.replace('_', ' ')}, "
            f"so it cannot be {ACTION_WORDS[to_status]}. Nothing was changed.",
        )


def change_status(conn, intervention: dict, to_status: str, author_id, reason) -> None:
    """Writes the status and its event, in the transaction of the caller."""
    sql_interventions.set_status(conn, intervention["id"], to_status)
    sql_interventions.add_event(
        conn, intervention["id"], intervention["status"], to_status, author_id, reason
    )
