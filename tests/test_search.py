"""Q1 (filters and pagination) and Q2 (detail), tested without the web pages."""

from datetime import date

import pytest

from app.services import browse
from tests import helpers


def titles(pool, **filters):
    return [row["title"] for row in browse.search_interventions(pool, filters)["rows"]]


def test_without_filter_the_newest_comes_first(pool):
    assert titles(pool) == [
        "Motor stops at random",
        "Abnormal noise on conveyor",
        "Press safety inspection",
        "Quarterly pump inspection",
    ]


def test_each_filter_and_a_combination(pool):
    helpers.create(pool, title="New leak", priority="high")
    fes = helpers.fetch_one(pool, "SELECT id FROM site WHERE code = 'FES'")["id"]
    karim = helpers.technician_id(pool, "T-001")
    assert titles(pool, status="open") == ["New leak"]
    assert titles(pool, priority="high") == ["New leak", "Abnormal noise on conveyor"]
    assert titles(pool, technician_id=karim) == [
        "Abnormal noise on conveyor",
        "Quarterly pump inspection",
    ]
    assert titles(pool, site_id=fes) == [
        "New leak",
        "Abnormal noise on conveyor",
        "Quarterly pump inspection",
    ]
    assert titles(pool, date_from=date(2026, 11, 16), date_to=date(2026, 11, 23)) == [
        "Abnormal noise on conveyor",
        "Press safety inspection",
    ]
    assert titles(
        pool, site_id=fes, status="closed", priority="high", technician_id=karim,
        date_from=date(2026, 11, 1), date_to=date(2026, 11, 30),
    ) == ["Abnormal noise on conveyor"]
    assert titles(pool, status="open", priority="low") == []


def test_dates_are_moroccan_dates(pool, seeded_db):
    intervention_id = helpers.create(pool, title="At midnight").intervention_id
    # 23:30 UTC on July 9 is 00:30 on July 10 in Morocco.
    seeded_db.execute(
        "UPDATE intervention SET created_at = '2026-07-09 23:30+00' WHERE id = %s",
        (intervention_id,),
    )
    assert titles(pool, date_from=date(2026, 7, 10), date_to=date(2026, 7, 10)) == ["At midnight"]
    assert titles(pool, date_from=date(2026, 7, 9), date_to=date(2026, 7, 9)) == []


def test_pagination_is_stable_when_dates_are_equal(pool, seeded_db):
    seeded_db.execute(
        """
        INSERT INTO intervention (creation_key, equipment_id, title, priority, created_at)
        SELECT gen_random_uuid(), (SELECT min(id) FROM equipment), 'Batch ' || n, 'low',
               '2026-12-20 08:00+01'
        FROM generate_series(1, 45) AS n
        """
    )
    pages = [browse.search_interventions(pool, {"priority": "low"}, page) for page in (1, 2, 3)]
    assert [len(page["rows"]) for page in pages] == [20, 20, 6]  # 45 + 1 of the demo data
    assert [page["has_next"] for page in pages] == [True, True, False]
    ids = [row["id"] for page in pages for row in page["rows"]]
    assert len(set(ids)) == 46


def test_exactly_one_full_page_has_no_next_page(pool, seeded_db):
    seeded_db.execute(
        """
        INSERT INTO intervention (creation_key, equipment_id, title, priority)
        SELECT gen_random_uuid(), (SELECT min(id) FROM equipment), 'x', 'low'
        FROM generate_series(1, 20)
        """
    )
    result = browse.search_interventions(pool, {"status": "open"})
    assert (len(result["rows"]), result["has_next"]) == (20, False)


@pytest.mark.parametrize("pending", [False, True])
def test_pending_closure_is_visible_in_list_and_detail(pool, pending):
    intervention_id = helpers.intervention_in(pool, "in_progress")
    if pending:
        helpers.add_pending_closure(pool, intervention_id)
    [row] = browse.search_interventions(pool, {"status": "in_progress"})["rows"]
    assert row["closure_pending"] is pending
    detail = browse.get_intervention(pool, intervention_id)
    assert detail["closure_pending"] is pending
    assert detail["actions"] == (["resume"] if pending else ["reserve", "close", "cancel"])


def test_detail_joins_equipment_site_and_technician(pool):
    detail = browse.get_intervention(pool, helpers.CLOSED_ID)
    intervention = detail["intervention"]
    assert intervention["equipment_name"] == "Main pump"
    assert intervention["site_name"] == "Fes plant"
    assert intervention["technician_name"] == "Karim Idrissi"
    assert intervention["closure_status"] == "completed"
    assert [event["to_status"] for event in detail["history"]] == [
        "open", "assigned", "in_progress", "closed",
    ]
    assert detail["actions"] == []


def test_status_counts_respect_the_other_filters(pool):
    helpers.create(pool, priority="high")
    helpers.intervention_in(pool, "assigned")
    fes = helpers.fetch_one(pool, "SELECT id FROM site WHERE code = 'FES'")["id"]

    def counts(**filters):
        return browse.count_by_status(pool, filters)

    assert counts() == {"open": 1, "assigned": 1, "closed": 4}
    assert counts(site_id=fes) == {"open": 1, "assigned": 1, "closed": 2}
    assert counts(site_id=fes, priority="high") == {"open": 1, "closed": 1}
    assert counts(date_to=date(2026, 11, 30)) == {"closed": 3}
    # The selected tab does not change the counts of the other tabs.
    assert counts(status="open") == counts()
    for status, total in counts().items():
        assert len(titles(pool, status=status)) == total
