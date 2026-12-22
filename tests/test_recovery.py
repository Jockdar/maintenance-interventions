"""Pending closures: what they block, and how they are resumed after an interruption."""

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from app.repositories import reports as report_repository
from app.services import closure
from scripts import show_closure
from tests import helpers
from tests.test_closure import (  # noqa: F401 (fixtures)
    assert_closed_once,
    movement_invariant,
    operation_of,
    unreachable_reports,
    working,
)
from tests.test_closure_pages import REPAIR, mongo_down, report_section  # noqa: F401
from tests.test_lifecycle import wait_for_blocked_sessions
from tests.test_pages import form_actions
from tests.test_stock import refusal_of, run_together


@pytest.fixture
def pending(pool, working):  # noqa: F811
    """A closure stopped between steps 1 and 2: its report is not in MongoDB yet."""
    helpers.add_pending_closure(pool, working)
    return working


# While a closure is pending, other changes are refused -----------------------


def assert_refused_without_change(pool, reports, intervention_id, function, *args):
    before = helpers.snapshot(pool, intervention_id)
    refusal = refusal_of(function, *args)
    assert refusal.code == "closure_pending"
    assert helpers.snapshot(pool, intervention_id) == before
    assert reports.count_documents({}) == 0


def test_pending_closure_refuses_cancelling(pool, reports, pending):
    assert_refused_without_change(pool, reports, pending, helpers.cancel, pool, pending)


def test_pending_closure_refuses_reserving(pool, reports, pending):
    line = ("FUSE-16A", 1)  # largely available
    assert_refused_without_change(pool, reports, pending, helpers.reserve, pool, pending, line)


def test_pending_closure_refuses_another_report(pool, reports, pending):
    assert_refused_without_change(pool, reports, pending, helpers.close, pool, reports, pending)


# Resuming after each interruption point ----------------------------------------------


def test_resume_without_a_closure_is_refused(pool, reports, working):  # noqa: F811
    """Interrupted before step 1 commits: nothing exists, the user submits again."""
    before = helpers.snapshot(pool, working)
    assert refusal_of(closure.resume, pool, reports, working).code == "no_closure"
    assert helpers.snapshot(pool, working) == before
    helpers.close(pool, reports, working)
    assert_closed_once(pool, reports, working)


def test_resume_after_step_1_writes_the_report(pool, reports, pending):
    payload = operation_of(pool, pending)["report_payload"]
    assert reports.count_documents({}) == 0
    assert closure.resume(pool, reports, pending).already_done is False
    assert_closed_once(pool, reports, pending)
    report = reports.find_one()
    assert report["_id"] == payload["_id"]
    assert report["summary"] == "Bearing replaced"


def test_resume_after_step_2_keeps_the_report(pool, reports, pending):
    closure.save_report(reports, operation_of(pool, pending)["report_payload"])
    saved = reports.find_one()
    assert closure.resume(pool, reports, pending).already_done is False
    assert_closed_once(pool, reports, pending)
    assert reports.find_one() == saved


def test_resume_after_step_3_is_already_done(pool, reports, pending):
    closure.resume(pool, reports, pending)
    before, saved = helpers.snapshot(pool, pending), list(reports.find())
    assert closure.resume(pool, reports, pending).already_done is True
    assert helpers.snapshot(pool, pending) == before
    assert list(reports.find()) == saved
    assert_closed_once(pool, reports, pending)


def test_mongodb_unavailable_during_resume(
    pool, reports, unreachable_reports, pending  # noqa: F811
):
    before = helpers.snapshot(pool, pending)
    refusal = refusal_of(closure.resume, pool, unreachable_reports, pending)
    assert refusal.code == "report_not_saved"
    assert helpers.snapshot(pool, pending) == before
    assert closure.resume(pool, reports, pending).already_done is False  # MongoDB is back
    assert_closed_once(pool, reports, pending)


# Simultaneous sessions ------------------------------------------------------------------


