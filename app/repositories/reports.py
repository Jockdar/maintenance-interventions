"""MongoDB reports. "reports" is the collection."""

import re

from pymongo import DESCENDING
from pymongo.write_concern import WriteConcern

# Newest first. The _id keeps the pagination stable when two dates are equal.
NEWEST_FIRST = [("performed_at", DESCENDING), ("_id", DESCENDING)]


def save(reports, document: dict) -> None:
    """Inserts the report. If this _id already exists, nothing is changed.

    j=True: MongoDB answers only once the write is in its journal, on disk.
    """
    journaled = reports.with_options(write_concern=WriteConcern(w=1, j=True))
    journaled.update_one({"_id": document["_id"]}, {"$setOnInsert": document}, upsert=True)


def find_by_intervention(reports, intervention_id) -> dict | None:
    return reports.find_one({"intervention_id": str(intervention_id)})


def build_query(filters: dict) -> dict:
    """The MongoDB query of the Reports page. The execution plan script uses it too."""
    query = {}
    if "type" in filters:
        query["type"] = filters["type"]
    if "site_code" in filters:
        query["site_code"] = filters["site_code"]
    if "text" in filters:
        # In a MongoDB text search, quotes mean "exact phrase" and a hyphen means
        # "without this word". Here the user types plain words, so both become spaces.
        query["$text"] = {"$search": re.sub(r'["-]', " ", filters["text"])}
    if filters.get("out_of_tolerance"):
        query["measurements.out_of_tolerance"] = True
    return query


def search(reports, filters: dict, limit: int, offset: int) -> list[dict]:
    return list(
        reports.find(build_query(filters)).sort(NEWEST_FIRST).skip(offset).limit(limit)
    )
