"""Puts both demo databases back to the starting data of the scenarios in README.md.

    docker compose run --rm app python scripts/reset_demo.py

Everything in the demo databases is erased, so it asks for a confirmation, and it
refuses to run when DEMO_MODE is false.
"""

import sys

import psycopg
from pymongo.errors import PyMongoError

from app.config import load_settings
from app.db.mongo import create_client
from scripts.init_mongo import create_indexes, load_samples
from scripts.test_database import SQL_DIR, erase, load_demo_data

READY = """\
  S1  Vibration on the main pump   /interventions/40000000-0000-4000-8000-000000000001
  S2  Conveyor roller blocked      /interventions/40000000-0000-4000-8000-000000000021
  S2  Compressor overheating       /interventions/40000000-0000-4000-8000-000000000022
  S3  Compressor filter change     /interventions/40000000-0000-4000-8000-000000000003
  S4  Imports                      /imports
  S5  Oil leak at the pump seal    /interventions/40000000-0000-4000-8000-000000000005"""


def reset(conn, mongo_db) -> None:
    """If anything fails, MongoDB included, PostgreSQL keeps its previous content."""
    with conn.transaction():
        erase(conn)
        load_demo_data(conn)
        conn.execute((SQL_DIR / "003_demo.sql").read_text(encoding="utf-8"))
        mongo_db.reports.drop()
        create_indexes(mongo_db)
        load_samples(mongo_db)


def main() -> int:
    settings = load_settings()
    if not settings.demo_mode:
        print("Refused: DEMO_MODE is false. Nothing was changed.")
        return 1
    try:
        with (
            psycopg.connect(settings.database_url, autocommit=True) as conn,
            create_client(settings.mongo_url) as client,
        ):
            client.admin.command("ping")
            print(f"PostgreSQL database '{conn.info.dbname}' and MongoDB database "
                  f"'{settings.mongo_db}' will be erased and filled with the demo data.")
            if input("Type yes to continue: ").strip().lower() != "yes":
                print("Stopped. Nothing was changed.")
                return 1
            reset(conn, client[settings.mongo_db])
    except EOFError:
        print("\nStopped: no answer. Nothing was changed.")
        return 1
    except psycopg.OperationalError:
        print("PostgreSQL is not available. Nothing was changed. "
              "Run 'docker compose up -d', then try again.")
        return 1
    except PyMongoError:
        print("MongoDB is not available. PostgreSQL was not changed. "
              "Run 'docker compose up -d', then try again.")
        return 1
    print(f"Done. Ready for the scenarios:\n{READY}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
