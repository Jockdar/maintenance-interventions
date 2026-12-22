"""Closing with a report in three steps, tested without the web pages."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError
from pymongo import MongoClient, monitoring

from app.repositories import sql_closures
from app.schemas.messages import error_messages
from app.services import closure
from app.services.errors import BusinessError
from tests import helpers
from tests.test_lifecycle import wait_for_blocked_sessions
from tests.test_stock import refusal_of, run_together


@pytest.fixture(autouse=True)
def movement_invariant(pool):
    """After each test, every stock row must be the sum of its movements."""
    yield
    assert helpers.stock_differences(pool) == []


@pytest.fixture
def unreachable_reports():
    with MongoClient("mongodb://localhost:1", serverSelectionTimeoutMS=200) as client:
        yield client.maintenance_test.reports


@pytest.fixture
def working(pool):
    """An intervention in progress with two reservations, one part being in both."""
    intervention_id = helpers.intervention_in(pool, "in_progress")
    helpers.reserve(pool, intervention_id, ("SEAL-40", 2), ("BRG-6204", 1))
    helpers.reserve(pool, intervention_id, ("SEAL-40", 1))
    return intervention_id


def operation_of(pool, intervention_id):
    return helpers.fetch_one(
        pool, "SELECT * FROM closure_operation WHERE intervention_id = %s", (intervention_id,)
    )


def consumptions(state, intervention_id):
    """The consumption movements of this intervention. The demo data has others."""
    own = {r["id"] for r in state["reservation"] if r["intervention_id"] == intervention_id}
    return [
        m for m in state["stock_movement"]
        if m["kind"] == "consume" and m["reservation_id"] in own
    ]


def assert_closed_once(pool, reports, intervention_id):
    """One report, one consumption of each line, one closing event."""
    state = helpers.snapshot(pool, intervention_id)
    assert state["intervention"]["status"] == "closed"
    assert [event["to_status"] for event in state["events"]].count("closed") == 1
    assert reports.count_documents({"intervention_id": str(intervention_id)}) == 1
    operation = operation_of(pool, intervention_id)
    assert (operation["status"], operation["report_payload"]) == ("completed", None)
    consumed = consumptions(state, intervention_id)
    assert sorted((m["physical_delta"], m["reserved_delta"]) for m in consumed) == [
        (-2, -2), (-1, -1), (-1, -1),
    ]
    assert helpers.quantities(pool, "SEAL-40") == (2, 0)
    assert helpers.quantities(pool, "BRG-6204") == (0, 0)


# Normal closure --------------------------------------------------------------


def test_closing_consumes_every_reservation(pool, reports, working):
    result = helpers.close(pool, reports, working)
    assert result.already_done is False
    assert_closed_once(pool, reports, working)
    state = helpers.snapshot(pool, working)
    consumed = consumptions(state, working)
    assert all(m["operation_key"] == m["reservation_id"] for m in consumed)
    own = [r["status"] for r in state["reservation"] if r["intervention_id"] == working]
    assert own == ["consumed", "consumed"]


def test_closing_without_parts(pool, reports):
    intervention_id = helpers.intervention_in(pool, "in_progress")
    before = helpers.snapshot(pool, intervention_id)
    helpers.close(pool, reports, intervention_id)
    after = helpers.snapshot(pool, intervention_id)
    assert after["intervention"]["status"] == "closed"
    assert after["events"][-1]["reason"] == "Closed by a test"
    for table in ("stock", "reservation", "stock_movement"):
        assert after[table] == before[table]
    assert reports.count_documents({}) == 1


def test_closing_keeps_the_reservations_of_other_interventions(pool, reports, working):
    other = helpers.intervention_in(pool, "assigned")
    helpers.reserve(pool, other, ("SEAL-40", 1))
    helpers.close(pool, reports, working)
    assert helpers.quantities(pool, "SEAL-40") == (2, 1)


def test_inspection_document(pool, reports):
    intervention_id = helpers.intervention_in(pool, "in_progress")
    form = helpers.closing_form(
        helpers.inspection(
            summary="  Quarterly inspection ",
            measurements=[
                {"name": "temperature", "unit": "C", "value": "92", "min": "20", "max": "80"},
                {"name": "pressure", "unit": "bar", "value": "6", "min": "3", "max": "6"},
                {"name": "oil", "unit": "l", "value": "0.5", "min": "1", "max": "2"},
            ],
        )
    )
    helpers.close(pool, reports, intervention_id, form, username="s.alaoui")
    document = reports.find_one()
    tolerance = [m.pop("out_of_tolerance") for m in document["measurements"]]
    assert tolerance == [True, False, True]  # a value on the limit is accepted
    assert document == {
        "_id": form["operation_id"],
        "schema_version": 1,
        "intervention_id": str(intervention_id),
        "type": "inspection",
        "site_code": "FES",
        "equipment_code": "PUMP-01",
        "author": "s.alaoui",
        "performed_at": datetime(2026, 12, 20, 10, 30, tzinfo=UTC),
        "summary": "Quarterly inspection",
        "checklist": [{"item": "Guard in place", "ok": True, "comment": ""}],
        "measurements": [
            {"name": "temperature", "unit": "C", "value": 92.0, "min": 20.0, "max": 80.0},
            {"name": "pressure", "unit": "bar", "value": 6.0, "min": 3.0, "max": 6.0},
            {"name": "oil", "unit": "l", "value": 0.5, "min": 1.0, "max": 2.0},
        ],
    }


def test_repair_document_with_a_real_date_in_moroccan_time(pool, reports):
    intervention_id = helpers.intervention_in(pool, "in_progress")
    # In July 2026 Morocco was one hour ahead of UTC.
    form = helpers.closing_form(helpers.repair(performed_at="2026-07-01T10:30"))
    helpers.close(pool, reports, intervention_id, form)
    [document] = reports.find({"performed_at": {"$type": "date"}})
    assert document["performed_at"] == datetime(2026, 7, 1, 9, 30, tzinfo=UTC)
    assert document["type"] == "repair"
    assert document["symptoms"] == ["Abnormal noise"]
    assert document["diagnosis"] == "Worn bearing"
    assert document["actions"] == [{"description": "Bearing replaced", "duration_min": 45}]
    assert "checklist" not in document and "measurements" not in document


# Invalid reports ---------------------------------------------------------------

MEASUREMENT = {"name": "temperature", "unit": "C", "value": "92", "min": "20", "max": "80"}
ACTION = {"description": "Bearing replaced", "duration_min": "45"}
inspection, repair = helpers.inspection, helpers.repair


def without(report, field):
    return {name: value for name, value in report.items() if name != field}


INVALID_REPORTS = [
    ({}, "Choose the type of report."),
    (without(repair(), "type"), "Choose the type of report."),
    (repair(type="other"), "Choose the type of report."),
    (without(repair(), "performed_at"), "Date of the work is required."),
    (repair(performed_at=""), "Date of the work is required."),
    (repair(performed_at="2026-02-30T10:00"), "Date of the work is not valid."),
    (repair(performed_at="2026-12-20T10:00Z"), "Date of the work is not valid."),
    (without(repair(), "summary"), "Summary is required."),
    (repair(summary="   "), "Summary is required."),
    (repair(summary="x" * 5001), "Summary is too long (maximum 5000 characters)."),
    (repair(summary="a\x00b"), "Summary is not valid."),
    # Inspection
    (inspection(checklist=[], measurements=[]),
     "Add at least one checklist item or one measurement."),
    (without(without(inspection(), "checklist"), "measurements"),
     "Add at least one checklist item or one measurement."),
    (inspection(checklist=[{"item": "", "ok": "true"}]), "Checklist item 1, item is required."),
    (inspection(checklist=[{"item": "Guard", "ok": ""}]), "Checklist item 1, result is required."),
    (inspection(measurements=[MEASUREMENT, {**MEASUREMENT, "min": "81"}]),
     "Measurement 2: The minimum must not be greater than the maximum."),
    (inspection(measurements=[{**MEASUREMENT, "value": ""}]), "Measurement 1, value is required."),
    (inspection(measurements=[{**MEASUREMENT, "value": "hot"}]),
     "Measurement 1, value must be a number."),
    (inspection(measurements=[{**MEASUREMENT, "value": "nan"}]),
     "Measurement 1, value must be a number."),
    (inspection(measurements=[{**MEASUREMENT, "max": "1e999"}]),
     "Measurement 1, maximum must be a number."),
    (inspection(measurements=[without(MEASUREMENT, "unit")]), "Measurement 1, unit is required."),
    # Repair
    (without(repair(), "symptoms"), "Add at least one symptom."),
    (repair(symptoms=[]), "Add at least one symptom."),
    (repair(symptoms=["Noise", " "]), "Symptom 2 is required."),
    (without(repair(), "diagnosis"), "Diagnosis is required."),
    (repair(diagnosis=" "), "Diagnosis is required."),
    (without(repair(), "actions"), "Add at least one action."),
    (repair(actions=[]), "Add at least one action."),
    (repair(actions=[{**ACTION, "description": ""}]), "Action 1, description is required."),
    (repair(actions=[{**ACTION, "duration_min": "0"}]),
     "Action 1, duration must be a whole number of minutes, from 1 to 100000."),
    # Unknown fields
    (repair(color="red"), "Color is not accepted in this form."),
    (repair(author="s.alaoui"), "Author is not accepted in this form."),
    (repair(checklist=[]), "Checklist is not accepted in this form."),
    (inspection(diagnosis="Worn"), "Diagnosis is not accepted in this form."),
    (inspection(measurements=[{**MEASUREMENT, "out_of_tolerance": "false"}]),
     "Measurement 1, out of tolerance is not accepted in this form."),
    (repair(actions=[{**ACTION, "cost": "5"}]), "Action 1, cost is not accepted in this form."),
]


@pytest.mark.parametrize("report, message", INVALID_REPORTS)
def test_invalid_report_writes_nothing(pool, reports, working, report, message):
    before = helpers.snapshot(pool, working)
    with pytest.raises(ValidationError) as refusal:
        helpers.close(pool, reports, working, {**helpers.closing_form(), "report": report})
    assert error_messages(refusal.value) == [message]
    assert helpers.snapshot(pool, working) == before
    assert reports.count_documents({}) == 0


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"reason": " "}, "Reason is required."),
        ({"operation_id": "x"}, "Form identifier is not valid."),
        ({"author_id": 2}, "Author id is not accepted in this form."),
    ],
)
def test_invalid_closing_form_writes_nothing(pool, reports, working, changes, message):
    before = helpers.snapshot(pool, working)
    with pytest.raises(ValidationError) as refusal:
        helpers.close(pool, reports, working, helpers.closing_form(**changes))
    assert error_messages(refusal.value) == [message]
    assert helpers.snapshot(pool, working) == before
    assert reports.count_documents({}) == 0


# Refusals and repeats ------------------------------------------------------------


@pytest.mark.parametrize("status", ["open", "assigned", "cancelled"])
def test_closing_is_refused_in_other_statuses(pool, reports, status):
    intervention_id = helpers.intervention_in(pool, status)
    before = helpers.snapshot(pool, intervention_id)
    refusal = refusal_of(helpers.close, pool, reports, intervention_id)
    assert refusal.code == "transition_refused"
    assert helpers.snapshot(pool, intervention_id) == before
    assert reports.count_documents({}) == 0


def test_unknown_intervention(pool, reports):
    assert refusal_of(helpers.close, pool, reports, uuid4()).code == "intervention_not_found"


def test_new_report_on_a_closed_intervention_is_not_saved(pool, reports, working):
    helpers.close(pool, reports, working)
    before, saved = helpers.snapshot(pool, working), list(reports.find())
    again = helpers.close(pool, reports, working, helpers.closing_form(helpers.inspection()))
    assert again.already_done is True
    assert helpers.snapshot(pool, working) == before
    assert list(reports.find()) == saved


def test_second_report_is_refused_while_a_closure_is_pending(pool, reports, working):
    helpers.add_pending_closure(pool, working)
    before = helpers.snapshot(pool, working)
    refusal = refusal_of(helpers.close, pool, reports, working)
    assert refusal.code == "closure_pending"
    assert "The report you just sent was not saved" in refusal.message
    assert helpers.snapshot(pool, working) == before
    assert reports.count_documents({}) == 0


def test_form_already_used_for_another_intervention_is_refused(pool, reports, working):
    form = helpers.closing_form()
    helpers.close(pool, reports, working, form)
    other = helpers.intervention_in(pool, "in_progress")
    before = helpers.snapshot(pool, other)
    assert refusal_of(helpers.close, pool, reports, other, form).code == "operation_id_reused"
    assert helpers.snapshot(pool, other) == before
    assert reports.count_documents({}) == 1


# The three steps -----------------------------------------------------------------


def test_step_1_changes_neither_stock_nor_status(pool, working):
    before = helpers.snapshot(pool, working)
    payload = helpers.add_pending_closure(pool, working)
    after = helpers.snapshot(pool, working)
    operation = operation_of(pool, working)
    assert (operation["status"], operation["report_payload"]) == ("pending", payload)
    assert {**after, "closure_operation": None} == {**before, "closure_operation": None}


def test_step_2_repeated_never_replaces_the_report(pool, reports, working):
    payload = helpers.add_pending_closure(pool, working)
    closure.save_report(reports, payload)
    closure.save_report(reports, {**payload, "summary": "Other"})
    assert [report["summary"] for report in reports.find()] == ["Bearing replaced"]


def test_step_2_waits_for_the_journal(pool, reports, working):
    class Commands(monitoring.CommandListener):
        sent = []

        def started(self, event):
            self.sent.append(event.command)

        def succeeded(self, event):
            pass

        def failed(self, event):
            pass

    payload = helpers.add_pending_closure(pool, working)
    host, port = reports.database.client.address
    with MongoClient(host, port, event_listeners=[Commands()]) as client:
        closure.save_report(client[reports.database.name].reports, payload)
    [update] = [command for command in Commands.sent if "update" in command]
    assert update["writeConcern"]["j"] is True


def test_step_3_repeated_is_already_done(pool, reports, working):
    closure.save_report(reports, helpers.add_pending_closure(pool, working))
    assert closure.complete_closure(pool, working).already_done is False
    before = helpers.snapshot(pool, working)
    assert closure.complete_closure(pool, working).already_done is True
    assert helpers.snapshot(pool, working) == before
    assert_closed_once(pool, reports, working)


def test_step_3_is_all_or_nothing(pool, reports, working, monkeypatch):
    """An error at the very end of step 3 also cancels the consumption and the status."""
    payload = helpers.add_pending_closure(pool, working)
    closure.save_report(reports, payload)
    before = helpers.snapshot(pool, working)

    def fail(conn, operation_id):
        raise RuntimeError("stopped at the last moment")

    with monkeypatch.context() as patch:
        patch.setattr(sql_closures, "complete", fail)
        with pytest.raises(RuntimeError):
            closure.complete_closure(pool, working)
    assert helpers.snapshot(pool, working) == before
    closure.complete_closure(pool, working)
    assert_closed_once(pool, reports, working)


def test_step_3_without_a_closure_is_refused(pool, working):
    before = helpers.snapshot(pool, working)
    assert refusal_of(closure.complete_closure, pool, working).code == "no_closure"
    assert helpers.snapshot(pool, working) == before


def test_mongodb_unavailable_leaves_the_closure_pending(
    pool, reports, unreachable_reports, working
):
    before = helpers.snapshot(pool, working)
    refusal = refusal_of(helpers.close, pool, unreachable_reports, working)
    assert refusal.code == "report_not_saved"
    assert "The intervention is not closed" in refusal.message
    after = helpers.snapshot(pool, working)
    operation = operation_of(pool, working)
    assert operation["status"] == "pending"
    assert operation["report_payload"]["summary"] == "Bearing replaced"
    assert {**after, "closure_operation": None} == {**before, "closure_operation": None}
    assert reports.count_documents({}) == 0

    # Steps 2 and 3 can finish the work from the stored copy alone.
    closure.save_report(reports, operation["report_payload"])
    closure.complete_closure(pool, working)
    assert_closed_once(pool, reports, working)


# Simultaneous sessions ---------------------------------------------------------------


@pytest.mark.parametrize("same_form", [True, False])
def test_two_simultaneous_closures(pool, reports, seeded_db, working, same_form):
    """A double click (same form) or two tabs (two forms). Both really wait."""
    first = helpers.closing_form()
    forms = [first, first if same_form else helpers.closing_form()]
    with ThreadPoolExecutor(max_workers=2) as threads:
        with seeded_db.transaction():
            seeded_db.execute("SELECT 1 FROM intervention WHERE id = %s FOR UPDATE", (working,))
            futures = [threads.submit(helpers.close, pool, reports, working, f) for f in forms]
            assert len(wait_for_blocked_sessions(seeded_db, 2)) == 2
        errors = [future.exception(timeout=10) for future in futures]
        results = [f.result() for f, error in zip(futures, errors) if error is None]
    # The second one finds the closure pending or completed, depending on the moment.
    assert [r.already_done for r in results].count(False) == 1
    assert {e.code for e in errors if e is not None} <= {"closure_pending"}
    assert_closed_once(pool, reports, working)


def test_closing_and_cancelling_at_the_same_time(pool, reports):
    """20 times. Whatever the winner, there is one final status and the parts match it."""
    physical = helpers.quantities(pool, "FUSE-16A")[0]
    for _ in range(20):
        intervention_id = helpers.intervention_in(pool, "in_progress")
        helpers.reserve(pool, intervention_id, ("FUSE-16A", 1))
        closed, cancelled = run_together(
            lambda: helpers.close(pool, reports, intervention_id),
            lambda: helpers.cancel(pool, intervention_id),
        )
        state = helpers.snapshot(pool, intervention_id)
        saved = reports.count_documents({"intervention_id": str(intervention_id)})
        if isinstance(closed, BusinessError):
            assert closed.code == "transition_refused"
            assert (state["intervention"]["status"], saved) == ("cancelled", 0)
        else:
            assert cancelled.code in ("closure_pending", "transition_refused")
            assert (state["intervention"]["status"], saved) == ("closed", 1)
            physical -= 1
        assert helpers.quantities(pool, "FUSE-16A") == (physical, 0)
        assert helpers.stock_differences(pool) == []


def test_closing_and_reserving_at_the_same_time(pool, reports):
    """20 times. The reservation is consumed or refused, never left behind."""
    physical = helpers.quantities(pool, "FUSE-16A")[0]
    for _ in range(20):
        intervention_id = helpers.intervention_in(pool, "in_progress")
        closed, reserved = run_together(
            lambda: helpers.close(pool, reports, intervention_id),
            lambda: helpers.reserve(pool, intervention_id, ("FUSE-16A", 1)),
        )
        assert closed.already_done is False
        if isinstance(reserved, BusinessError):
            assert reserved.code in ("closure_pending", "reservation_refused")
        else:
            physical -= 1
        assert helpers.quantities(pool, "FUSE-16A") == (physical, 0)
        assert helpers.stock_differences(pool) == []