def test_two_simultaneous_resumes_really_wait(pool, reports, seeded_db, pending):
    with ThreadPoolExecutor(max_workers=2) as threads:
        with seeded_db.transaction():
            seeded_db.execute("SELECT 1 FROM intervention WHERE id = %s FOR UPDATE", (pending,))
            futures = [threads.submit(closure.resume, pool, reports, pending) for _ in range(2)]
            assert len(wait_for_blocked_sessions(seeded_db, 2)) == 2
        results = [future.result(timeout=10) for future in futures]
    assert sorted(result.already_done for result in results) == [False, True]
    assert_closed_once(pool, reports, pending)


def test_two_simultaneous_resumes_20_times(pool, reports):
    """Without holding them, so that they also write to MongoDB at the same moment."""
    for _ in range(20):
        intervention_id = helpers.intervention_in(pool, "in_progress")
        helpers.reserve(pool, intervention_id, ("FUSE-16A", 1))
        helpers.add_pending_closure(pool, intervention_id)
        results = run_together(*[lambda: closure.resume(pool, reports, intervention_id)] * 2)
        assert sorted(result.already_done for result in results) == [False, True]
        assert reports.count_documents({"intervention_id": str(intervention_id)}) == 1
        events = helpers.snapshot(pool, intervention_id)["events"]
        assert [event["to_status"] for event in events].count("closed") == 1
    assert helpers.quantities(pool, "FUSE-16A") == (10, 0)


@pytest.mark.parametrize("report_already_saved", [False, True])
def test_resume_while_the_first_request_is_running(
    pool, reports, working, monkeypatch, report_already_saved  # noqa: F811
):
    """The first request is stopped just before, or just after, its write in MongoDB.

    A resume then does all the work. When the first request continues, it changes nothing.
    """
    real_save = report_repository.save
    first_is_waiting, resume_is_done = threading.Event(), threading.Event()

    def slow_save(collection, document):
        if report_already_saved:
            real_save(collection, document)
        first_is_waiting.set()
        assert resume_is_done.wait(timeout=10)
        if not report_already_saved:
            real_save(collection, document)

    monkeypatch.setattr(report_repository, "save", slow_save)
    with ThreadPoolExecutor(max_workers=1) as threads:
        first = threads.submit(helpers.close, pool, reports, working)
        assert first_is_waiting.wait(timeout=10)
        monkeypatch.setattr(report_repository, "save", real_save)
        assert closure.resume(pool, reports, working).already_done is False
        after_resume, saved = helpers.snapshot(pool, working), list(reports.find())
        resume_is_done.set()
        # Its own report is the final one, so its user is told that the closure succeeded.
        assert first.result(timeout=10).already_done is False
    assert helpers.snapshot(pool, working) == after_resume
    assert list(reports.find()) == saved
    assert_closed_once(pool, reports, working)


# Pages ----------------------------------------------------------------------------------


class Stopped(Exception):
    """Replaces the end of the process, which a test in the same process cannot survive."""


@pytest.fixture
def exits(monkeypatch):
    codes = []

    def fake_exit(code):
        codes.append(code)
        raise Stopped

    monkeypatch.setattr(closure.os, "_exit", fake_exit)
    return codes


def set_demo_mode(client, value):
    state = client.app.state
    state.settings = replace(state.settings, demo_mode=value)


def closing_data(**changes):
    return {**REPAIR, "operation_id": str(uuid4()), "simulate_interruption": "on", **changes}


def test_interruption_happens_only_in_demo_mode(client, pool, reports, working, exits):  # noqa: F811
    url = f"/interventions/{working}"
    set_demo_mode(client, False)
    assert "simulate_interruption" not in client.get(f"{url}/close").text
    page = client.post(f"{url}/close", data=closing_data())
    assert "Intervention closed." in page.text
    assert exits == []
    assert_closed_once(pool, reports, working)


