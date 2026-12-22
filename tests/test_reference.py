"""The Reference data page, and Q4."""

import re

import pytest

from app.services import reference
from app.services.errors import BusinessError
from tests import helpers
from tests.test_stock import refusal_of, run_together


@pytest.fixture
def web_pool(client):
    return client.app.state.pool


NEW = {
    "sites": {"code": "TNG", "name": "Tangier plant"},
    "equipment": {"code": "FAN-01", "name": "Roof fan", "category": "fan"},
    "technicians": {"employee_code": "T-100", "full_name": "Sara Amrani", "is_active": "on"},
    "parts": {"reference": "FAN-BLADE", "name": "Fan blade"},
}
CHANGED = {
    "sites": {"name": "Tangier port"},
    "equipment": {"name": "Wall fan", "category": "ventilation"},
    "technicians": {"full_name": "Sara El Amrani"},  # box not ticked: inactive
    "parts": {"name": "Large fan blade"},
}


def site_id(pool, code):
    return helpers.fetch_one(pool, "SELECT id FROM site WHERE code = %s", (code,))["id"]


def new_data(pool, kind):
    extra = {"site_id": site_id(pool, "FES")} if kind == "equipment" else {}
    return {**NEW[kind], **extra}


def rows(html):
    table = html.split('id="records"', 1)[1].split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    return [
        [re.sub(r"<[^>]+>", "", cell).strip() for cell in re.findall(r"<td.*?</td>", row, re.S)]
        for row in table.split("<tr>")[1:]
    ]


@pytest.mark.parametrize("kind", NEW)
def test_create_then_edit(client, web_pool, kind):
    code = list(NEW[kind].values())[0]
    before = rows(client.get(f"/reference/{kind}").text)
    assert f'href="/reference/{kind}/new"' in client.get(f"/reference/{kind}").text
    assert "It cannot be changed after the creation." in client.get(f"/reference/{kind}/new").text

    page = client.post(f"/reference/{kind}/new", data=new_data(web_pool, kind))
    assert "Created." in page.text
    after = rows(page.text)
    assert len(after) == len(before) + 1
    [row] = [row for row in after if code in row]
    assert [value for value in NEW[kind].values() if value != "on" and value not in row] == []

    record = next(r for r in reference.list_records(web_pool, kind) if code in r.values())
    address = f"/reference/{kind}/{record['id']}"
    form = client.get(address).text
    code_field = list(NEW[kind])[0]
    assert f"<strong>{code}</strong>" in form
    assert f'name="{code_field}"' not in form and 'name="site_id"' not in form

    # Even if the code or the site is sent, it is never changed.
    forced = {**CHANGED[kind], code_field: "HACKED", "site_id": site_id(web_pool, "CAS")}
    page = client.post(address, data=forced)
    assert "Changes saved." in page.text
    [row] = [row for row in rows(page.text) if code in row]
    assert [value for value in CHANGED[kind].values() if value not in row] == []
    if kind == "equipment":
        assert row[0] == "Fes plant"
    assert "HACKED" not in page.text
    assert "delete" not in page.text.lower()


@pytest.mark.parametrize("kind", NEW)
def test_duplicate_code(client, web_pool, kind):
    data = new_data(web_pool, kind)
    client.post(f"/reference/{kind}/new", data=data)
    before = reference.list_records(web_pool, kind)
    page = client.post(f"/reference/{kind}/new", data={**data, **CHANGED[kind]})
    assert page.status_code == 409
    code = list(NEW[kind].values())[0]
    place = " at Fes plant" if kind == "equipment" else ""
    assert f" {code} already exists{place}. Nothing was created." in page.text
    assert "Choose another code, or go back to the list" in page.text
    assert f'value="{code}"' in page.text  # what the user typed is kept
    assert reference.list_records(web_pool, kind) == before


def test_same_equipment_code_at_two_sites(client, web_pool):
    for code in ("FES", "CAS"):
        data = {**NEW["equipment"], "site_id": site_id(web_pool, code)}
        assert "Created." in client.post("/reference/equipment/new", data=data).text


def test_two_users_create_the_same_code_together(pool):
    for n in range(10):
        data = {"code": f"S-{n}", "name": "Site"}
        results = run_together(*[lambda: reference.create(pool, "sites", data)] * 2)
        assert [r.code for r in results if isinstance(r, BusinessError)] == ["duplicate_code"]


