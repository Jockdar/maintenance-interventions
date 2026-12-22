"""The Reports page: report search (MongoDB), completed with the closures (PostgreSQL)."""

import re

import pytest
from pymongo import MongoClient

from app.repositories import sql_closures
from app.services import browse, closure
from app.services.errors import BusinessError
from tests import helpers


@pytest.fixture
def pool(client):
    return client.app.state.pool


@pytest.fixture
def library(pool, reports):
    """Four reports. Returns {summary: intervention ID}."""
    normal = [{"name": "pressure", "unit": "bar", "value": "4", "min": "3", "max": "6"}]
    contents = [
        helpers.repair(
            summary="Bearing replaced", performed_at="2026-12-01T08:00",
            symptoms=["Abnormal noise"], diagnosis="Worn bearing",
        ),
        helpers.repair(
            summary="V-belt changé à chaud", performed_at="2026-12-02T08:00",
            symptoms=["Slipping", "Pièce usée"], diagnosis="Price > 100 & <b>old</b>",
            actions=[{"description": "Tension adjusted", "duration_min": "5"}],
        ),
        helpers.inspection(summary="Too hot", performed_at="2026-12-03T08:00"),
        helpers.inspection(
            summary="All normal", performed_at="2026-12-04T08:00", measurements=normal
        ),
    ]
    ids = {}
    for content in contents:
        site = "CAS" if content["summary"] == "All normal" else "FES"
        intervention_id = helpers.create(
            pool, title=f"Work: {content['summary']}",
            equipment_id=helpers.equipment_id(pool, site, "PUMP-01"),
        ).intervention_id
        helpers.assign(pool, intervention_id)
        helpers.start(pool, intervention_id)
        form = helpers.closing_form(content)
        helpers.close(pool, reports, intervention_id, form, username="s.alaoui")
        ids[content["summary"]] = intervention_id
    return ids


def search(pool, reports, **filters):
    return [r["summary"] for r in browse.search_reports(pool, reports, filters)["rows"]]


def test_filters_and_order(pool, reports, library):
    assert search(pool, reports) == [
        "All normal", "Too hot", "V-belt changé à chaud", "Bearing replaced",
    ]
    assert search(pool, reports, type="inspection") == ["All normal", "Too hot"]
    assert search(pool, reports, site_code="CAS") == ["All normal"]
    assert search(pool, reports, out_of_tolerance="true") == ["Too hot"]
    assert search(pool, reports, type="repair", site_code="CAS") == []
    assert search(pool, reports, type="repair", site_code="FES", text="noise") == [
        "Bearing replaced"
    ]
    assert search(pool, reports, text="hot normal", out_of_tolerance="true") == ["Too hot"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("noise", ["Bearing replaced"]),  # symptoms
        ("worn", ["Bearing replaced"]),  # diagnosis
        ("tension", ["V-belt changé à chaud"]),  # actions
        ("NOISES", ["Bearing replaced"]),  # other case, plural
        ("piece", ["V-belt changé à chaud"]),  # without its accent
        ("pièce", ["V-belt changé à chaud"]),
        ("changé", ["V-belt changé à chaud"]),
        ("V-belt", ["V-belt changé à chaud"]),  # a hyphen inside a word
        ("tension noise", ["V-belt changé à chaud", "Bearing replaced"]),  # any of the words
        # These characters have a meaning in a MongoDB text search. Not here.
        ("-noise", ["Bearing replaced"]),
        ('"noise', ["Bearing replaced"]),
        ('"noise abnormal"', ["Bearing replaced"]),
        ("noise -bearing", ["Bearing replaced"]),
        ("100", ["V-belt changé à chaud"]),
        # No word at all: no result, and no error.
        *[(t, []) for t in ('"', "-", "--", '""', "%", ".*", "\\", "$", "'", "(", "🔧", "the")],
        ('{"$gt": ""}', []),
        ("$where", []),
        ("'; DROP TABLE report; --", []),
        ("unknownword", []),
    ],
)
def test_text_search_with_special_characters(client, pool, reports, library, text, expected):
    assert search(pool, reports, text=text) == expected
    page = client.get("/reports", params={"text": text})
    assert page.status_code == 200
    if not expected:
        assert "No report matches these filters." in page.text


def test_text_is_displayed_safely(client, reports, library):
    page = client.get("/reports", params={"text": '"><script>alert(1)</script>'}).text
    assert "<script>alert(1)" not in page
    assert 'value="&#34;&gt;&lt;script&gt;' in page


