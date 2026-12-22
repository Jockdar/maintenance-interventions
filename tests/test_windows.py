"""The two window functions: Q5 (time in each status) and Q6 (running stock)."""

from datetime import timedelta
from uuid import uuid4

import pytest

from app.services import browse, stock
from app.templating import duration
from tests import helpers


def set_event_ages(conn, intervention_id, hours):
    """The events, oldest first, happened this many hours ago."""
    # One statement, so that now() is the same for every event.
    conn.execute(
        """
        UPDATE status_event ev
        SET created_at = now() - make_interval(hours => (%(hours)s::int[])[numbered.position])
        FROM (
            SELECT id, row_number() OVER (ORDER BY id)::int AS position
            FROM status_event WHERE intervention_id = %(id)s
        ) AS numbered
        WHERE ev.id = numbered.id
        """,
        {"hours": hours, "id": intervention_id},
    )


def test_q5_current_status_counts_until_now(pool, seeded_db):
    intervention_id = helpers.intervention_in(pool, "in_progress")
    set_event_ages(seeded_db, intervention_id, [50, 48, 5])
    history = browse.get_intervention(pool, intervention_id)["history"]
    assert [e["to_status"] for e in history] == ["open", "assigned", "in_progress"]
    spent = [e["duration"] for e in history]
    assert spent[:2] == [timedelta(hours=2), timedelta(hours=43)]
    assert timedelta(hours=5) <= spent[2] < timedelta(hours=5, minutes=1)


@pytest.mark.parametrize("final", ["closed", "cancelled"])
def test_q5_final_status_has_no_duration(pool, seeded_db, reports, final):
    intervention_id = helpers.intervention_in(pool, "in_progress")
    if final == "closed":
        helpers.close(pool, reports, intervention_id)
    else:
        helpers.cancel(pool, intervention_id)
    set_event_ages(seeded_db, intervention_id, [9, 8, 6, 1])
    history = browse.get_intervention(pool, intervention_id)["history"]
    assert [e["duration"] for e in history] == [
        timedelta(hours=1), timedelta(hours=2), timedelta(hours=5), None,
    ]


def test_q5_on_the_page(client, seeded_db):
    pool = client.app.state.pool
    page = client.get(f"/interventions/{helpers.CLOSED_ID}").text
    assert "<td>2 h 0 min</td>" in page
    assert "<td>22 h 0 min</td>" in page
    assert "until now" not in page
    intervention_id = helpers.intervention_in(pool, "assigned")
    set_event_ages(seeded_db, intervention_id, [100, 26])
    page = client.get(f"/interventions/{intervention_id}").text
    assert "<td>3 days 2 h</td>" in page
    assert "<td>1 day 2 h until now</td>" in page


@pytest.mark.parametrize(
    "seconds, text",
    [(0, "Less than 1 min"), (59, "Less than 1 min"), (60, "1 min"), (3600, "1 h 0 min"),
     (86399, "23 h 59 min"), (86400, "1 day 0 h"), (200000, "2 days 7 h")],
)
def test_duration_text(seconds, text):
    assert duration(timedelta(seconds=seconds)) == text


# Q6 -------------------------------------------------------------------------------


def ids(pool, reference="SEAL-40"):
    site = helpers.fetch_one(pool, "SELECT id FROM site WHERE code = 'FES'")["id"]
    return {"site_id": site, "part_id": helpers.part_id(pool, reference)}


def receive(pool, quantity):
    stock.receive(
        pool, operation_key=uuid4(), quantity=quantity, author_id=helpers.user_id(pool), **ids(pool)
    )


def test_q6_running_quantities(pool, reports):
    first = helpers.intervention_in(pool, "in_progress")
    helpers.reserve(pool, first, ("SEAL-40", 2))
    receive(pool, 4)
    other = helpers.intervention_in(pool, "assigned")
    helpers.reserve(pool, other, ("SEAL-40", 3))
    helpers.close(pool, reports, first)
    helpers.cancel(pool, other)
    rows = stock.part_movements(pool, **ids(pool))["rows"]
    names = ("kind", "physical_delta", "reserved_delta", "physical", "reserved")
    assert [tuple(row[name] for name in names) for row in reversed(rows)] == [
        ("receipt", 5, 0, 5, 0),
        ("reserve", 0, 2, 5, 2),
        ("receipt", 4, 0, 9, 2),
        ("reserve", 0, 3, 9, 5),
        ("consume", -2, -2, 7, 3),
        ("release", 0, -3, 7, 0),
    ]
    assert (rows[0]["physical"], rows[0]["reserved"]) == helpers.quantities(pool, "SEAL-40")
    assert rows[0]["intervention_id"] == other
    assert [r["created_at"] for r in rows] == sorted((r["created_at"] for r in rows), reverse=True)


def test_q6_totals_are_right_on_every_page(client):
    pool = client.app.state.pool
    for _ in range(24):
        receive(pool, 1)
    first, second = (stock.part_movements(pool, **ids(pool), page=page) for page in (1, 2))
    totals = [row["physical"] for row in first["rows"] + second["rows"]]
    assert totals == list(range(29, 4, -1))
    assert (first["has_next"], second["has_next"]) == (True, False)
    page = client.get("/stock/movements", params={**ids(pool), "page": 2}).text
    assert "Movements of Mechanical seal 40 mm" in page
    assert page.count("<td>Receipt</td>") == 5
    assert "+5" in page


def test_movements_page_from_the_stock_page(client):
    pool = client.app.state.pool
    place = ids(pool)
    address = f"/stock/movements?site_id={place['site_id']}&amp;part_id={place['part_id']}"
    assert address in client.get(f"/stock?site_id={place['site_id']}").text.replace("&part", "&amp;part")
    page = client.get("/stock/movements", params=ids(pool, "BRG-6204")).text
    assert 'href="/interventions/10000000-0000-4000-8000-000000000003"' in page
    assert client.get("/stock/movements?site_id=1&part_id=999").status_code == 404
    assert client.get("/stock/movements?site_id=x&part_id=1").status_code == 404
