"""Lifecycle rules, tested on the services directly, without the web pages."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest

from app.services import lifecycle
from app.services.errors import BusinessError
from tests import helpers

ACTIONS = {"assign": helpers.assign, "start": helpers.start, "cancel": helpers.cancel}

ALLOWED = [
    ("open", "assign", "assigned"),
    ("assigned", "start", "in_progress"),
    ("open", "cancel", "cancelled"),
    ("assigned", "cancel", "cancelled"),
    ("in_progress", "cancel", "cancelled"),
]
REPEATED = [("assigned", "assign"), ("in_progress", "start"), ("cancelled", "cancel")]
FORBIDDEN = [
    ("in_progress", "assign"),
    ("closed", "assign"),
    ("cancelled", "assign"),
    ("open", "start"),
    ("closed", "start"),
    ("cancelled", "start"),
    ("closed", "cancel"),
]


def test_every_status_and_action_is_covered():
    covered = {(s, a) for s, a, _ in ALLOWED} | set(REPEATED) | set(FORBIDDEN)
    statuses = ["open", "assigned", "in_progress", "closed", "cancelled"]
    assert covered == {(status, action) for status in statuses for action in ACTIONS}


def test_creation_is_the_first_event(pool):
    author = helpers.user_id(pool, "s.alaoui")
    result = helpers.create(pool, title="Leak", author_id=author, reason="Reported by phone")
    state = helpers.snapshot(pool, result.intervention_id)
    assert result.already_done is False
    assert state["intervention"]["status"] == "open"
    [event] = state["events"]
    assert (event["from_status"], event["to_status"]) == (None, "open")
    assert (event["author_id"], event["reason"]) == (author, "Reported by phone")


@pytest.mark.parametrize("status, action, new_status", ALLOWED)
def test_allowed_transition(pool, status, action, new_status):
    intervention_id = helpers.intervention_in(pool, status)
    before = helpers.snapshot(pool, intervention_id)
    result = ACTIONS[action](pool, intervention_id, reason="A precise reason")
    after = helpers.snapshot(pool, intervention_id)
    assert result.already_done is False
    assert after["intervention"]["status"] == new_status
    assert after["events"][:-1] == before["events"]
    event = after["events"][-1]
    assert (event["from_status"], event["to_status"]) == (status, new_status)
    assert event["author_id"] == helpers.user_id(pool)
    assert event["reason"] == "A precise reason"
    assert event["created_at"] >= before["events"][-1]["created_at"]


@pytest.mark.parametrize("status, action", FORBIDDEN)
def test_forbidden_transition_changes_nothing(pool, status, action):
    intervention_id = helpers.intervention_in(pool, status)
    before = helpers.snapshot(pool, intervention_id)
    with pytest.raises(BusinessError) as refusal:
        ACTIONS[action](pool, intervention_id)
    assert refusal.value.code == "transition_refused"
    assert helpers.snapshot(pool, intervention_id) == before


@pytest.mark.parametrize("status, action", REPEATED)
def test_repeated_operation_is_already_done(pool, status, action):
    intervention_id = helpers.intervention_in(pool, status)
    before = helpers.snapshot(pool, intervention_id)
    assert ACTIONS[action](pool, intervention_id).already_done is True
    assert helpers.snapshot(pool, intervention_id) == before


def test_repeated_creation_returns_the_same_intervention(pool):
    key = uuid4()
    first = helpers.create(pool, creation_key=key)
    second = helpers.create(pool, creation_key=key)
    assert second.already_done is True
    assert second.intervention_id == first.intervention_id
    assert len(helpers.snapshot(pool, first.intervention_id)["events"]) == 1


def test_assigning_another_technician_is_refused(pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    before = helpers.snapshot(pool, intervention_id)
    with pytest.raises(BusinessError) as refusal:
        helpers.assign(pool, intervention_id, code="T-002")
    assert refusal.value.code == "already_assigned"
    assert helpers.snapshot(pool, intervention_id) == before


def test_assigning_an_inactive_technician_is_refused(pool):
    intervention_id = helpers.intervention_in(pool, "open")
    before = helpers.snapshot(pool, intervention_id)
    with pytest.raises(BusinessError) as refusal:
        helpers.assign(pool, intervention_id, code="T-004")
    assert refusal.value.code == "technician_inactive"
    assert helpers.snapshot(pool, intervention_id) == before


def test_unknown_references_are_refused(pool):
    with pytest.raises(BusinessError) as refusal:
        helpers.create(pool, equipment_id=999_999)
    assert refusal.value.code == "equipment_not_found"

    with pytest.raises(BusinessError) as refusal:
        lifecycle.assign(
            pool,
            helpers.intervention_in(pool, "open"),
            technician_id=999_999,
            author_id=helpers.user_id(pool),
            reason="test",
        )
    assert refusal.value.code == "technician_not_found"

    for action in ACTIONS.values():
        with pytest.raises(BusinessError) as refusal:
            action(pool, uuid4())
        assert refusal.value.code == "intervention_not_found"


@pytest.mark.parametrize("action, status", [("assign", "open"), ("start", "assigned"), ("cancel", "open")])
def test_a_reason_is_required(pool, action, status):
    intervention_id = helpers.intervention_in(pool, status)
    before = helpers.snapshot(pool, intervention_id)
    with pytest.raises(BusinessError) as refusal:
        ACTIONS[action](pool, intervention_id, reason="   ")
    assert refusal.value.code == "reason_required"
    assert helpers.snapshot(pool, intervention_id) == before


def test_status_is_rolled_back_when_the_event_fails(pool):
    """An unknown author makes the event fail after the status was updated."""
    intervention_id = helpers.intervention_in(pool, "open")
    before = helpers.snapshot(pool, intervention_id)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        lifecycle.cancel(pool, intervention_id, author_id=999_999, reason="test")
    assert helpers.snapshot(pool, intervention_id) == before


def test_cancelling_releases_the_reserved_parts(pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    helpers.reserve(pool, intervention_id, ("BRG-6204", 1))
    assert helpers.quantities(pool, "BRG-6204") == (1, 1)
    helpers.cancel(pool, intervention_id)
    assert helpers.quantities(pool, "BRG-6204") == (1, 0)
    assert helpers.stock_differences(pool) == []


def test_cancelling_with_a_pending_closure_is_refused(pool):
    intervention_id = helpers.intervention_in(pool, "in_progress")
    helpers.add_pending_closure(pool, intervention_id)
    before = helpers.snapshot(pool, intervention_id)
    with pytest.raises(BusinessError) as refusal:
        helpers.cancel(pool, intervention_id)
    assert refusal.value.code == "closure_pending"
    assert helpers.snapshot(pool, intervention_id) == before


def wait_for_blocked_sessions(conn, expected):
    """Waits until this number of sessions of the test database wait for a lock."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        # Without this, a transaction keeps seeing its first reading of pg_stat_activity.
        conn.execute("SELECT pg_stat_clear_snapshot()")
        rows = conn.execute(
            """
            SELECT pid FROM pg_stat_activity
            WHERE datname = current_database() AND wait_event_type = 'Lock'
            """
        ).fetchall()
        if len(rows) == expected:
            return {row[0] for row in rows}
        time.sleep(0.02)
    raise AssertionError(f"Expected {expected} blocked sessions, found {len(rows)}")


