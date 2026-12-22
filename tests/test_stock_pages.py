"""The Stock page and the Parts part of the intervention page, through HTTP."""

import re
from uuid import uuid4

import pytest

from tests import helpers


@pytest.fixture
def web_pool(client):
    return client.app.state.pool


@pytest.fixture(autouse=True)
def movement_invariant(web_pool):
    """After each test, every stock row must be the sum of its movements."""
    yield
    assert helpers.stock_differences(web_pool) == []


def stock_rows(html):
    """{"BRG-6204": (physical, reserved, available, interventions)} as displayed."""
    rows = {}
    for row in html.split("<tbody>", 1)[1].split("<tr>")[1:]:
        reference = re.search(r'text-secondary">([^<]+)</div>', row).group(1)
        rows[reference] = tuple(map(int, re.findall(r'<td class="text-end[^"]*">(\d+)</td>', row)))
    return rows


def hidden(html, name):
    return re.search(rf'name="{name}" value="([^"]*)"', html).group(1)


def reserve(client, pool, intervention_id, *lines, key=None):
    return client.post(
        f"/interventions/{intervention_id}/reserve",
        data={
            "reservation_id": key or str(uuid4()),
            "part_id": [str(helpers.part_id(pool, ref)) if ref else "" for ref, _ in lines],
            "quantity": [str(quantity) for _, quantity in lines],
        },
    )


def test_stock_page_per_site(client, web_pool):
    page = client.get("/stock")
    assert re.search(r'href="/stock" aria-current="page">Stock<', page.text)
    assert stock_rows(page.text)["SEAL-40"] == (1, 0, 1, 0)  # Casablanca is first
    fes = helpers.fetch_one(web_pool, "SELECT id FROM site WHERE code = 'FES'")["id"]
    assert stock_rows(client.get(f"/stock?site_id={fes}").text)["SEAL-40"] == (5, 0, 5, 0)
    assert client.get("/stock?site_id=999").status_code == 404


def test_receive_then_adjust_from_the_stock_page(client, web_pool):
    receive_link, adjust_link = re.findall(
        r'href="(/stock/(?:receive|adjust)\?[^"]+)"', client.get("/stock").text
    )[:2]
    for link, quantity, done, expected in [
        (receive_link, 5, "Parts received.", 9),
        (adjust_link, -2, "Stock adjusted.", 7),
    ]:
        link = link.replace("&amp;", "&")
        form = client.get(link).text
        data = {n: hidden(form, n) for n in ("operation_key", "site_id", "part_id")}
        data["quantity"] = quantity
        page = client.post(link.split("?")[0], data=data)
        assert done in page.text
        assert stock_rows(page.text)["BELT-A50"] == (expected, 0, expected, 0)
        page = client.post(link.split("?")[0], data=data)
        assert "Already" in page.text
        assert stock_rows(page.text)["BELT-A50"] == (expected, 0, expected, 0)


def test_refused_adjustment_keeps_the_form(client, web_pool):
    cas = helpers.fetch_one(web_pool, "SELECT id FROM site WHERE code = 'CAS'")["id"]
    form = {"site_id": cas, "part_id": helpers.part_id(web_pool, "SEAL-40"), "operation_key": uuid4()}
    page = client.post("/stock/adjust", data={**form, "quantity": "-4"})
    assert page.status_code == 409
    assert "1 in stock and 0 reserved: a change of -4 would leave -3." in page.text
    assert 'value="-4"' in page.text
    for quantity in ("", "1.5", "abc", "99999999999"):
        page = client.post("/stock/receive", data={**form, "quantity": quantity})
        assert page.status_code == 422
        assert "Nothing was changed. Correct the form" in page.text


def test_several_parts_are_reserved_in_one_form(client, web_pool):
    intervention_id = helpers.intervention_in(web_pool, "assigned")
    form = client.get(f"/interventions/{intervention_id}").text
    assert "Bearing 6204 (BRG-6204): 1 available" in form
    key = hidden(form, "reservation_id")
    lines = [("SEAL-40", 2), ("", ""), ("BELT-A50", 1)]
    page = reserve(client, web_pool, intervention_id, *lines, key=key)
    assert "Parts reserved." in page.text
    assert page.text.count(">Reserved</span>") == 2
    assert "The parts reserved for it (3) become available again." in page.text
    page = reserve(client, web_pool, intervention_id, *lines, key=key)
    assert "Already reserved" in page.text
    assert helpers.quantities(web_pool, "SEAL-40") == (5, 2)

    page = client.post(f"/interventions/{intervention_id}/cancel", data={"reason": "Not needed"})
    assert page.text.count(">Released</span>") == 2
    assert "available again" in page.text
    assert helpers.quantities(web_pool, "SEAL-40") == (5, 0)


def test_refused_reservation_lists_the_shortage_and_keeps_the_lines(client, web_pool):
    intervention_id = helpers.intervention_in(web_pool, "assigned")
    page = reserve(client, web_pool, intervention_id, ("BELT-A50", 2), ("BRG-6204", 3))
    assert page.status_code == 409
    assert "Bearing 6204 (BRG-6204): 3 requested, 1 available. No parts were reserved." in page.text
    assert "Reduce the quantities, or receive parts first" in page.text
    form = page.text.split('id="part-lines"', 1)[1].split("<noscript>", 1)[0]
    assert re.findall(r"selected>([^(]+) \(", form) == ["V-belt A50", "Bearing 6204"]
    assert re.findall(r'aria-label="Quantity" value="(\d+)"', form) == ["2", "3"]


def test_incomplete_reservation_forms(client, web_pool):
    intervention_id = helpers.intervention_in(web_pool, "assigned")
    page = reserve(client, web_pool, intervention_id, ("", ""))
    assert "Choose at least one part." in page.text
    page = reserve(client, web_pool, intervention_id, ("SEAL-40", 1), ("BELT-A50", ""))
    assert "Line 2, quantity is required." in page.text
    page = reserve(client, web_pool, intervention_id, ("", 4))
    assert "Line 1, part is required." in page.text
    page = reserve(client, web_pool, intervention_id, ("SEAL-40", "0"))
    assert "Line 1, quantity must be a whole number, maximum 1000000." in page.text
    assert helpers.quantities(web_pool, "SEAL-40") == (5, 0)


def test_the_site_of_the_form_is_ignored(client, web_pool):
    intervention_id = helpers.intervention_in(web_pool, "assigned")  # equipment in Fes
    cas = helpers.fetch_one(web_pool, "SELECT id FROM site WHERE code = 'CAS'")["id"]
    client.post(
        f"/interventions/{intervention_id}/reserve",
        data={
            "reservation_id": uuid4(), "site_id": cas,
            "part_id": helpers.part_id(web_pool, "SEAL-40"), "quantity": 1,
        },
    )
    assert helpers.quantities(web_pool, "SEAL-40", "FES") == (5, 1)
    assert helpers.quantities(web_pool, "SEAL-40", "CAS") == (1, 0)
