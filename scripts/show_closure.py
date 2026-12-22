"""Shows the state of a closure in both databases. Read-only: nothing is ever changed.

    docker compose exec app python scripts/show_closure.py INTERVENTION_ID

The ID is at the end of the address of the intervention page.
"""

import sys
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from pymongo.errors import PyMongoError

from app.config import load_settings
from app.db.mongo import create_client

INTERVENTION = """
SELECT i.title, i.status, c.id AS operation_id, c.status AS operation_status,
       c.report_payload IS NOT NULL AS has_copy, u.username AS author
FROM intervention i
LEFT JOIN closure_operation c ON c.intervention_id = i.id
LEFT JOIN app_user u ON u.id = c.author_id
WHERE i.id = %s
"""
CLOSING_EVENTS = """
SELECT u.username, e.reason FROM status_event e
JOIN app_user u ON u.id = e.author_id
WHERE e.intervention_id = %s AND e.to_status = 'closed'
"""
CONSUMPTIONS = """
SELECT p.reference, m.physical_delta, m.reserved_delta
FROM stock_movement m
JOIN reservation r ON r.id = m.reservation_id
JOIN part p ON p.id = m.part_id
WHERE r.intervention_id = %s AND m.kind = 'consume'
ORDER BY m.id
"""
STOCK = """
SELECT p.reference, si.code AS site, s.physical_qty, s.reserved_qty
FROM stock s
JOIN part p ON p.id = s.part_id
JOIN site si ON si.id = s.site_id
WHERE (s.site_id, s.part_id) IN (
    SELECT l.site_id, l.part_id
    FROM reservation_line l JOIN reservation r ON r.id = l.reservation_id
    WHERE r.intervention_id = %s
)
ORDER BY p.reference
"""


def count_reports(settings, intervention_id) -> str:
    try:
        with create_client(settings.mongo_url) as client:
            reports = client[settings.mongo_db].reports
            return str(reports.count_documents({"intervention_id": str(intervention_id)}))
    except PyMongoError:
        return "unknown, MongoDB is not available"


def show(intervention_id: UUID) -> int:
    settings = load_settings()
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        conn.read_only = True  # PostgreSQL itself refuses any write
        params = (intervention_id,)
        row = conn.execute(INTERVENTION, params).fetchone()
        if row is None:
            print("This intervention does not exist.")
            return 1
        events = conn.execute(CLOSING_EVENTS, params).fetchall()
        consumptions = conn.execute(CONSUMPTIONS, params).fetchall()
        stock = conn.execute(STOCK, params).fetchall()

    print(f"Intervention:          {row['title']}")
    print(f"Status:                {row['status']}")
    if row["operation_id"] is None:
        print("Closure operation:     none")
    else:
        copy = "kept in PostgreSQL" if row["has_copy"] else "erased"
        print(f"Closure operation:     {row['operation_status']}, sent by {row['author']}")
        print(f"Copy of the report:    {copy}")
    print(f"Reports in MongoDB:    {count_reports(settings, intervention_id)}")
    print(f"Consumption movements: {len(consumptions)}")
    for line in consumptions:
        print(
            f"   {line['reference']}: physical {line['physical_delta']}, "
            f"reserved {line['reserved_delta']}"
        )
    print(f"Closure events:        {len(events)}")
    for event in events:
        print(f"   by {event['username']}: {event['reason']}")
    print("Stock concerned:" + ("" if stock else "       none, no part was reserved"))
    for line in stock:
        available = line["physical_qty"] - line["reserved_qty"]
        print(
            f"   {line['reference']} at {line['site']}: {line['physical_qty']} physical, "
            f"{line['reserved_qty']} reserved, {available} available"
        )
    return 0


def main(arguments: list[str]) -> int:
    try:
        [text] = arguments
        intervention_id = UUID(text)
    except ValueError:
        print("Usage: python scripts/show_closure.py INTERVENTION_ID", file=sys.stderr)
        return 2
    return show(intervention_id)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