def test_two_simultaneous_cancellations(pool, seeded_db):
    """Two threads, each with its own connection, really wait for the same row.

    A third connection holds the lock until both cancellations are waiting. When it
    lets go, one cancels and the other one finds the work already done.
    """
    intervention_id = helpers.intervention_in(pool, "in_progress")
    author_id = helpers.user_id(pool)
    barrier = threading.Barrier(2)

    def cancel(name):
        barrier.wait()
        return lifecycle.cancel(pool, intervention_id, author_id=author_id, reason=name)

    with ThreadPoolExecutor(max_workers=2) as threads:
        with seeded_db.transaction():
            seeded_db.execute(
                "SELECT 1 FROM intervention WHERE id = %s FOR UPDATE", (intervention_id,)
            )
            futures = [threads.submit(cancel, name) for name in ("tab 1", "tab 2")]
            blocked = wait_for_blocked_sessions(seeded_db, 2)
        results = [future.result(timeout=10) for future in futures]

    assert len(blocked) == 2  # two different PostgreSQL sessions
    assert sorted(result.already_done for result in results) == [False, True]
    state = helpers.snapshot(pool, intervention_id)
    assert state["intervention"]["status"] == "cancelled"
    assert [e["to_status"] for e in state["events"]].count("cancelled") == 1


def test_available_actions():
    def actions(status, pending=False):
        return lifecycle.available_actions(status, closure_pending=pending)

    assert actions("open") == ["assign", "cancel"]
    assert actions("assigned") == ["start", "reserve", "cancel"]
    assert actions("in_progress") == ["reserve", "close", "cancel"]
    assert actions("closed") == actions("cancelled") == []
    assert actions("in_progress", pending=True) == ["resume"]
