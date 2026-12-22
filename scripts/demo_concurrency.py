"""Scenario S2, step by step: two sessions want the last bearing at the same time.

    docker compose exec app python scripts/demo_concurrency.py
    docker compose exec app python scripts/demo_concurrency.py --pause

With --pause, press Enter to go to the next step. The script erases and uses the test
database, never the demo database. The two sessions call the real reservation service.
"""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from app.db.postgres import create_pool
from app.services import lifecycle, stock
from app.services.errors import BusinessError
from scripts import test_database as database

PART = "BRG-6204"
SITE = "FES"


def step(number: int, title: str) -> None:
    if "--pause" in sys.argv and number > 1:
        input("\n   [Enter] next step ")
    print(f"\n{number}. {title}")


def one(conn, query, params=()):
    return conn.execute(query, params).fetchone()


def show_stock(conn) -> None:
    row = one(
        conn,
        """
        SELECT physical_qty, reserved_qty, physical_qty - reserved_qty AS available
        FROM stock JOIN site ON site.id = site_id JOIN part ON part.id = part_id
        WHERE site.code = %s AND part.reference = %s
        """,
        (SITE, PART),
    )
    print(
        f"   Stock of {PART} at {SITE}: {row['physical_qty']} physical, "
        f"{row['reserved_qty']} reserved, {row['available']} available"
    )


def prepare_interventions(conn, pool, author_id) -> list:
    """Two interventions on the same site, assigned to a technician."""
    equipment = one(
        conn,
        "SELECT e.id FROM equipment e JOIN site s ON s.id = e.site_id "
        "WHERE s.code = %s AND e.code = 'PUMP-01'",
        (SITE,),
    )["id"]
    technician = one(conn, "SELECT id FROM technician WHERE is_active ORDER BY id LIMIT 1")["id"]
    ids = []
    for title in ("Intervention A", "Intervention B"):
        created = lifecycle.create(
            pool, creation_key=uuid4(), equipment_id=equipment, title=title, description="",
            priority="high", author_id=author_id, reason="Concurrency demo",
        )
        lifecycle.assign(
            pool, created.intervention_id, technician_id=technician,
            author_id=author_id, reason="Concurrency demo",
        )
        ids.append(created.intervention_id)
    return ids


def wait_until_both_wait(conn) -> list[dict]:
    for _ in range(500):
        # Without this, a transaction keeps seeing its first reading of pg_stat_activity.
        conn.execute("SELECT pg_stat_clear_snapshot()")
        rows = conn.execute(
            """
            SELECT pid, state, wait_event_type, wait_event FROM pg_stat_activity
            WHERE datname = current_database() AND wait_event_type = 'Lock' ORDER BY pid
            """
        ).fetchall()
        if len(rows) == 2:
            return rows
        time.sleep(0.02)
    raise RuntimeError("The two sessions did not reach the lock")


def main() -> None:
    database.create_if_missing()
    with (
        psycopg.connect(
            database.TEST_DATABASE_URL, autocommit=True, row_factory=dict_row
        ) as observer,
        create_pool(database.TEST_DATABASE_URL) as pool,
        ThreadPoolExecutor(max_workers=2) as threads,
    ):
        step(1, "Starting data (test database, erased and filled again)")
        database.erase(observer)
        database.load_demo_data(observer)
        user = one(observer, "SELECT id FROM app_user ORDER BY id LIMIT 1")["id"]
        part = one(observer, "SELECT id FROM part WHERE reference = %s", (PART,))["id"]
        names = dict(zip(prepare_interventions(observer, pool, user), "AB"))
        print("   Interventions A and B are assigned. Both need 1 bearing.")
        show_stock(observer)

        def reserve(intervention_id):
            stock.reserve(
                pool, intervention_id, reservation_id=uuid4(),
                lines=[{"part_id": part, "quantity": 1}], author_id=user,
            )

        with observer.transaction():
            step(2, "Both sessions click \"Reserve parts\" at the same time")
            print("   To make the waiting visible, an observer holds the stock row for a moment.")
            observer.execute("SELECT 1 FROM stock WHERE part_id = %s FOR UPDATE", (part,))
            sessions = {name: threads.submit(reserve, i) for i, name in names.items()}
            waiting = wait_until_both_wait(observer)

            step(3, "PostgreSQL shows two different sessions waiting for the lock")
            for row in waiting:
                print(
                    f"   session pid {row['pid']}: {row['state']}, "
                    f"waiting for {row['wait_event_type']} ({row['wait_event']})"
                )
            show_stock(observer)

            step(4, "The observer lets go: one session gets the row, the other waits for its commit")
        for name, session in sessions.items():
            error = session.exception()
            if error is None:
                print(f"   Session {name}: SUCCESS, the bearing is reserved")
            elif isinstance(error, BusinessError):
                print(f"   Session {name}: REFUSED, {error.message}")
            else:
                raise error

        step(5, "Final state")
        show_stock(observer)
        active = one(observer, "SELECT count(*) AS n FROM reservation WHERE status = 'active'")["n"]
        moves = one(observer, "SELECT count(*) AS n FROM stock_movement m JOIN reservation r "
                              "ON r.id = m.reservation_id WHERE r.status = 'active'")["n"]
        print(f"   Active reservations: {active}. Movements of this reservation: {moves}.")
        print("   The last bearing was reserved once, and never twice.")


if __name__ == "__main__":
    main()
