"""Execution plan of Q1, without then with intervention_status_created_idx.

It creates its own database again each time, and never touches the demo database:

    docker compose exec -T app python -m scripts.explain_postgres > sql/explain/q1_plans.txt
"""

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.config import load_settings
from app.repositories.sql_interventions import Q1, add_filters
from app.services.browse import PAGE_SIZE
from scripts.test_database import SQL_DIR

DATABASE = "maintenance_plan"
INDEX = "intervention_status_created_idx"
RUNS = 5

# The first page of the tab "Open": the exact query of the Interventions page. It reads
# one extra row, to know if a next page exists.
FILTERS = {"status": "open"}
VALUES = {**FILTERS, "limit": PAGE_SIZE + 1, "offset": 0}
QUERY = add_filters(Q1, FILTERS)


def recreate_database(demo_url: str) -> str:
    if conninfo_to_dict(demo_url)["dbname"] == DATABASE:
        raise SystemExit(f"Refused: {DATABASE} is the database of the application.")
    with psycopg.connect(make_conninfo(demo_url, dbname="postgres"), autocommit=True) as conn:
        name = sql.Identifier(DATABASE)
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(name))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(name))
    return make_conninfo(demo_url, dbname=DATABASE)


def print_plan(conn, title: str) -> None:
    """Prints the plan of the last run. The first runs put the data in memory."""
    times = []
    for _ in range(RUNS):
        rows = conn.execute("EXPLAIN (ANALYZE, BUFFERS) " + QUERY, VALUES).fetchall()
        plan = [row[0] for row in rows]
        times.append(plan[-1].removeprefix("Execution Time: "))
    print(f"\n{title}\n{'-' * len(title)}")
    print("\n".join(plan))
    print(f"Execution time of the {RUNS} runs: {', '.join(times)}")


def main() -> None:
    url = recreate_database(load_settings().database_url)
    with psycopg.connect(url, autocommit=True) as conn:
        for path in (SQL_DIR / "001_schema.sql", SQL_DIR / "explain" / "generate.sql"):
            conn.execute(path.read_text(encoding="utf-8"))
        definition = conn.execute("SELECT pg_get_indexdef(%s::regclass)", (INDEX,)).fetchone()[0]
        conn.execute(f"DROP INDEX {INDEX}")
        conn.execute("ANALYZE")

        print(conn.execute("SELECT version()").fetchone()[0])
        print("\nInterventions per status:")
        for status, total in conn.execute(
            "SELECT status, count(*) FROM intervention GROUP BY status ORDER BY count(*) DESC"
        ):
            print(f"  {status:<12}{total:>7}")
        print(f"\nQuery, with {VALUES}:\n{QUERY}")

        print_plan(conn, f"WITHOUT {INDEX}")
        conn.execute(definition)
        conn.execute("ANALYZE")
        print_plan(conn, f"WITH {INDEX}")

        size, table = conn.execute(
            "SELECT pg_size_pretty(pg_relation_size(%s::regclass)),"
            " pg_size_pretty(pg_relation_size('intervention'))", (INDEX,)
        ).fetchone()
        print(f"\n{definition}\nSize of the index: {size} (table: {table})")


if __name__ == "__main__":
    main()
