"""The closing page and the Report part of the intervention page, through HTTP."""

import re
from uuid import uuid4

import pytest
from pymongo import MongoClient

from app.services import closure
from tests import helpers


@pytest.fixture
def web_pool(client):
    """After each test, every stock row must be the sum of its movements."""
    yield client.app.state.pool
    assert helpers.stock_differences(client.app.state.pool) == []


@pytest.fixture
def url(web_pool):
    intervention_id = helpers.intervention_in(web_pool, "in_progress")
    helpers.reserve(web_pool, intervention_id, ("SEAL-40", 2))
    return f"/interventions/{intervention_id}"


@pytest.fixture
def mongo_down(client):
    with MongoClient("mongodb://localhost:1", serverSelectionTimeoutMS=200) as unreachable:
        state = client.app.state
        original, state.mongo = state.mongo, unreachable
        yield
        state.mongo = original


INSPECTION = {
    "type": "inspection",
    "performed_at": "2026-12-20T10:30",
    "summary": "Quarterly <inspection>",
    "checklist.item": ["Guard in place", "No leak", ""],
    "checklist.ok": ["true", "false", ""],
    "checklist.comment": ["", "Slight leak", ""],
    "measurements.name": ["temperature", "pressure"],
    "measurements.unit": ["C", "bar"],
    "measurements.value": ["92", "4.2"],
    "measurements.min": ["20", "3"],
    "measurements.max": ["80", "6"],
    "reason": "Inspection finished",
}
REPAIR = {
    "type": "repair",
    "performed_at": "2026-12-20T10:30",
    "summary": "Bearing replaced",
    "symptoms": ["Abnormal noise", "", "Vibration"],
    "diagnosis": "Worn bearing",
    "actions.description": ["Bearing replaced", "Test run"],
    "actions.duration_min": ["45", "10"],
    "reason": "Repair finished",
}


def field_names(html):
    """Names of the fields of the closing page, without the invisible empty lines."""
    form = html.split('action="/interventions/', 1)[1].split("</form>", 1)[0]
    form = re.sub(r"<(template|noscript).*?</\1>", "", form, flags=re.S)
    return set(re.findall(r'name="([^"]+)"', form))


def report_section(html):
    return html.split('<section id="report"', 1)[1].split("</section>", 1)[0]


