"""The five scenarios of README.md, S1 to S5, done from the pages like a user."""

import os
import re
import subprocess
import sys
import time

import httpx2
import pytest

from tests import helpers
from tests.test_closure import assert_closed_once, operation_of, working  # noqa: F401
from tests.test_closure_pages import REPAIR
from tests.test_import_pages import counters, lines, upload
from tests.test_stock import run_together
from tests.test_stock_pages import reserve


@pytest.fixture
def pool(client):
    """After each scenario, every stock row must be the sum of its movements."""
    yield client.app.state.pool
    assert helpers.stock_differences(client.app.state.pool) == []


def active_reservations(pool):
    query = "SELECT count(*) AS n FROM reservation WHERE status = 'active'"
    return helpers.fetch_one(pool, query)["n"]


def test_s1_one_part_unavailable(client, pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    before = helpers.snapshot(pool, intervention_id)
    page = reserve(client, pool, intervention_id, ("BELT-A50", 2), ("BRG-6204", 3))
    assert "Bearing 6204 (BRG-6204): 3 requested, 1 available. No parts were reserved." in page.text
    assert "(BELT-A50): 2 requested" not in page.text
    assert helpers.snapshot(pool, intervention_id) == before


def test_s2_last_part_two_sessions(client, pool):
    for _ in range(20):
        ids = [helpers.intervention_in(pool, "assigned") for _ in range(2)]
        pages = run_together(
            *[lambda i=i: reserve(client, pool, i, ("BRG-6204", 1)) for i in ids]
        )
        assert sorted(page.status_code for page in pages) == [200, 409]
        [refused] = [page for page in pages if page.status_code == 409]
        assert "1 requested, 0 available. No parts were reserved." in refused.text
        assert helpers.quantities(pool, "BRG-6204") == (1, 1)
        assert active_reservations(pool) == 1
        for intervention_id in ids:
            helpers.cancel(pool, intervention_id)  # gives the bearing back


def test_s3_double_cancellation(client, pool):
    intervention_id = helpers.intervention_in(pool, "assigned")
    reserve(client, pool, intervention_id, ("SEAL-40", 2))
    cancel_address = f"/interventions/{intervention_id}/cancel"
    first = client.post(cancel_address, data={"reason": "First tab"})
    assert "Intervention cancelled." in first.text
    second = client.post(cancel_address, data={"reason": "Second tab"})
    assert "Already cancelled" in second.text
    assert helpers.quantities(pool, "SEAL-40") == (5, 0)
    state = helpers.snapshot(pool, intervention_id)
    assert [event["to_status"] for event in state["events"]].count("cancelled") == 1
    assert [m["kind"] for m in state["stock_movement"]].count("release") == 1


def page_without_form_id(client, url):
    """The page, without the reservation ID that is new each time the form is displayed."""
    return re.sub(r'name="reservation_id" value="[^"]+"', "", client.get(url).text)


def test_s4_imports(client):
    # Import the JSON twice: the second run skips everything.
    first = upload(client, "equipment_valid.json").text
    assert counters(first) == {"Inserted": 2, "Updated": 0, "Skipped": 1, "Rejected": 0}
    second = upload(client, "equipment_valid.json").text
    assert counters(second) == {"Inserted": 0, "Updated": 0, "Skipped": 3, "Rejected": 0}

    # A valid XML with one unknown equipment: one rejected, the others inserted.
    page = upload(client, "requests_unknown_equipment.xml").text
    assert counters(page) == {"Inserted": 2, "Updated": 0, "Skipped": 0, "Rejected": 1}
    assert ("REQ-2026-004", "Rejected", "Unknown equipment PUMP-99 at site CAS.") in lines(page)

    # Change a status, then replay the XML: nothing duplicated, status kept.
    listing = client.get("/", params={"status": "open"}).text
    url = re.search(r'href="(/interventions/[^"]+)">Abnormal noise<', listing).group(1)
    technician = helpers.technician_id(client.app.state.pool)
    client.post(f"{url}/assign", data={"technician_id": technician, "reason": "Available"})
    detail = page_without_form_id(client, url)

    replay = upload(client, "requests_unknown_equipment.xml").text
    assert counters(replay) == {"Inserted": 0, "Updated": 0, "Skipped": 2, "Rejected": 1}
    assert page_without_form_id(client, url) == detail
    assert "Imported from requests_unknown_equipment.xml" in detail
    everything = client.get("/").text
    assert everything.count(">Abnormal noise<") == 1
    assert everything.count(">Slow press cycle<") == 1


ADDRESS = "http://127.0.0.1:8123"


def start_application():
    """The real application in its own process, on the test databases."""
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8123"],
        env={**os.environ, "DEMO_MODE": "true"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(100):
        try:
            httpx2.get(f"{ADDRESS}/health")
            return process
        except httpx2.TransportError:
            assert process.poll() is None, "The application did not start"
            time.sleep(0.1)
    process.kill()
    raise AssertionError("The application does not answer")


def test_s5_interruption(pool, reports, working):  # noqa: F811
    url = f"{ADDRESS}/interventions/{working}"
    before = helpers.snapshot(pool, working)

    # Close with the simulated interruption: the process really stops, without an answer.
    first = start_application()
    try:
        form = httpx2.get(f"{url}/close?type=repair").text
        key = re.search(r'name="operation_id" value="([^"]+)"', form).group(1)
        data = {**REPAIR, "operation_id": key, "simulate_interruption": "on"}
        with pytest.raises(httpx2.TransportError):
            httpx2.post(f"{url}/close", data=data)
        assert first.wait(timeout=10) == 1
    finally:
        first.kill()

    # Restart in a new process: pending, with stock and status unchanged.
    second = start_application()
    try:
        assert second.pid != first.pid
        page = httpx2.get(url).text
        assert "Resume closure" in page
        assert operation_of(pool, working)["status"] == "pending"
        assert reports.count_documents({}) == 1
        after = helpers.snapshot(pool, working)
        assert {**after, "closure_operation": None} == {**before, "closure_operation": None}

        # Resume: one report, one consumption, one closure event.
        page = httpx2.post(f"{url}/resume", follow_redirects=True).text
        assert "Closure resumed and completed." in page
        assert_closed_once(pool, reports, working)

        # Resume again: nothing changes.
        closed, saved = helpers.snapshot(pool, working), list(reports.find())
        page = httpx2.post(f"{url}/resume", follow_redirects=True).text
        assert "Already closed" in page
        assert helpers.snapshot(pool, working) == closed
        assert list(reports.find()) == saved
    finally:
        second.terminate()
        second.wait(timeout=10)
