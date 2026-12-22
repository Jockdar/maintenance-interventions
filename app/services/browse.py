"""Reading interventions and reference data for the pages. Nothing is modified here."""

from pymongo.errors import PyMongoError

from app.repositories import reports as report_repository
from app.repositories import sql_closures, sql_interventions, sql_reference, sql_stock
from app.services import lifecycle
from app.services.errors import BusinessError

PAGE_SIZE = 20


def search_interventions(pool, filters: dict, page: int = 1) -> dict:
    """One page of results. One extra row is read to know if a next page exists."""
    with pool.connection() as conn:
        rows = sql_interventions.search(
            conn, filters, limit=PAGE_SIZE + 1, offset=(page - 1) * PAGE_SIZE
        )
    return {"rows": rows[:PAGE_SIZE], "page": page, "has_next": len(rows) > PAGE_SIZE}


def count_by_status(pool, filters: dict) -> dict[str, int]:
    """Number of interventions per status, for the tabs of the list."""
    with pool.connection() as conn:
        return sql_interventions.count_by_status(conn, filters)


def get_intervention(pool, intervention_id) -> dict:
    with pool.connection() as conn:
        intervention = sql_interventions.get(conn, intervention_id)
        if intervention is None:
            raise BusinessError(
                "intervention_not_found", "This intervention does not exist. Nothing was changed."
            )
        history = sql_interventions.history(conn, intervention_id)
        parts = sql_stock.intervention_parts(conn, intervention_id)
    closure_pending = intervention["closure_status"] == "pending"
    return {
        "intervention": intervention,
        "history": history,
        "closure_pending": closure_pending,
        "parts": parts,
        "actions": lifecycle.available_actions(
            intervention["status"], closure_pending=closure_pending
        ),
    }


def get_report(reports, intervention: dict) -> dict:
    """The final report. Its state explains why there may be none to show."""
    if intervention["closure_status"] == "pending":
        return {"state": "pending"}
    if intervention["closure_status"] is None:
        return {"state": "none"}
    try:
        report = report_repository.find_by_intervention(reports, intervention["id"])
    except PyMongoError:
        return {"state": "unavailable"}
    return {"state": "final" if report else "missing", "content": report}


def search_reports(pool, reports, filters: dict, page: int = 1) -> dict:
    """One page of reports from MongoDB, completed with their closures from PostgreSQL."""
    try:
        found = report_repository.search(
            reports, filters, limit=PAGE_SIZE + 1, offset=(page - 1) * PAGE_SIZE
        )
    except PyMongoError as error:
        raise BusinessError(
            "reports_unavailable",
            "The reports cannot be loaded, because MongoDB is not available. "
            "Nothing was changed.",
        ) from error
    rows = found[:PAGE_SIZE]
    with pool.connection() as conn:
        closures = sql_closures.list_for_reports(conn, [row["_id"] for row in rows])
    by_id = {closure["id"]: closure for closure in closures}
    for row in rows:
        row["id"] = row["_id"]
        row["closure"] = by_id.get(row["_id"])  # None if PostgreSQL does not know it
    return {"rows": rows, "page": page, "has_next": len(found) > PAGE_SIZE}


def list_users(pool) -> list[dict]:
    with pool.connection() as conn:
        return sql_reference.list_users(conn)


def list_equipment(pool) -> list[dict]:
    with pool.connection() as conn:
        return sql_reference.list_equipment(conn)


def list_sites(pool) -> list[dict]:
    with pool.connection() as conn:
        return sql_reference.list_sites(conn)


def list_technicians(pool, only_active: bool = False) -> list[dict]:
    with pool.connection() as conn:
        technicians = sql_reference.list_technicians(conn)
    return [t for t in technicians if t["is_active"] or not only_active]


def list_parts(pool) -> list[dict]:
    with pool.connection() as conn:
        return sql_reference.list_parts(conn)