@pytest.mark.parametrize(
    "kind, changes, message",
    [
        ("sites", {"code": " "}, "Code is required."),
        ("sites", {"code": "x" * 51}, "Code is too long (maximum 50 characters)."),
        ("parts", {"reference": "A\tB"}, "Part reference is not valid."),
        ("parts", {"name": ""}, "Name is required."),
        ("technicians", {"full_name": ""}, "Full name is required."),
        ("equipment", {"category": ""}, "Category is required."),
        ("equipment", {"site_id": ""}, "Site is required."),
        ("equipment", {"site_id": "999"}, "This site does not exist. Nothing was created."),
    ],
)
def test_invalid_forms(client, web_pool, kind, changes, message):
    before = reference.list_records(web_pool, kind)
    page = client.post(f"/reference/{kind}/new", data={**new_data(web_pool, kind), **changes})
    assert page.status_code in (409, 422)
    assert message in page.text
    assert "submit again." in page.text
    assert reference.list_records(web_pool, kind) == before


def test_invalid_change_keeps_the_record(client, web_pool):
    record = reference.list_records(web_pool, "parts")[0]
    page = client.post(f"/reference/parts/{record['id']}", data={"name": " "})
    assert "Name is required." in page.text
    assert f"<strong>{record['reference']}</strong>" in page.text
    assert reference.list_records(web_pool, "parts")[0] == record


def test_unknown_records_and_kinds(client):
    for address in ("/reference/users", "/reference/sites/999", "/reference/sites/x"):
        assert client.get(address).status_code == 404
    page = client.post("/reference/sites/999", data={"name": "x"})
    assert page.status_code == 404
    assert "This record does not exist. Nothing was changed." in page.text


def test_inactive_technician_cannot_be_assigned(client, web_pool):
    technician = helpers.technician_id(web_pool)
    working = helpers.intervention_in(web_pool, "in_progress")
    page = client.post(f"/reference/technicians/{technician}", data={"full_name": "Karim Idrissi"})
    assert ["T-001", "Karim Idrissi", "Inactive"] in [row[:3] for row in rows(page.text)]
    waiting = helpers.intervention_in(web_pool, "open")
    assert "Karim Idrissi" not in client.get(f"/interventions/{waiting}").text
    assert refusal_of(helpers.assign, web_pool, waiting).code == "technician_inactive"
    assert "Karim Idrissi" in client.get(f"/interventions/{working}").text


def test_created_records_are_used_by_the_other_pages(client, web_pool):
    client.post("/reference/sites/new", data=NEW["sites"])
    tangier = site_id(web_pool, "TNG")
    client.post("/reference/equipment/new", data={**NEW["equipment"], "site_id": tangier})
    client.post("/reference/parts/new", data=NEW["parts"])
    assert "Tangier plant" in client.get("/interventions/new").text
    page = client.get(f"/stock?site_id={tangier}").text
    assert "Fan blade" in page  # a part without a stock row counts as zero


# Q4 -------------------------------------------------------------------------------


def test_q4_top_equipment(client, web_pool, seeded_db):
    seeded_db.execute("UPDATE intervention SET created_at = now() - interval '200 days'")
    for code, ages in {"PUMP-01": [1, 2, 40], "CONV-01": [3, 4], "COMP-01": [400]}.items():
        for age in ages:
            new_id = helpers.create(
                web_pool, equipment_id=helpers.equipment_id(web_pool, "FES", code)
            ).intervention_id
            seeded_db.execute(
                "UPDATE intervention SET created_at = now() - make_interval(days => %s) "
                "WHERE id = %s", (age, new_id),
            )

    def top(days):
        found = reference.top_equipment(web_pool, days)
        return [(r["site_name"], r["code"], r["interventions"]) for r in found]

    assert top(30) == [("Fes plant", "PUMP-01", 2), ("Fes plant", "CONV-01", 2)]
    assert top(90) == [("Fes plant", "PUMP-01", 3), ("Fes plant", "CONV-01", 2)]
    assert len(top(365)) == 4  # with the demo data, but not the one of 400 days ago
    assert ("Fes plant", "COMP-01", 1) not in top(365)

    page = client.get("/reference/equipment?days=30").text
    assert 'href="?days=30#top" aria-current="true"' in page
    assert "PUMP-01: Main pump</td><td>Fes plant</td><td class=\"text-end\">2<" in page
    assert client.get("/reference/equipment?days=abc").status_code == 200
    seeded_db.execute("UPDATE intervention SET created_at = now() - interval '9 years'")
    assert "No intervention was created in this period." in client.get("/reference/equipment").text