def test_page_content(client, reports, library):
    page = client.get("/reports", params={"out_of_tolerance": "true"}).text
    assert f'href="/interventions/{library["Too hot"]}#report">Work: Too hot<' in page
    assert "Salma Alaoui" in page and "s.alaoui" not in page
    assert "temperature: 92.0 C, limits 20.0 to 80.0" in page
    assert ">Final</span>" in page
    assert re.search(r'id="out_of_tolerance"[^>]*checked', page)
    # The username stays in MongoDB, and the detail page shows the full name too.
    assert reports.find_one({"summary": "Too hot"})["author"] == "s.alaoui"
    detail = client.get(f"/interventions/{library['Too hot']}").text
    section = detail.split('<section id="report"', 1)[1].split("</section>", 1)[0]
    assert "Salma Alaoui" in section and "s.alaoui" not in section


def test_pending_closure_is_marked(client, pool, reports, library):
    intervention_id = helpers.intervention_in(pool, "in_progress")
    closure.save_report(reports, helpers.add_pending_closure(pool, intervention_id))
    page = client.get("/reports").text
    assert page.count("Closure pending</span>") == 1
    assert page.count(">Final</span>") == 4
    closure.resume(pool, reports, intervention_id)
    page = client.get("/reports").text
    assert "Closure pending</span>" not in page
    assert page.count(">Final</span>") == 5


def test_closures_are_read_in_one_query(pool, reports, library, monkeypatch):
    calls = []
    real = sql_closures.list_for_reports
    monkeypatch.setattr(
        sql_closures, "list_for_reports", lambda conn, ids: calls.append(ids) or real(conn, ids)
    )
    browse.search_reports(pool, reports, {})
    assert [len(ids) for ids in calls] == [4]


def test_report_unknown_to_postgresql_is_still_listed(client, reports, library):
    document = reports.find_one({"summary": "Too hot"})
    document["_id"] = document["intervention_id"] = "90000000-0000-4000-8000-000000000001"
    reports.insert_one(document)
    page = client.get("/reports").text
    assert "No closure found" in page


def test_pages_never_repeat_or_lose_a_report(client, pool, reports, library):
    """45 reports with the same date: only the ID can order them."""
    model = reports.find_one({"summary": "Too hot"})
    ids = [f"90000000-0000-4000-8000-0000000000{n:02}" for n in range(45)]
    reports.delete_many({})
    reports.insert_many([{**model, "_id": i, "intervention_id": i} for i in ids])
    filters = {"out_of_tolerance": "true"}
    pages = [browse.search_reports(pool, reports, filters, page) for page in (1, 2, 3)]
    found = [row["_id"] for page in pages for row in page["rows"]]
    assert sorted(found) == ids
    assert [page["has_next"] for page in pages] == [True, True, False]
    html = client.get("/reports?out_of_tolerance=true&page=2").text
    assert 'href="/reports?out_of_tolerance=true&amp;page=1"' in html
    assert 'href="/reports?out_of_tolerance=true&amp;page=3"' in html
    assert "There is nothing on page 9." in client.get("/reports?page=9").text


def test_no_report_yet(client, reports):
    assert "There is no report yet." in client.get("/reports").text


@pytest.mark.parametrize(
    "query, message",
    [
        ("type=other", "Type is not valid."),
        ("page=0", "Page is not valid."),
        ("text=" + "x" * 201, "Text is too long (maximum 200 characters)."),
        ("text=a%00b", "Text is not valid."),
        ("out_of_tolerance=maybe", "Out of tolerance is not valid."),
    ],
)
def test_invalid_filters(client, reports, query, message):
    page = client.get(f"/reports?{query}")
    assert page.status_code == 422
    assert message in page.text
    assert "Correct the filter, or clear the filters." in page.text


def test_mongodb_unavailable(client, pool):
    with MongoClient("mongodb://localhost:1", serverSelectionTimeoutMS=200) as unreachable:
        state = client.app.state
        original, state.mongo = state.mongo, unreachable
        try:
            page = client.get("/reports", params={"text": "noise"})
        finally:
            state.mongo = original
    assert page.status_code == 503
    assert "The reports cannot be loaded, because MongoDB is not available." in page.text
    assert "The other pages still work." in page.text
    assert "No report matches" not in page.text
    assert 'value="noise"' in page.text


def test_unavailable_is_a_business_error(pool):
    with MongoClient("mongodb://localhost:1", serverSelectionTimeoutMS=200) as unreachable:
        with pytest.raises(BusinessError) as refusal:
            browse.search_reports(pool, unreachable.maintenance_test.reports, {})
    assert refusal.value.code == "reports_unavailable"
