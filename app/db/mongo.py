"""MongoDB client."""

from pymongo import MongoClient
from pymongo.errors import PyMongoError


def create_client(mongo_url: str) -> MongoClient:
    # Short timeouts: a page must not hang when MongoDB is down (3 s) or frozen (5 s).
    return MongoClient(
        mongo_url, serverSelectionTimeoutMS=3000, timeoutMS=5000, tz_aware=True
    )


def is_available(client: MongoClient) -> bool:
    try:
        client.admin.command("ping")
        return True
    except PyMongoError:
        return False
