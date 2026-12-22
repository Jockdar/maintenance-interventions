"""The list, detail and creation pages of interventions, and the current user selector."""

import re
from uuid import uuid4

import pytest

from tests import helpers


@pytest.fixture
def web_pool(client):
    return client.app.state.pool


def form_actions(html):
    """Actions of the intervention forms present in the page."""
    return re.findall(r'action="/interventions/[^/"]+/(\w+)"', html)


def tab_counts(html):
    """{"All": 4, "Open": 0, ...} as displayed in the tabs of the list."""
    found = re.findall(r'>([A-Z][a-z ]+) <span class="text-secondary">(\d+)</span></a>', html)
    return {text: int(count) for text, count in found}


def progress(html):
    """[("Open", "done"), ...] as displayed in the progress bar of an intervention."""
    steps = html.split('<ol class="steps', 1)[1].split("</ol>", 1)[0]
    return [(text, state) for state, text in re.findall(r'<li class="(\w+)"[^>]*>\s*([\w ]+?)\n', steps)]


def next_step_panel(html):
    return html.split('<section id="next-step"', 1)[1].split("</section>", 1)[0]


def new_form(pool, **changes):
    return {
        "creation_key": str(uuid4()),
        "equipment_id": str(helpers.equipment_id(pool)),
        "title": "Leak near the pump",
        "description": "Small leak",
        "priority": "high",
        "reason": "Intervention created",
        **changes,
    }


def test_create_then_find_assign_start_and_cancel(client, web_pool):
    page = client.get("/interventions/new")
    key = re.search(r'name="creation_key" value="([^"]+)"', page.text).group(1)
    created = client.post(
        "/interventions", data=new_form(web_pool, creation_key=key), follow_redirects=False
    )
    assert created.status_code == 303
    url = created.headers["location"].split("?")[0]

    found = client.get("/", params={"status": "open", "priority": "high", "site_id": ""})
    assert "Leak near the pump" in found.text
    assert f'href="{url}"' in found.text

    assert form_actions(client.get(url).text) == ["assign", "cancel"]
    technician = helpers.technician_id(web_pool)
    page = client.post(f"{url}/assign", data={"technician_id": technician, "reason": "Free today"})
    assert "Technician assigned." in page.text
    assert form_actions(page.text) == ["start", "reserve", "cancel"]
    page = client.post(f"{url}/start", data={"reason": "On site"})
    assert "Work started." in page.text
    assert form_actions(page.text) == ["reserve", "cancel"]
    page = client.post(f"{url}/cancel", data={"reason": "Pump replaced"})
    assert "Intervention cancelled." in page.text
    assert form_actions(page.text) == []
    for reason in ("Intervention created", "Free today", "On site", "Pump replaced"):
        assert reason in page.text

    page = client.post(f"{url}/cancel", data={"reason": "Second tab"})
    assert page.status_code == 200
    assert "Already cancelled" in page.text
    assert "Second tab" not in page.text


def test_submitting_the_creation_form_twice(client, web_pool):
    form = new_form(web_pool)
    first = client.post("/interventions", data=form)
    second = client.post("/interventions", data=form)
    assert "Already created" in second.text
    assert first.url.path == second.url.path


def test_refused_creation_keeps_what_the_user_typed(client, web_pool):
    form = new_form(web_pool, title="  ", description="Typed <b>text</b>", priority="critical")
    page = client.post("/interventions", data=form)
    assert page.status_code == 422
    assert "Title is required." in page.text
    assert "Typed &lt;b&gt;text&lt;/b&gt;" in page.text
    assert '<option value="critical" selected>' in page.text
    assert form["creation_key"] in page.text


def test_cancelling_needs_a_typed_reason(client, web_pool):
    intervention_id = helpers.intervention_in(web_pool, "open")
    page = client.get(f"/interventions/{intervention_id}")
    assert re.search(r'id="cancel_reason"[^>]*value=""', page.text)
    page = client.post(f"/interventions/{intervention_id}/cancel", data={"reason": " "})
    assert page.status_code == 422
    assert "Reason is required." in page.text


