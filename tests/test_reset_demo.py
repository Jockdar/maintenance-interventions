"""The demo reset script, on the test databases."""

import re

import pytest

from app.services import browse, stock
from scripts import reset_demo
from tests import helpers
from tests.conftest import TEST_DATABASE_URL

S1, S2A, S2B, S3, S5 = (
    f"40000000-0000-4000-8000-0000000000{n}" for n in ("01", "21", "22", "03", "05")
)


@pytest.fixture
def answers(monkeypatch):
    """Runs the script with a typed answer. The sample reports are refused in a test
    database, so their loading is only counted."""
    loaded = []
    monkeypatch.setattr(reset_demo, "load_samples", loaded.append)
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)

    def run(answer):
        monkeypatch.setattr("builtins.input", lambda question: answer)
        return reset_demo.main()

    run.loaded = loaded
    return run


def content(pool):
    """Every row that does not depend on the time or on a random key."""
    with pool.connection() as conn:
        return [
            conn.execute(query).fetchall()
            for query in (
                "SELECT id, equipment_id, title, priority, status, technician_id "
                "FROM intervention ORDER BY id",
                "SELECT id, intervention_id, from_status, to_status, author_id, reason "
                "FROM status_event ORDER BY id",
                "SELECT * FROM stock ORDER BY 1, 2",
                "SELECT id, site_id, part_id, kind, physical_delta, reserved_delta "
                "FROM stock_movement ORDER BY id",
                "SELECT id, code, name FROM equipment ORDER BY id",
                "SELECT count(*) FROM import_run",
            )
        ]


def test_reset_restores_the_same_state(pool, reports, answers):
    assert answers("yes") == 0
    first = content(pool)
    # Things that a demonstration changes, in both databases.
    helpers.cancel(pool, S3)
    helpers.close(pool, reports, S5)
    helpers.create(pool)
    with pool.connection() as conn:
        conn.execute("INSERT INTO site (code, name) VALUES ('X', 'X')")
    assert content(pool) != first
    assert answers("yes") == 0
    assert content(pool) == first
    assert reports.count_documents({}) == 0
    assert "out_of_tolerance_by_date" in reports.index_information()
    assert len(answers.loaded) == 2


def test_demo_data_is_consistent(pool, reports, answers):
    answers("yes")
    assert helpers.stock_differences(pool) == []
    listing = browse.search_interventions(pool, {})["rows"]
    assert len(listing) == 13
    for row in listing:
        details = browse.get_intervention(pool, row["id"])
        history = details["history"]
        assert history[-1]["to_status"] == row["status"]
        assert [e["created_at"] for e in history] == sorted(e["created_at"] for e in history)
        for before, after in zip(history, history[1:]):
            assert after["from_status"] == before["to_status"]
        active = [p for p in details["parts"] if p["status"] == "active"]
        assert not active or row["status"] in ("assigned", "in_progress")


def test_scenarios_are_ready(pool, reports, answers, capsys):
    """The starting data that README.md announces."""
    answers("yes")
    statuses = {
        str(row["id"]): row["status"]
        for row in browse.search_interventions(pool, {"site_id": 1})["rows"]
    }
    assert [statuses[i] for i in (S1, S2A, S2B, S3, S5)] == ["assigned"] * 4 + ["in_progress"]
    assert helpers.quantities(pool, "BRG-6204") == (1, 0)
    assert helpers.quantities(pool, "BELT-A50") == (8, 0)
    assert helpers.quantities(pool, "FILTER-10") == (12, 2)
    assert helpers.quantities(pool, "SEAL-40") == (5, 1)
    printed = re.findall(r"/interventions/(\S+)", capsys.readouterr().out)
    assert printed == [S1, S2A, S2B, S3, S5]
    movements = stock.part_movements(pool, 1, helpers.part_id(pool, "SEAL-40"))["rows"]
    assert [m["kind"] for m in movements] == ["reserve", "receipt"]


@pytest.mark.parametrize("answer", ["", "no", "y"])
def test_nothing_changes_without_yes(pool, reports, answers, answer, capsys):
    intervention_id = helpers.create(pool).intervention_id
    reports.insert_one({"intervention_id": "kept"})
    before = content(pool)
    assert answers(answer) == 1
    assert "Nothing was changed." in capsys.readouterr().out
    assert content(pool) == before
    assert helpers.snapshot(pool, intervention_id)["intervention"] is not None
    assert reports.count_documents({}) == 1


def test_refused_when_demo_mode_is_false(pool, reports, answers, monkeypatch, capsys):
    before = content(pool)
    monkeypatch.setenv("DEMO_MODE", "false")
    assert answers("yes") == 1
    assert "Refused: DEMO_MODE is false. Nothing was changed." in capsys.readouterr().out
    assert content(pool) == before


def test_mongodb_failure_keeps_postgresql(pool, reports, answers, monkeypatch, capsys):
    helpers.create(pool)
    before = content(pool)
    monkeypatch.setenv("MONGO_URL", "mongodb://localhost:1")
    assert answers("yes") == 1
    assert "MongoDB is not available. PostgreSQL was not changed." in capsys.readouterr().out
    assert content(pool) == before

    # The same if MongoDB fails after PostgreSQL was filled again, before the commit.
    monkeypatch.undo()

    def fail(db):
        raise RuntimeError("stopped")

    monkeypatch.setattr(reset_demo, "load_samples", fail)
    with pool.connection() as conn, pytest.raises(RuntimeError):
        reset_demo.reset(conn, reports.database)
    assert content(pool) == before
