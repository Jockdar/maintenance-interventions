"""Settings, read from environment variables."""

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo

# Dates are entered and shown in Moroccan time.
MOROCCO = ZoneInfo("Africa/Casablanca")


@dataclass(frozen=True)
class Settings:
    database_url: str
    mongo_url: str
    mongo_db: str
    demo_mode: bool


def load_settings() -> Settings:
    return Settings(
        database_url=os.environ["DATABASE_URL"],
        mongo_url=os.environ["MONGO_URL"],
        mongo_db=os.environ["MONGO_DB"],
        demo_mode=os.environ.get("DEMO_MODE", "false").lower() == "true",
    )