def test_server_refuses_hidden_actions(client, web_pool):
    """The buttons are hidden, but the requests are sent anyway."""
    pending = helpers.intervention_in(web_pool, "in_progress")
    helpers.add_pending_closure(web_pool, pending)
    page = client.get(f"/interventions/{pending}")
    assert "Closure pending" in page.text
    assert form_actions(page.text) == ["resume"]
    page = client.post(f"/interventions/{pending}/cancel", data={"reason": "x"})
    assert page.status_code == 409
    assert "closure of this intervention is pending, so it cannot be cancelled" in page.text
    line = {"part_id": helpers.part_id(web_pool, "BRG-6204"), "quantity": 1}
    page = client.post(f"/interventions/{pending}/reserve", data={"reservation_id": uuid4(), **line})
    assert page.status_code == 409
    assert "parts cannot be reserved. No parts were reserved." in page.text


def test_refused_assignment_keeps_the_reason(client, web_pool):
    intervention_id = helpers.intervention_in(web_pool, "open")
    page = client.post(
        f"/interventions/{intervention_id}/assign",
        data={"technician_id": helpers.technician_id(web_pool, "T-004"), "reason": "Night shift"},
    )
    assert page.status_code == 409
    assert "Hassan Lahlou is not active" in page.text
    assert 'value="Night shift"' in page.text


def test_current_user_is_kept_and_becomes_the_author(client, web_pool):
    salma = helpers.user_id(web_pool, "s.alaoui")
    page = client.post("/current-user", data={"user_id": salma, "next": "/interventions/new"})
    assert page.url.path == "/interventions/new"
    assert f'<option value="{salma}" selected>Salma Alaoui</option>' in page.text
    page = client.post("/interventions", data=new_form(web_pool))
    assert "<td>Salma Alaoui</td>" in page.text


@pytest.mark.parametrize("target", ["https://example.com", "//example.com", "/\\example.com"])
def test_user_selector_never_leaves_the_application(client, target):
    response = client.post(
        "/current-user", data={"user_id": "1", "next": target}, follow_redirects=False
    )
    assert response.headers["location"] == "/"


@pytest.mark.parametrize(
    "path", ["/unknown", "/interventions/not-an-id", f"/interventions/{uuid4()}"]
)
def test_unknown_pages_have_a_simple_message(client, path):
    page = client.get(path)
    assert page.status_code == 404
    assert "does not exist" in page.text
    assert "Current user" in page.text


def test_invalid_input_never_shows_a_technical_error(client, web_pool):
    page = client.get("/", params={"status": "wrong", "date_from": "2026-99-99"})
    assert page.status_code == 422
    assert "Status is not valid." in page.text
    assert "Start date is not valid." in page.text
    for changes in ({"title": "a\x00b"}, {"equipment_id": "9" * 30}, {"creation_key": "x"}):
        page = client.post("/interventions", data=new_form(web_pool, **changes))
        assert page.status_code == 422
        assert "is not valid." in page.text


def test_sidebar_shows_only_existing_pages(client, web_pool):
    for path in ("/", "/interventions/new", f"/interventions/{helpers.CLOSED_ID}"):
        page = client.get(path).text
        sidebar = page.split('<nav aria-label="Main menu">', 1)[1].split("</nav>", 1)[0]
        links = re.findall(r'href="([^"]+)"', sidebar)
        assert links == ["/", "/reports", "/stock", "/imports", "/reference/sites"]
        assert all(client.get(link).status_code == 200 for link in links)
        assert 'aria-current="page"' in sidebar


def test_current_user_changes_without_reloading_the_page(client, web_pool):
    salma = helpers.user_id(web_pool, "s.alaoui")
    htmx = {"HX-Request": "true"}
    response = client.post("/current-user", data={"user_id": salma}, headers=htmx)
    assert (response.status_code, response.text) == (204, "")
    page = client.get("/").text
    assert f'<option value="{salma}" selected>Salma Alaoui</option>' in page
    assert re.search(r"<noscript><button[^>]*>Change</button></noscript>", page)

    response = client.post("/current-user", data={"user_id": "999"}, headers=htmx)
    assert response.status_code == 400
    assert f'<option value="{salma}" selected>' in client.get("/").text


def test_tabs_show_counts_and_keep_the_other_filters(client, web_pool):
    helpers.create(web_pool, priority="high")
    assert tab_counts(client.get("/").text) == {
        "All": 5, "Open": 1, "Assigned": 0, "In progress": 0, "Closed": 4, "Cancelled": 0,
    }
    page = client.get("/", params={"priority": "high", "status": "closed"}).text
    assert tab_counts(page) == {
        "All": 2, "Open": 1, "Assigned": 0, "In progress": 0, "Closed": 1, "Cancelled": 0,
    }
    assert 'href="/?priority=high&amp;status=open"' in page
    assert 'href="/?priority=high"' in page
    # Changing another filter keeps the selected tab.
    assert '<input type="hidden" name="status" value="closed">' in page


