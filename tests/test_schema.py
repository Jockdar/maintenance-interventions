"""The SQL scripts run on an empty database and the demo data is consistent."""

import psycopg

from tests.conftest import SQL_DIR


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_schema_runs_on_empty_database(empty_db):
    empty_db.execute((SQL_DIR / "001_schema.sql").read_text(encoding="utf-8"))
    tables = empty_db.execute(
        "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"
    ).fetchone()[0]
    assert tables == 14


def test_seed_has_enough_data(seeded_db):
    assert count(seeded_db, "site") >= 2
    assert count(seeded_db, "equipment") >= 6
    assert count(seeded_db, "technician") >= 3
    assert count(seeded_db, "part") >= 5
    assert count(seeded_db, "app_user") >= 3
    assert count(seeded_db, "intervention") == 4


def test_seed_stock_equals_sum_of_movements(seeded_db):
    differences = seeded_db.execute(
        """
        SELECT s.site_id, s.part_id
        FROM stock s
        LEFT JOIN stock_movement m USING (site_id, part_id)
        GROUP BY s.site_id, s.part_id
        HAVING s.physical_qty <> coalesce(sum(m.physical_delta), 0)
            OR s.reserved_qty <> coalesce(sum(m.reserved_delta), 0)
        """
    ).fetchall()
    assert differences == []
    bearings = seeded_db.execute(
        """
        SELECT physical_qty, reserved_qty
        FROM stock
        JOIN site ON site.id = site_id
        JOIN part ON part.id = part_id
        WHERE site.code = 'FES' AND part.reference = 'BRG-6204'
        """
    ).fetchone()
    assert bearings == (1, 0)


def test_seed_history_is_complete_and_ordered(seeded_db):
    histories = seeded_db.execute(
        """
        SELECT array_agg(to_status ORDER BY id), array_agg(to_status ORDER BY created_at)
        FROM status_event
        GROUP BY intervention_id
        """
    ).fetchall()
    expected = ["open", "assigned", "in_progress", "closed"]
    assert histories == [(expected, expected)] * 4


STATUSES = ["open", "assigned", "in_progress", "closed", "cancelled"]
ALLOWED = [
    (None, "open"),
    ("open", "assigned"),
    ("assigned", "in_progress"),
    ("in_progress", "closed"),
    ("open", "cancelled"),
    ("assigned", "cancelled"),
    ("in_progress", "cancelled"),
]


def test_database_accepts_only_the_allowed_transitions(seeded_db):
    """Tries the 30 possible pairs, each one on a new intervention without history."""
    accepted = []
    for from_status in [None, *STATUSES]:
        for to_status in STATUSES:
            intervention_id = seeded_db.execute(
                """
                INSERT INTO intervention (creation_key, equipment_id, title, priority)
                SELECT gen_random_uuid(), min(id), 'test', 'low' FROM equipment
                RETURNING id
                """
            ).fetchone()[0]
            try:
                seeded_db.execute(
                    """
                    INSERT INTO status_event
                        (intervention_id, from_status, to_status, author_id, reason)
                    SELECT %s, %s, %s, min(id), 'test' FROM app_user
                    """,
                    (intervention_id, from_status, to_status),
                )
                accepted.append((from_status, to_status))
            except psycopg.errors.CheckViolation as error:
                assert error.diag.constraint_name == "allowed_transition"
    assert sorted(accepted, key=str) == sorted(ALLOWED, key=str)