def cells(html):
    rows = re.findall(r"<tr>(.*?)</tr>", html, re.S)
    text = [[re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td.*?</td>", r)] for r in rows]
    return [row for row in text if row]


def test_only_the_fields_of_the_chosen_type_are_shown(client, url):
    common = {"operation_id", "type", "performed_at", "summary", "reason"}
    assert field_names(client.get(f"{url}/close").text) == common
    page = client.get(f"{url}/close?type=inspection").text
    assert field_names(page) == common | {n for n in INSPECTION if "." in n}
    assert 'value="Work completed"' in page
    assert "(2) are consumed" in page
    page = client.get(f"{url}/close?type=repair").text
    assert field_names(page) == set(REPAIR) | common
    assert field_names(client.get(f"{url}/close?type=other").text) == common


def test_changing_the_type_with_htmx_adds_no_hidden_line(client, url):
    page = client.get(f"{url}/close?type=repair", headers={"HX-Request": "true"}).text
    fields = page.split('id="type-fields"', 1)[1]
    assert "<noscript>" not in fields
    assert fields.count('name="symptoms"') == 2  # one line, and the one of the template


def test_closing_with_an_inspection(client, web_pool, url):
    assert f'href="{url}/close"' in client.get(url).text
    form = client.get(f"{url}/close?type=inspection").text
    key = re.search(r'name="operation_id" value="([^"]+)"', form).group(1)
    page = client.post(f"{url}/close", data={**INSPECTION, "operation_id": key})
    assert page.url.path == url
    assert "Intervention closed." in page.text
    assert "Inspection finished" in page.text
    report = report_section(page.text)
    assert "20/12/2026 10:30" in report
    assert "Quarterly &lt;inspection&gt;" in report
    assert cells(report) == [
        ["Guard in place", "OK", ""],
        ["No leak", "Not OK", "Slight leak"],
        ["temperature", "92.0 C", "20.0", "80.0", "Out of tolerance"],
        ["pressure", "4.2 bar", "3.0", "6.0", "Within limits"],
    ]
    assert ">Consumed</span>" in page.text
    assert helpers.quantities(web_pool, "SEAL-40") == (3, 0)


def test_closing_with_a_repair_then_again(client, url):
    page = client.post(f"{url}/close", data={**REPAIR, "operation_id": str(uuid4())})
    assert "Intervention closed." in page.text
    report = report_section(page.text)
    assert "<div>Abnormal noise</div><div>Vibration</div>" in report
    assert "Worn bearing" in report
    assert cells(report) == [["Bearing replaced", "45 min"], ["Test run", "10 min"]]

    again = {**REPAIR, "operation_id": str(uuid4()), "summary": "Another report"}
    page = client.post(f"{url}/close", data=again)
    assert "Already closed." in page.text
    assert "the report you just sent was not saved" in page.text
    assert "Another report" not in page.text


def test_refused_inspection_keeps_everything(client, url):
    form = {**INSPECTION, "operation_id": str(uuid4()), "measurements.min": ["90", "3"]}
    page = client.post(f"{url}/close", data=form)
    assert page.status_code == 422
    assert "Measurement 1: The minimum must not be greater than the maximum." in page.text
    assert "Nothing was saved." in page.text
    for value in (
        form["operation_id"], "2026-12-20T10:30", "Guard in place", "No leak", "Slight leak",
        "temperature", "bar", "92", "4.2", "90", "Inspection finished",
    ):
        assert f'value="{value}"' in page.text, value
    assert "Quarterly &lt;inspection&gt;</textarea>" in page.text
    assert re.search(r'id="type_inspection"[^>]*checked', page.text)
    assert re.findall(r'value="(true|false)" selected', page.text) == ["true", "false"]


def test_refused_repair_keeps_everything(client, url):
    page = client.post(f"{url}/close", data={**REPAIR, "actions.duration_min": ["45", "long"]})
    assert "Form identifier is required." in page.text
    assert "Action 2, duration must be a whole number of minutes" in page.text
    for value in ("Abnormal noise", "Vibration", "Bearing replaced", "Test run", "45", "long"):
        assert f'value="{value}"' in page.text, value
    assert "Worn bearing</textarea>" in page.text


def test_unknown_fields_are_refused(client, web_pool, url):
    form = {**INSPECTION, "operation_id": str(uuid4())}
    for extra in (
        {"measurements.out_of_tolerance": ["false", "false"]},
        {"site_code": "CAS"},
        {"checklist": "x", "diagnosis": "Worn"},
    ):
        page = client.post(f"{url}/close", data={**form, **extra})
        assert page.status_code == 422
        assert "is not accepted in this form." in page.text
    assert helpers.quantities(web_pool, "SEAL-40") == (5, 2)


def test_closing_page_is_not_available_in_other_statuses(client, web_pool):
    for status in ("open", "assigned", "closed", "cancelled"):
        address = f"/interventions/{helpers.intervention_in(web_pool, status)}"
        assert f'href="{address}/close"' not in client.get(address).text
        page = client.get(f"{address}/close")
        assert page.status_code == 409
        assert "available only while the work is in progress" in page.text


def test_intervention_cancelled_while_the_report_was_typed(client, web_pool, url):
    client.post(f"{url}/cancel", data={"reason": "Not needed"})
    page = client.post(f"{url}/close", data={**REPAIR, "operation_id": str(uuid4())})
    assert page.status_code == 409
    assert "This intervention is cancelled, so it cannot be closed. Nothing was changed." in page.text
    assert "Worn bearing</textarea>" in page.text


def test_mongodb_unavailable_while_closing(client, web_pool, url, mongo_down):
    page = client.post(f"{url}/close", data={**REPAIR, "operation_id": str(uuid4())})
    assert page.status_code == 503
    assert "The intervention is not closed" in page.text
    assert "The closure is pending and can be resumed." in page.text
    assert "alert-success" not in page.text
    assert "Closure pending" in page.text
    assert "alert-success" not in client.get(url).text
    assert helpers.quantities(web_pool, "SEAL-40") == (5, 2)


def test_pending_report_is_not_shown_as_final(client, web_pool, reports, url):
    """Even when it is already in MongoDB, between steps 2 and 3."""
    payload = helpers.add_pending_closure(web_pool, url.split("/")[-1])
    closure.save_report(reports, payload)
    report = report_section(client.get(url).text)
    assert "There is no final report yet: the closure is pending." in report
    assert "Worn bearing" not in report


def test_detail_page_opens_without_mongodb(client, web_pool, url, mongo_down):
    page = client.get(f"/interventions/{helpers.CLOSED_ID}")
    assert page.status_code == 200
    assert "The report cannot be loaded, because MongoDB is not available." in page.text
    assert "History" in page.text
    assert client.get(url).status_code == 200


def test_report_section_without_a_report(client, web_pool, url):
    assert "None yet." in report_section(client.get(url).text)
    cancelled = helpers.intervention_in(web_pool, "cancelled")
    page = client.get(f"/interventions/{cancelled}").text
    assert "This intervention was cancelled." in report_section(page)
    # The demo reports are not loaded in the test database.
    page = client.get(f"/interventions/{helpers.CLOSED_ID}").text
    assert "was not found in MongoDB" in report_section(page)
