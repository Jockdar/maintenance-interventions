"""Reservations, cancellations, receipts and adjustments, tested without the web pages."""

import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from app.services import stock
from app.services.errors import BusinessError
from tests import helpers
from tests.test_lifecycle import wait_for_blocked_sessions


@pytest.fixture(autouse=True)
def movement_invariant(pool):
    """After each test, every stock row must be the sum of its movements."""
    yield
    assert helpers.stock_differences(pool) == []


def refusal_of(function, *args, **kwargs):
    with pytest.raises(BusinessError) as refusal:
        function(*args, **kwargs)
    return refusal.value


def run_together(*functions):
    """Runs each function in its own thread, at the same time. Returns results or refusals."""
    barrier = threading.Barrier(len(functions))

    def run(function):
        barrier.wait()
        try:
            return function()
        except BusinessError as error:
            return error

    with ThreadPoolExecutor(max_workers=len(functions)) as threads:
        return [f.result(timeout=20) for f in [threads.submit(run, f) for f in functions]]


def movements(pool, intervention_id, kind):
    with pool.connection() as conn:
        return conn.execute(
            """
            SELECT m.*, p.reference FROM stock_movement m
            JOIN reservation r ON r.id = m.reservation_id
            JOIN part p ON p.id = m.part_id
            WHERE r.intervention_id = %s AND m.kind = %s
            ORDER BY p.reference
            """,
            (intervention_id, kind),
        ).fetchall()


def active_reservations(pool):
    return helpers.fetch_one(
        pool, "SELECT count(*) AS n FROM reservation WHERE status = 'active'"
    )["n"]


# Reserving -------------------------------------------------------------------


@pytest.mark.parametrize("status", ["assigned", "in_progress"])
def test_reserving_several_parts(pool, status):
    intervention_id = helpers.intervention_in(pool, status)
    key = uuid4()
    result = helpers.reserve(
        pool, intervention_id, ("SEAL-40", 2), ("BELT-A50", 3), reservation_id=key
    )
    assert result.already_done is False
    assert helpers.quantities(pool, "SEAL-40") == (5, 2)
    assert helpers.quantities(pool, "BELT-A50") == (8, 3)
    found = movements(pool, intervention_id, "reserve")
    assert [(m["reference"], m["physical_delta"], m["reserved_delta"]) for m in found] == [
        ("BELT-A50", 0, 3),
        ("SEAL-40", 0, 2),
    ]
    assert {m["operation_key"] for m in found} == {key}


def test_one_short_part_changes_nothing(pool):
    """As in scenario S1: part A is available, part B is short. Nothing changes."""
    intervention_id = helpers.intervention_in(pool, "assigned")
    before = helpers.snapshot(pool, intervention_id)
    refusal = refusal_of(
        helpers.reserve, pool, intervention_id, ("BELT-A50", 2), ("BRG-6204", 3)
    )
    assert refusal.code == "parts_short"
    assert "Bearing 6204 (BRG-6204): 3 requested, 1 available" in refusal.message
    assert "V-belt" not in refusal.message
    assert "No parts were reserved." in refusal.message
    after = helpers.snapshot(pool, intervention_id)
    for table in ("stock", "reservation", "reservation_line", "stock_movement"):
        assert after[table] == before[table], table
    assert after == before