def test_list_offers_only_next_steps_that_work(client, web_pool):
    expected = {"open": "Assign", "assigned": "Start", "in_progress": "Close", "cancelled": None}
    for status, step in expected.items():
        intervention_id = helpers.intervention_in(web_pool, status)
        page = client.get("/", params={"status": status}).text
        links = re.findall(rf'href="/interventions/{intervention_id}#next-step">(\w+)<', page)
        assert links == ([step] if step else [])
    assert "#next-step" not in client.get("/", params={"status": "closed"}).text


def test_empty_list_says_what_to_do(client, web_pool, seeded_db):
    page = client.get("/", params={"status": "open"}).text
    assert "No intervention matches these filters." in page
    assert "clear the filters" in page
    page = client.get("/", params={"page": "9"}).text
    assert "There is nothing on page 9." in page
    assert "Go to the first page" in page
    seeded_db.execute("TRUNCATE intervention CASCADE")
    assert "Create the first intervention" in client.get("/").text


@pytest.mark.parametrize(
    "status, states",
    [
        ("open", ["current", "todo", "todo", "todo"]),
        ("assigned", ["done", "current", "todo", "todo"]),
        ("in_progress", ["done", "done", "current", "todo"]),
        ("closed", ["done", "done", "done", "done"]),
    ],
)
def test_progress_bar(client, web_pool, status, states):
    page = client.get(f"/interventions/{helpers.intervention_in(web_pool, status)}").text
    assert progress(page) == list(zip(["Open", "Assigned", "In progress", "Closed"], states))


@pytest.mark.parametrize(
    "stopped_in, states",
    [
        ("open", ["stopped", "todo", "todo", "todo"]),
        ("assigned", ["done", "stopped", "todo", "todo"]),
        ("in_progress", ["done", "done", "stopped", "todo"]),
    ],
)
def test_cancelled_intervention_shows_where_it_stopped(client, web_pool, stopped_in, states):
    intervention_id = helpers.intervention_in(web_pool, stopped_in)
    helpers.cancel(web_pool, intervention_id)
    page = client.get(f"/interventions/{intervention_id}").text
    assert [state for _, state in progress(page)] == states
    assert page.count("Cancelled here") == 1


def test_next_step_panel_has_at_most_one_button(client, web_pool):
    expected = {"open": 1, "assigned": 1, "in_progress": 1, "closed": 0, "cancelled": 0}
    for status, buttons in expected.items():
        page = client.get(f"/interventions/{helpers.intervention_in(web_pool, status)}").text
        panel = next_step_panel(page)
        assert len(re.findall(r"<button|<a ", panel)) == panel.count("btn-primary") == buttons
        assert "/cancel" not in panel
        assert "disabled" not in page
        assert "delete" not in page.lower()


def test_creation_form_groups_equipment_and_hides_the_reason(client, web_pool):
    page = client.get("/interventions/new").text
    groups = dict(re.findall(r'<optgroup label="([^"]+)">(.*?)</optgroup>', page, re.S))
    assert set(groups) == {"Fes plant", "Casablanca plant"}
    assert re.findall(r">(\S+): ", groups["Fes plant"]) == ["COMP-01", "CONV-01", "PUMP-01"]
    assert '<details class="mb-4" >' in page  # closed
    assert 'name="reason" class="form-control" maxlength="200" value="Intervention created"' in page
    assert len(re.findall(r'<label for="\w+" class="form-label required">', page)) == 4

    # An empty reason is refused, and the section opens to show it.
    page = client.post("/interventions", data=new_form(web_pool, reason="")).text
    assert "Reason is required." in page
    assert "Nothing was saved. Correct the form" in page
    assert '<details class="mb-4" open>' in page


def test_dates_are_displayed_day_first(client):
    page = client.get(f"/interventions/{helpers.CLOSED_ID}").text
    assert "10/11/2026 11:00" in page  # closed at 11:00 UTC, Morocco is on UTC+0
    assert "2026-11-10" not in page


def test_messages_say_what_to_do_next(client, web_pool):
    intervention_id = helpers.intervention_in(web_pool, "open")
    page = client.post(f"/interventions/{intervention_id}/start", data={"reason": "x"})
    assert "This intervention is open, so it cannot be started." in page.text
    assert "then use an action shown on this page." in page.text
    page = client.get("/unknown").text
    assert "Go to the interventions" in page
