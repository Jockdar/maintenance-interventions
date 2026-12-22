"""Imports of the equipment catalog (JSON) and of the intervention requests (XML)."""

from uuid import uuid4

from app.repositories import sql_imports, sql_interventions, sql_reference
from app.schemas.import_files import REQUEST_FIELDS, FileRefused, read_records
from app.services.errors import BusinessError

RUNS_SHOWN = 50


def import_file(pool, *, kind, filename, content: bytes, author_id) -> int:
    """Imports a file and returns the ID of its saved run."""
    try:
        records = read_records(kind, content)
    except FileRefused as refusal:
        # Nothing is imported, but the refused run is saved with its errors.
        with pool.connection() as conn:
            return sql_imports.insert_run(
                conn, kind, filename, author_id, file_error="\n".join(refusal.errors)
            )

    # One transaction for the whole file: an unexpected error cancels everything.
    with pool.connection() as conn:
        sql_imports.lock_imports(conn)  # always the first statement
        run_id = sql_imports.insert_run(conn, kind, filename, author_id)
        first_positions = {}
        for position, record in enumerate(records, start=1):
            key = _record_key(kind, record)
            try:
                if key in first_positions:
                    raise BusinessError(
                        "duplicate_key",
                        f"Same key as record {first_positions[key]} of this file. "
                        "Only the first one is processed.",
                    )
                first_positions[key] = position
                # Inside a transaction, this block is a savepoint: if the record
                # is rejected, only its own changes are cancelled.
                with conn.transaction():
                    if kind == "equipment_json":
                        outcome, reason = _import_equipment(conn, record)
                    else:
                        outcome, reason = _import_request(conn, record, filename, author_id)
            except BusinessError as error:
                outcome, reason = "rejected", error.message
            sql_imports.insert_line(conn, run_id, position, " / ".join(key), outcome, reason)
        return run_id


def _record_key(kind: str, record: dict) -> tuple:
    if kind == "equipment_json":
        return (record["site_code"], record["code"])
    return (record["external_ref"],)


def _import_equipment(conn, record: dict) -> tuple[str, str]:
    """New equipment is inserted, changed equipment is updated, identical equipment is skipped.

    If the site is unknown, the record is rejected.
    """
    site_id = sql_reference.find_site_id(conn, record["site_code"])
    if site_id is None:
        raise BusinessError(
            "unknown_site", f"Unknown site {record['site_code']}. An import never creates a site."
        )
    existing = sql_reference.find_equipment(conn, site_id, record["code"])
    if existing is None:
        inserted = sql_reference.insert_equipment(
            conn, site_id, record["code"], record["name"], record["category"]
        )
        if not inserted:  # created on the Reference data page at this very moment
            raise BusinessError(
                "created_meanwhile", "Another user has just created this equipment."
            )
        return "inserted", "New equipment"
    changed = [field for field in ("name", "category") if existing[field] != record[field]]
    if not changed:
        return "skipped", "Already in the catalog, same content"
    sql_reference.update_equipment(conn, existing["id"], record["name"], record["category"])
    return "updated", f"Changed: {', '.join(changed)}"


def _import_request(conn, record: dict, filename: str, author_id) -> tuple[str, str]:
    """A new request creates an open intervention. A known one is skipped, never modified.

    If the site or the equipment is unknown, the record is rejected.
    """
    existing = sql_interventions.find_by_external_ref(conn, record["external_ref"])
    if existing is not None:
        if all(existing[field] == record[field] for field in REQUEST_FIELDS):
            return "skipped", "Already imported"
        return "skipped", "Already imported, differences not applied"

    site_code, equipment_code = record["site_code"], record["equipment_code"]
    site_id = sql_reference.find_site_id(conn, site_code)
    if site_id is None:
        raise BusinessError(
            "unknown_site", f"Unknown site {site_code}, for equipment {equipment_code}."
        )
    equipment = sql_reference.find_equipment(conn, site_id, equipment_code)
    if equipment is None:
        raise BusinessError(
            "unknown_equipment", f"Unknown equipment {equipment_code} at site {site_code}."
        )
    intervention_id = sql_interventions.insert(
        conn,
        uuid4(),
        equipment["id"],
        record["title"],
        record["description"],
        record["priority"],
        external_ref=record["external_ref"],
    )
    sql_interventions.add_event(
        conn, intervention_id, None, "open", author_id, f"Imported from {filename}"
    )
    return "inserted", "New intervention, open"


def list_runs(pool) -> list[dict]:
    with pool.connection() as conn:
        return sql_imports.list_runs(conn, RUNS_SHOWN)


def get_run(pool, run_id) -> dict:
    with pool.connection() as conn:
        run = sql_imports.get_run(conn, run_id)
        if run is None:
            raise BusinessError("import_not_found", "This import does not exist. Nothing was changed.")
        return {"run": run, "lines": sql_imports.list_lines(conn, run_id)}