def test_refusal_lists_every_short_part(pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    refusal = refusal_of(
        helpers.reserve, pool, intervention_id, ("BRG-6204", 3), ("BELT-A50", 1), ("SEAL-40", 9)
    )
    found = [(s["reference"], s["requested"], s["available"]) for s in refusal.details["shortages"]]
    assert found == [("BRG-6204", 3, 1), ("SEAL-40", 9, 5)]
    assert "SEAL-40): 9 requested, 5 available" in refusal.message


def test_same_part_on_two_lines_is_added_up(pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    refusal = refusal_of(
        helpers.reserve, pool, intervention_id, ("SEAL-40", 3), ("SEAL-40", 3)
    )
    assert "6 requested, 5 available" in refusal.message
    helpers.reserve(pool, intervention_id, ("SEAL-40", 3), ("SEAL-40", 2))
    assert helpers.quantities(pool, "SEAL-40") == (5, 5)


def test_missing_stock_row_counts_as_zero(pool, seeded_db):
    seeded_db.execute("INSERT INTO part (reference, name) VALUES ('NEW-1', 'New part')")
    intervention_id = helpers.intervention_in(pool, "assigned")
    refusal = refusal_of(helpers.reserve, pool, intervention_id, ("NEW-1", 1))
    assert "New part (NEW-1): 1 requested, 0 available" in refusal.message


def test_parts_come_from_the_site_of_the_equipment(pool):
    casablanca = helpers.create(
        pool, equipment_id=helpers.equipment_id(pool, "CAS", "PUMP-01")
    ).intervention_id
    helpers.assign(pool, casablanca)
    helpers.reserve(pool, casablanca, ("BRG-6204", 4))  # Fes has only 1
    assert helpers.quantities(pool, "BRG-6204", "CAS") == (6, 4)
    assert helpers.quantities(pool, "BRG-6204", "FES") == (1, 0)


@pytest.mark.parametrize("status", ["open", "closed", "cancelled"])
def test_reserving_is_refused_in_other_statuses(pool, status):
    intervention_id = helpers.intervention_in(pool, status)
    before = helpers.snapshot(pool, intervention_id)
    refusal = refusal_of(helpers.reserve, pool, intervention_id, ("SEAL-40", 1))
    assert refusal.code == "reservation_refused"
    assert helpers.snapshot(pool, intervention_id) == before


def test_reserving_is_refused_while_a_closure_is_pending(pool):
    intervention_id = helpers.intervention_in(pool, "in_progress")
    helpers.add_pending_closure(pool, intervention_id)
    refusal = refusal_of(helpers.reserve, pool, intervention_id, ("SEAL-40", 1))
    assert refusal.code == "closure_pending"
    assert helpers.quantities(pool, "SEAL-40") == (5, 0)


def test_invalid_reservations(pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    author_id = helpers.user_id(pool)

    def reserve(lines, target=intervention_id):
        return refusal_of(
            stock.reserve, pool, target, reservation_id=uuid4(), lines=lines, author_id=author_id
        ).code

    assert reserve([]) == "no_part"
    assert reserve([{"part_id": 1, "quantity": 0}]) == "invalid_quantity"
    assert reserve([{"part_id": 1, "quantity": -1}]) == "invalid_quantity"
    assert reserve([{"part_id": 999_999, "quantity": 1}]) == "part_not_found"
    assert reserve([{"part_id": 1, "quantity": 1}], target=uuid4()) == "intervention_not_found"


def test_same_reservation_id_same_content_is_already_done(pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    key = uuid4()
    helpers.reserve(pool, intervention_id, ("SEAL-40", 2), ("BELT-A50", 1), reservation_id=key)
    before = helpers.snapshot(pool, intervention_id)
    # Same content: other order, and one part split on two lines.
    again = helpers.reserve(
        pool, intervention_id, ("BELT-A50", 1), ("SEAL-40", 1), ("SEAL-40", 1), reservation_id=key
    )
    assert again.already_done is True
    assert helpers.snapshot(pool, intervention_id) == before


def test_same_reservation_id_different_content_is_refused(pool):
    first = helpers.intervention_in(pool, "assigned")
    other = helpers.intervention_in(pool, "assigned")
    key = uuid4()
    helpers.reserve(pool, first, ("SEAL-40", 2), reservation_id=key)
    before = helpers.snapshot(pool, first)
    for target, line in [(first, ("SEAL-40", 1)), (first, ("BELT-A50", 2)), (other, ("SEAL-40", 2))]:
        refusal = refusal_of(helpers.reserve, pool, target, line, reservation_id=key)
        assert refusal.code == "reservation_id_reused"
    assert helpers.snapshot(pool, first) == before


# Cancelling ------------------------------------------------------------------


def test_cancelling_releases_every_reservation(pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    keys = [uuid4(), uuid4()]
    helpers.reserve(pool, intervention_id, ("SEAL-40", 1), ("BELT-A50", 2), reservation_id=keys[0])
    helpers.reserve(pool, intervention_id, ("SEAL-40", 3), reservation_id=keys[1])
    helpers.cancel(pool, intervention_id)
    assert helpers.quantities(pool, "SEAL-40") == (5, 0)
    assert helpers.quantities(pool, "BELT-A50") == (8, 0)
    assert active_reservations(pool) == 0
    released = movements(pool, intervention_id, "release")
    assert sorted((m["reference"], m["reserved_delta"]) for m in released) == [
        ("BELT-A50", -2), ("SEAL-40", -3), ("SEAL-40", -1),
    ]
    assert all(m["operation_key"] == m["reservation_id"] for m in released)
    assert {m["reservation_id"] for m in released} == set(keys)


def test_cancelling_keeps_the_reservations_of_other_interventions(pool):
    first = helpers.intervention_in(pool, "assigned")
    other = helpers.intervention_in(pool, "assigned")
    helpers.reserve(pool, first, ("SEAL-40", 2))
    helpers.reserve(pool, other, ("SEAL-40", 1))
    helpers.cancel(pool, first)
    assert helpers.quantities(pool, "SEAL-40") == (5, 1)
    assert active_reservations(pool) == 1


def test_double_cancellation_sequential(pool):
    """As in scenario S3: the second tab cancels after the first one."""
    intervention_id = helpers.intervention_in(pool, "assigned")
    helpers.reserve(pool, intervention_id, ("SEAL-40", 2))
    assert helpers.cancel(pool, intervention_id).already_done is False
    before = helpers.snapshot(pool, intervention_id)
    assert helpers.cancel(pool, intervention_id).already_done is True
    assert helpers.snapshot(pool, intervention_id) == before
    assert helpers.quantities(pool, "SEAL-40") == (5, 0)
    assert len(movements(pool, intervention_id, "release")) == 1


def test_double_cancellation_simultaneous(pool, seeded_db):
    """As in scenario S3: both tabs cancel at the same time, and really wait for the same row."""
    intervention_id = helpers.intervention_in(pool, "assigned")
    helpers.reserve(pool, intervention_id, ("SEAL-40", 2))
    with ThreadPoolExecutor(max_workers=2) as threads:
        with seeded_db.transaction():
            seeded_db.execute(
                "SELECT 1 FROM intervention WHERE id = %s FOR UPDATE", (intervention_id,)
            )
            futures = [threads.submit(helpers.cancel, pool, intervention_id) for _ in range(2)]
            assert len(wait_for_blocked_sessions(seeded_db, 2)) == 2
        results = [future.result(timeout=10) for future in futures]
    assert sorted(result.already_done for result in results) == [False, True]
    assert helpers.quantities(pool, "SEAL-40") == (5, 0)
    assert len(movements(pool, intervention_id, "release")) == 1
    events = helpers.snapshot(pool, intervention_id)["events"]
    assert [event["to_status"] for event in events].count("cancelled") == 1


# Simultaneous sessions ---------------------------------------------------------


def test_last_part_two_sessions_20_times(pool):
    """As in scenario S2: two interventions want the last bearing at the same time, 20 times."""
    for round_number in range(20):
        assert helpers.quantities(pool, "BRG-6204") == (1, 0)
        ids = [helpers.intervention_in(pool, "assigned") for _ in range(2)]
        results = run_together(
            *[lambda i=i: helpers.reserve(pool, i, ("BRG-6204", 1)) for i in ids]
        )
        refusals = [r for r in results if isinstance(r, BusinessError)]
        assert len(refusals) == 1, f"round {round_number}: {results}"
        assert "1 requested, 0 available" in refusals[0].message
        assert helpers.quantities(pool, "BRG-6204") == (1, 1)
        assert active_reservations(pool) == 1
        assert helpers.stock_differences(pool) == []
        [winner] = [r for r in results if not isinstance(r, BusinessError)]
        helpers.cancel(pool, winner.intervention_id)  # gives the bearing back


def test_last_part_both_sessions_really_wait(pool, seeded_db):
    """The same, but a third connection holds the stock row until both sessions wait."""
    ids = [helpers.intervention_in(pool, "assigned") for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as threads:
        with seeded_db.transaction():
            seeded_db.execute("SELECT 1 FROM stock FOR UPDATE")
            futures = [threads.submit(helpers.reserve, pool, i, ("BRG-6204", 1)) for i in ids]
            assert len(wait_for_blocked_sessions(seeded_db, 2)) == 2
        errors = [future.exception(timeout=10) for future in futures]
    assert sorted(type(error).__name__ for error in errors) == ["BusinessError", "NoneType"]
    assert helpers.quantities(pool, "BRG-6204") == (1, 1)


def test_opposite_orders_do_not_deadlock(pool):
    """The two forms list the same parts in opposite orders, 20 times."""
    ids = [helpers.intervention_in(pool, "assigned") for _ in range(2)]
    parts = ["BRG-6204", "BELT-A50", "SEAL-40", "FILTER-10", "FUSE-16A"]
    for reference in parts:
        receive(pool, reference, 100)
    for _ in range(20):
        results = run_together(
            lambda: helpers.reserve(pool, ids[0], *[(p, 1) for p in parts]),
            lambda: helpers.reserve(pool, ids[1], *[(p, 1) for p in reversed(parts)]),
        )
        assert [result.already_done for result in results] == [False, False]
    assert {helpers.quantities(pool, p)[1] for p in parts} == {40}


def test_reserving_and_cancelling_at_the_same_time(pool):
    """Whatever the winner, a cancelled intervention keeps no part. 20 times."""
    for _ in range(20):
        intervention_id = helpers.intervention_in(pool, "assigned")
        reserved, cancelled = run_together(
            lambda: helpers.reserve(pool, intervention_id, ("SEAL-40", 2)),
            lambda: helpers.cancel(pool, intervention_id),
        )
        assert cancelled.already_done is False
        if isinstance(reserved, BusinessError):
            assert reserved.code == "reservation_refused"
        assert helpers.quantities(pool, "SEAL-40") == (5, 0)
        assert active_reservations(pool) == 0


def test_cancelling_waits_for_a_running_reservation(pool, seeded_db):
    """The reservation is stopped half-way, on the stock row. The cancellation must wait."""
    intervention_id = helpers.intervention_in(pool, "assigned")
    with ThreadPoolExecutor(max_workers=2) as threads:
        with seeded_db.transaction():
            seeded_db.execute("SELECT 1 FROM stock FOR UPDATE")
            reservation = threads.submit(helpers.reserve, pool, intervention_id, ("SEAL-40", 2))
            wait_for_blocked_sessions(seeded_db, 1)
            cancellation = threads.submit(helpers.cancel, pool, intervention_id)
            wait_for_blocked_sessions(seeded_db, 2)
        assert reservation.result(timeout=10).already_done is False
        assert cancellation.result(timeout=10).already_done is False
    assert helpers.quantities(pool, "SEAL-40") == (5, 0)
    assert active_reservations(pool) == 0


def test_double_click_on_reserve(pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    for _ in range(10):
        key = uuid4()
        results = run_together(
            *[lambda: helpers.reserve(pool, intervention_id, ("FUSE-16A", 1), reservation_id=key)] * 2
        )
        assert sorted(result.already_done for result in results) == [False, True]
    assert helpers.quantities(pool, "FUSE-16A") == (30, 10)


# Receipts and adjustments ------------------------------------------------------


def change(service, pool, reference, quantity, key=None):
    return service(
        pool,
        operation_key=key or uuid4(),
        site_id=helpers.fetch_one(pool, "SELECT id FROM site WHERE code = 'FES'")["id"],
        part_id=helpers.part_id(pool, reference),
        quantity=quantity,
        author_id=helpers.user_id(pool),
    )


def receive(pool, reference, quantity, key=None):
    return change(stock.receive, pool, reference, quantity, key)


def adjust(pool, reference, quantity, key=None):
    return change(stock.adjust, pool, reference, quantity, key)


@pytest.mark.parametrize("operation, quantity, expected", [(receive, 3, 8), (adjust, -2, 3), (adjust, 4, 9)])
def test_stock_change_is_applied_once(pool, operation, quantity, expected):
    key = uuid4()
    assert operation(pool, "SEAL-40", quantity, key) is False
    assert operation(pool, "SEAL-40", quantity, key) is True
    assert helpers.quantities(pool, "SEAL-40") == (expected, 0)
    refusal = refusal_of(operation, pool, "SEAL-40", quantity + 1, key)
    assert refusal.code == "operation_key_reused"
    refusal = refusal_of(operation, pool, "BELT-A50", quantity, key)
    assert refusal.code == "operation_key_reused"
    assert helpers.quantities(pool, "SEAL-40") == (expected, 0)


def test_double_click_on_receive(pool):
    for _ in range(10):
        key = uuid4()
        assert sorted(run_together(*[lambda: receive(pool, "SEAL-40", 1, key)] * 2)) == [False, True]
    assert helpers.quantities(pool, "SEAL-40") == (15, 0)


def test_adjustment_below_the_reserved_quantity_is_refused(pool):
    helpers.reserve(pool, helpers.intervention_in(pool, "assigned"), ("SEAL-40", 3))
    refusal = refusal_of(adjust, pool, "SEAL-40", -3)
    assert refusal.code == "below_reserved"
    assert "5 in stock and 3 reserved: a change of -3 would leave 2." in refusal.message
    assert "Nothing was changed." in refusal.message
    assert helpers.quantities(pool, "SEAL-40") == (5, 3)
    adjust(pool, "SEAL-40", -2)  # exactly the reserved quantity
    assert helpers.quantities(pool, "SEAL-40") == (3, 3)


def test_first_receipt_of_a_part_creates_its_stock_row(pool, seeded_db):
    seeded_db.execute("INSERT INTO part (reference, name) VALUES ('NEW-1', 'New part')")
    assert refusal_of(adjust, pool, "NEW-1", -1).code == "below_reserved"
    receive(pool, "NEW-1", 4)
    assert helpers.quantities(pool, "NEW-1") == (4, 0)


def test_invalid_stock_changes(pool):
    assert refusal_of(receive, pool, "SEAL-40", 0).code == "invalid_quantity"
    assert refusal_of(receive, pool, "SEAL-40", -1).code == "invalid_quantity"
    assert refusal_of(adjust, pool, "SEAL-40", 0).code == "invalid_quantity"


def test_q3_lists_every_part_with_the_interventions_holding_it(pool, seeded_db):
    seeded_db.execute("INSERT INTO part (reference, name) VALUES ('NEW-1', 'New part')")
    first = helpers.intervention_in(pool, "assigned")
    helpers.reserve(pool, first, ("SEAL-40", 1))
    helpers.reserve(pool, first, ("SEAL-40", 1))  # same intervention, counted once
    helpers.reserve(pool, helpers.intervention_in(pool, "assigned"), ("SEAL-40", 1))
    cancelled = helpers.intervention_in(pool, "assigned")
    helpers.reserve(pool, cancelled, ("SEAL-40", 1), ("BELT-A50", 1))
    helpers.cancel(pool, cancelled)
    fes = helpers.fetch_one(pool, "SELECT id FROM site WHERE code = 'FES'")["id"]
    names = ("physical", "reserved", "available", "interventions")
    rows = {r["reference"]: tuple(r[n] for n in names) for r in stock.site_stock(pool, fes)}
    assert rows["SEAL-40"] == (5, 3, 2, 2)
    assert rows["BELT-A50"] == (8, 0, 8, 0)
    assert rows["NEW-1"] == (0, 0, 0, 0)