def test_interruption_in_demo_mode_is_right_after_step_2(
    client, pool, reports, working, exits  # noqa: F811
):
    url = f"/interventions/{working}"
    set_demo_mode(client, True)
    assert "Simulate interruption after saving the report" in client.get(f"{url}/close").text

    # A refused form does not stop the application, and the box stays ticked.
    page = client.post(f"{url}/close", data=closing_data(summary=""))
    assert 'name="simulate_interruption" autocomplete="off" checked' in page.text
    assert exits == []

    with pytest.raises(Stopped):
        client.post(f"{url}/close", data=closing_data())
    assert exits == [1]
    assert operation_of(pool, working)["status"] == "pending"
    assert reports.count_documents({}) == 1
    assert helpers.quantities(pool, "SEAL-40") == (5, 3)

    # Never during a resume, even if the field is sent.
    page = client.post(f"{url}/resume", data={"simulate_interruption": "on"})
    assert "Closure resumed and completed." in page.text
    assert exits == [1]
    assert_closed_once(pool, reports, working)


def test_pending_closure_on_the_pages(client, pool, reports, pending):
    listing = client.get("/", params={"status": "in_progress"}).text
    assert "Closure pending" in listing
    assert f'href="/interventions/{pending}#next-step">Resume<' in listing

    url = f"/interventions/{pending}"
    page = client.get(url).text
    assert "Noureddine Khender sent the closing report on" in page
    assert "still in progress, and no part was consumed" in page
    assert form_actions(page) == ["resume"]
    assert f'href="{url}/close"' not in page
    assert 'Use "Resume closure" below.' in client.get(f"{url}/close").text.replace("&#34;", '"')

    # Another user resumes: the report and the history keep the original author.
    client.post("/current-user", data={"user_id": helpers.user_id(pool, "s.alaoui")})
    page = client.post(f"{url}/resume").text
    assert "Closure resumed and completed." in page
    assert form_actions(page) == []
    assert "Noureddine Khender" in report_section(page)
    event = helpers.snapshot(pool, pending)["events"][-1]
    assert (event["to_status"], event["author_id"]) == ("closed", helpers.user_id(pool))
    assert event["reason"] == "Closed by a test"

    page = client.post(f"{url}/resume").text
    assert "Already closed: the closure was completed before." in page
    assert_closed_once(pool, reports, pending)


def test_resume_page_when_mongodb_is_unavailable(client, pool, pending, mongo_down):  # noqa: F811
    page = client.post(f"/interventions/{pending}/resume")
    assert page.status_code == 503
    assert "The closure is pending and can be resumed." in page.text
    assert "alert-success" not in page.text
    assert form_actions(page.text) == ["resume"]


def test_resume_page_without_a_closure(client, working):  # noqa: F811
    page = client.post(f"/interventions/{working}/resume")
    assert page.status_code == 409
    assert "no closure to resume" in page.text
    assert client.post(f"/interventions/{uuid4()}/resume").status_code == 404


# The script for the presentation ------------------------------------------------------------


def test_show_closure_before_and_after(pool, reports, pending, capsys):
    before = helpers.snapshot(pool, pending)
    assert show_closure.main([str(pending)]) == 0
    text = capsys.readouterr().out
    assert "Status:                in_progress" in text
    assert "Closure operation:     pending, sent by n.khender" in text
    assert "Reports in MongoDB:    0" in text
    assert "Consumption movements: 0" in text
    assert "Closure events:        0" in text
    assert "SEAL-40 at FES: 5 physical, 3 reserved, 2 available" in text
    assert helpers.snapshot(pool, pending) == before

    closure.resume(pool, reports, pending)
    assert show_closure.main([str(pending)]) == 0
    text = capsys.readouterr().out
    assert "Status:                closed" in text
    assert "Closure operation:     completed" in text
    assert "Reports in MongoDB:    1" in text
    assert "Consumption movements: 3" in text
    assert "Closure events:        1" in text
    assert "SEAL-40 at FES: 2 physical, 0 reserved, 2 available" in text


def test_show_closure_with_a_wrong_id(pool, capsys):
    assert show_closure.main([]) == show_closure.main(["x"]) == 2
    assert show_closure.main([str(UUID(int=0))]) == 1
    assert "does not exist" in capsys.readouterr().out
