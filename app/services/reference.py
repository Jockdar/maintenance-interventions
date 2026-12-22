"""Reference data: sites, equipment, technicians and parts.

They are created and edited, never deleted: the history refers to them.
A code cannot be changed after the creation.
"""

from app.repositories import sql_reference
from app.services.errors import BusinessError

LIST = {
    "sites": sql_reference.list_sites,
    "equipment": sql_reference.list_equipment,
    "technicians": sql_reference.list_technicians,
    "parts": sql_reference.list_parts,
}
INSERT = {
    "sites": sql_reference.insert_site,
    "equipment": sql_reference.insert_equipment,
    "technicians": sql_reference.insert_technician,
    "parts": sql_reference.insert_part,
}
UPDATE = {
    "sites": sql_reference.update_site,
    "equipment": sql_reference.update_equipment,
    "technicians": sql_reference.update_technician,
    "parts": sql_reference.update_part,
}
# The unique code of each kind: its column, and its name in a message.
CODE = {
    "sites": ("code", "Site code"),
    "equipment": ("code", "Equipment code"),
    "technicians": ("employee_code", "Employee code"),
    "parts": ("reference", "Part reference"),
}


def list_records(pool, kind: str) -> list[dict]:
    with pool.connection() as conn:
        return LIST[kind](conn)


def get_record(pool, kind: str, record_id: int) -> dict:
    for record in list_records(pool, kind):
        if record["id"] == record_id:
            return record
    raise _not_found()


def create(pool, kind: str, data: dict) -> None:
    with pool.connection() as conn:
        place = ""
        if kind == "equipment":
            site = sql_reference.get_site(conn, data["site_id"])
            if site is None:
                raise BusinessError(
                    "unknown_site", "This site does not exist. Nothing was created."
                )
            place = f" at {site['name']}"
        # The unique constraint decides: two users can send the same code together.
        if not INSERT[kind](conn, **data):
            column, name = CODE[kind]
            raise BusinessError(
                "duplicate_code",
                f"{name} {data[column]} already exists{place}. Nothing was created.",
            )


def update(pool, kind: str, record_id: int, data: dict) -> None:
    with pool.connection() as conn:
        if not UPDATE[kind](conn, record_id, **data):
            raise _not_found()


def top_equipment(pool, days: int) -> list[dict]:
    with pool.connection() as conn:
        return sql_reference.top_equipment(conn, days)


def _not_found() -> BusinessError:
    return BusinessError("record_not_found", "This record does not exist. Nothing was changed.")
