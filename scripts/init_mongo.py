"""Creates the MongoDB indexes and loads the sample reports. Safe to run again.

The sample reports go only into the demo database, never into the test database.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

from pymongo import ASCENDING, DESCENDING, TEXT
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.config import load_settings
from app.db.mongo import create_client

SAMPLES = Path(__file__).parent.parent / "samples" / "mongo"


def create_indexes(db: Database) -> None:
    """MongoDB ignores the creation of an index that already exists."""
    db.reports.create_index("intervention_id", unique=True, name="one_report_per_intervention")
    db.reports.create_index(
        [("measurements.out_of_tolerance", ASCENDING), ("performed_at", DESCENDING)],
        partialFilterExpression={"measurements.out_of_tolerance": True},
        name="out_of_tolerance_by_date",
    )
    db.reports.create_index(
        [
            ("summary", TEXT),
            ("symptoms", TEXT),
            ("diagnosis", TEXT),
            ("actions.description", TEXT),
        ],
        name="report_text",
    )


def load_samples(db: Database) -> int:
    """Inserts the missing sample reports and returns how many were added."""
    if db.name.endswith("_test"):
        raise ValueError("Sample reports must not be loaded into a test database")
    added = 0
    for path in sorted(SAMPLES.glob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        # JSON has no date type: store a real date, not text.
        report["performed_at"] = datetime.fromisoformat(report["performed_at"])
        result = db.reports.update_one(
            {"_id": report["_id"]}, {"$setOnInsert": report}, upsert=True
        )
        if result.upserted_id is not None:
            added += 1
    return added


def main() -> int:
    settings = load_settings()
    try:
        with create_client(settings.mongo_url) as client:
            db = client[settings.mongo_db]
            create_indexes(db)
            added = load_samples(db)
            total = db.reports.count_documents({})
            print(f"MongoDB '{db.name}': indexes ready, {added} sample(s) added, {total} report(s)")
        return 0
    except PyMongoError as error:
        print(f"MongoDB initialization failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
