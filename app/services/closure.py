"""Closing an intervention with its report.

PostgreSQL and MongoDB cannot share a transaction, so the closure has three steps:

1. PostgreSQL: record the operation as pending, with a copy of the report.
2. MongoDB: save the report.
3. PostgreSQL: consume the parts, close the intervention, complete the operation.

If something fails after step 1, the operation stays pending. "resume" calls steps 2
and 3 again with the stored operation, without doing anything twice.
"""

import os
from datetime import datetime

from pymongo.errors import PyMongoError

from app.repositories import reports as report_repository
from app.repositories import sql_closures, sql_interventions, sql_reference
from app.schemas.reports import Closure
from app.services import stock
from app.services.errors import BusinessError
from app.services.lifecycle import change_status, check_transition
from app.services.shared import Result, lock_intervention


def close(
    pool, reports, intervention_id, form: dict, author_id, *, simulate_interruption=False
) -> Result:
    # Step 0: an invalid form raises ValidationError here, before any write.
    closure = Closure.model_validate(form)

    payload = open_closure(pool, intervention_id, closure, author_id)
    if payload is None:
        return Result(intervention_id, already_done=True)
    save_report(reports, payload)
    if simulate_interruption:
        # Demo only: stops the whole application at once, like a power cut.
        os._exit(1)
    complete_closure(pool, intervention_id)
    # Even if a resume completed step 3 before us, it closed with this same report.
    return Result(intervention_id)


def resume(pool, reports, intervention_id) -> Result:
    """Finishes a pending closure: steps 2 and 3, with the report kept by step 1."""
    with pool.connection() as conn:
        operation = sql_closures.get(conn, intervention_id)
    if operation is None:
        raise _nothing_to_complete()
    if operation["status"] == "completed":
        return Result(intervention_id, already_done=True)
    save_report(reports, operation["report_payload"])
    return complete_closure(pool, intervention_id)


def open_closure(pool, intervention_id, closure: Closure, author_id) -> dict | None:
    """Step 1. Returns the report to save, or None if the intervention is already closed."""
    with pool.connection() as conn:
        intervention = lock_intervention(conn, intervention_id)
        existing = sql_closures.lock(conn, intervention_id)
        if existing is not None and existing["status"] == "completed":
            return None
        if existing is not None:
            raise BusinessError(
                "closure_pending",
                "A closure of this intervention is already pending, with its own report. "
                "The report you just sent was not saved, and nothing was changed.",
            )
        check_transition(intervention["status"], "closed")

        details = sql_interventions.get(conn, intervention_id)
        payload = {
            "_id": str(closure.operation_id),
            "schema_version": 1,
            "intervention_id": str(intervention_id),
            "site_code": details["site_code"],
            "equipment_code": details["equipment_code"],
            "author": sql_reference.get_username(conn, author_id),
            **closure.report.model_dump(mode="json"),
        }
        inserted = sql_closures.insert_pending(
            conn, closure.operation_id, intervention_id, closure.report.type,
            payload, closure.reason, author_id,
        )
        if not inserted:
            raise BusinessError(
                "operation_id_reused",
                "This form was already used to close another intervention. "
                "The report was not saved, and nothing was changed.",
            )
        return payload


def save_report(reports, payload: dict) -> None:
    """Step 2. The payload is JSON, which has no date type: MongoDB gets a real date."""
    document = {**payload, "performed_at": datetime.fromisoformat(payload["performed_at"])}
    try:
        report_repository.save(reports, document)
    except PyMongoError as error:
        raise BusinessError(
            "report_not_saved",
            "The intervention is not closed: MongoDB did not confirm that the report was saved. "
            "The closure is pending and can be resumed. "
            "A copy of the report is kept, and stock and status are unchanged.",
        ) from error


def complete_closure(pool, intervention_id) -> Result:
    """Step 3. Everything in one transaction: all of it is done, or nothing."""
    with pool.connection() as conn:
        # Lock order: the intervention, its closure operation, then the stock rows.
        intervention = lock_intervention(conn, intervention_id)
        operation = sql_closures.lock(conn, intervention_id)
        if operation is None:
            raise _nothing_to_complete()
        if operation["status"] == "completed":
            return Result(intervention_id, already_done=True)

        # The author is the one who sent the report, even if another user resumes.
        author_id = operation["author_id"]
        check_transition(intervention["status"], "closed")
        stock.consume_parts(conn, intervention_id, author_id)
        change_status(conn, intervention, "closed", author_id, operation["reason"])
        sql_closures.complete(conn, operation["id"])
        return Result(intervention_id)


def _nothing_to_complete() -> BusinessError:
    return BusinessError(
        "no_closure", "This intervention has no closure to resume. Nothing was changed."
    )
