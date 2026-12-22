"""Execution plan of the report search, without then with out_of_tolerance_by_date.

It creates its own database again each time, and never touches the demo database:

    docker compose exec -T app python -m scripts.explain_mongo > docs/mongo-explain.txt
"""

import json
import random
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.config import load_settings
from app.db.mongo import create_client
from app.repositories.reports import NEWEST_FIRST, build_query
from app.services.browse import PAGE_SIZE
from scripts.init_mongo import create_indexes

DATABASE = "maintenance_plan"
INDEX = "out_of_tolerance_by_date"
TOTAL = 20_000


def generate_report(n: int) -> dict:
    """60 % inspections, of which 3 % have a temperature out of tolerance."""
    report = {
        "_id": str(UUID(int=random.getrandbits(128), version=4)),
        "schema_version": 1,
        "intervention_id": str(UUID(int=n, version=4)),
        "site_code": random.choice(["FES", "CAS"]),
        "equipment_code": f"EQ-{random.randint(1, 100)}",
        "author": "n.khender",
        "performed_at": datetime(2026, 12, 1, tzinfo=timezone.utc) - timedelta(minutes=79 * n),
        "summary": f"Work number {n}",
    }
    if random.random() < 0.60:
        too_hot = random.random() < 0.03
        measurements = [
            {"name": "temperature", "unit": "C", "value": 92.0 if too_hot else 60.0,
             "min": 20.0, "max": 80.0, "out_of_tolerance": too_hot},
            {"name": "pressure", "unit": "bar", "value": 4.0,
             "min": 3.0, "max": 6.0, "out_of_tolerance": False},
        ]
        checklist = [{"item": "Guard in place", "ok": True, "comment": ""}]
        return {**report, "type": "inspection",
                "checklist": checklist, "measurements": measurements}
    actions = [{"description": "Bearing replaced", "duration_min": 45}]
    return {**report, "type": "repair", "symptoms": ["Abnormal noise"],
            "diagnosis": "Worn bearing", "actions": actions}


def stages(plan: dict) -> list[str]:
    """The names of the steps, from the last one to the first one."""
    return [plan["stage"]] + (stages(plan["inputStage"]) if "inputStage" in plan else [])


def print_plan(db, title: str) -> None:
    # The exact query of the Reports page with "Out of tolerance only" ticked, first page.
    command = {
        "find": "reports",
        "filter": build_query({"out_of_tolerance": "true"}),
        "sort": dict(NEWEST_FIRST),
        "limit": PAGE_SIZE + 1,
    }
    for _ in range(5):  # the first runs put the data in memory
        result = db.command("explain", command, verbosity="executionStats")
    stats = result["executionStats"]
    print(f"\n{title}\n{'-' * len(title)}")
    print("Query:             ", json.dumps(command))
    print("Steps:             ", " <- ".join(stages(stats["executionStages"])))
    print("Reports returned:  ", stats["nReturned"])
    print("Index keys read:   ", stats["totalKeysExamined"])
    print("Documents examined:", stats["totalDocsExamined"])
    print("Time (ms):         ", stats["executionTimeMillis"])
    print("\nFull output of explain:")
    shown = {"winningPlan": result["queryPlanner"]["winningPlan"], "executionStats": stats}
    print(json.dumps(shown, indent=2, default=str))


def main() -> None:
    settings = load_settings()
    if settings.mongo_db == DATABASE:
        raise SystemExit(f"Refused: {DATABASE} is the database of the application.")
    random.seed(2026)  # the same data each time
    with create_client(settings.mongo_url) as client:
        client.drop_database(DATABASE)
        db = client[DATABASE]
        create_indexes(db)
        db.reports.insert_many([generate_report(n) for n in range(TOTAL)])
        concerned = db.reports.count_documents({"measurements.out_of_tolerance": True})
        print(f"MongoDB {client.server_info()['version']}, {TOTAL} reports, "
              f"{concerned} with a measurement out of tolerance")

        db.reports.drop_index(INDEX)
        print_plan(db, f"WITHOUT {INDEX}")
        create_indexes(db)
        print_plan(db, f"WITH {INDEX}")

        sizes = db.command("collStats", "reports")["indexSizes"]
        print("\nSize of the indexes (bytes):", json.dumps(sizes, indent=2))


if __name__ == "__main__":
    main()
