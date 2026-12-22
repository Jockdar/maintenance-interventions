"""SQL for reference data. Nothing here commits.

The insert functions return False if the code already exists, the update functions
return False if the record does not exist.
"""

from pathlib import Path

QUERIES = Path(__file__).parents[2] / "sql" / "queries"
Q4 = (QUERIES / "q4_top_equipment.sql").read_text(encoding="utf-8")


def list_users(conn) -> list[dict]:
    return conn.execute("SELECT id, username, full_name FROM app_user ORDER BY id").fetchall()


def list_sites(conn) -> list[dict]:
    return conn.execute("SELECT id, code, name FROM site ORDER BY code").fetchall()


def list_equipment(conn) -> list[dict]:
    return conn.execute(
        """
        SELECT e.id, e.code, e.name, e.category, s.code AS site_code, s.name AS site_name
        FROM equipment e
        JOIN site s ON s.id = e.site_id
        ORDER BY s.code, e.code
        """
    ).fetchall()


def list_technicians(conn) -> list[dict]:
    return conn.execute(
        "SELECT id, employee_code, full_name, is_active FROM technician ORDER BY full_name"
    ).fetchall()


def get_technician(conn, technician_id) -> dict | None:
    return conn.execute(
        "SELECT id, full_name, is_active FROM technician WHERE id = %s", (technician_id,)
    ).fetchone()


def equipment_exists(conn, equipment_id) -> bool:
    return (
        conn.execute("SELECT 1 FROM equipment WHERE id = %s", (equipment_id,)).fetchone()
        is not None
    )


def find_site_id(conn, site_code) -> int | None:
    row = conn.execute("SELECT id FROM site WHERE code = %s", (site_code,)).fetchone()
    return row["id"] if row else None


def find_equipment(conn, site_id, code) -> dict | None:
    return conn.execute(
        "SELECT id, name, category FROM equipment WHERE site_id = %s AND code = %s",
        (site_id, code),
    ).fetchone()


def _inserted(conn, query, values) -> bool:
    return conn.execute(query + " ON CONFLICT DO NOTHING", values).rowcount == 1


def insert_equipment(conn, site_id, code, name, category) -> bool:
    return _inserted(
        conn,
        "INSERT INTO equipment (site_id, code, name, category) VALUES (%s, %s, %s, %s)",
        (site_id, code, name, category),
    )


def insert_site(conn, code, name) -> bool:
    return _inserted(conn, "INSERT INTO site (code, name) VALUES (%s, %s)", (code, name))


def insert_technician(conn, employee_code, full_name, is_active) -> bool:
    return _inserted(
        conn,
        "INSERT INTO technician (employee_code, full_name, is_active) VALUES (%s, %s, %s)",
        (employee_code, full_name, is_active),
    )


def insert_part(conn, reference, name) -> bool:
    return _inserted(conn, "INSERT INTO part (reference, name) VALUES (%s, %s)", (reference, name))


def update_equipment(conn, equipment_id, name, category) -> bool:
    return conn.execute(
        "UPDATE equipment SET name = %s, category = %s WHERE id = %s",
        (name, category, equipment_id),
    ).rowcount == 1


def update_site(conn, site_id, name) -> bool:
    return conn.execute(
        "UPDATE site SET name = %s WHERE id = %s", (name, site_id)
    ).rowcount == 1


def update_technician(conn, technician_id, full_name, is_active) -> bool:
    return conn.execute(
        "UPDATE technician SET full_name = %s, is_active = %s WHERE id = %s",
        (full_name, is_active, technician_id),
    ).rowcount == 1


def update_part(conn, part_id, name) -> bool:
    return conn.execute(
        "UPDATE part SET name = %s WHERE id = %s", (name, part_id)
    ).rowcount == 1


def top_equipment(conn, days: int) -> list[dict]:
    return conn.execute(Q4, {"days": days}).fetchall()


def get_site(conn, site_id) -> dict | None:
    return conn.execute("SELECT id, code, name FROM site WHERE id = %s", (site_id,)).fetchone()


def get_parts(conn, part_ids: list[int]) -> list[dict]:
    return conn.execute(
        "SELECT id, reference, name FROM part WHERE id = ANY(%s) ORDER BY reference",
        (part_ids,),
    ).fetchall()


def list_parts(conn) -> list[dict]:
    return conn.execute("SELECT id, reference, name FROM part ORDER BY reference").fetchall()


def get_username(conn, user_id) -> str:
    return conn.execute(
        "SELECT username FROM app_user WHERE id = %s", (user_id,)
    ).fetchone()["username"]
