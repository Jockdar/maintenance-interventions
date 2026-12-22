"""The Imports page through HTTP."""

import re

import pytest

from tests import helpers
from tests.test_imports import SAMPLES


def upload(client, filename, content=None):
    content = (SAMPLES / filename).read_bytes() if content is None else content
    return client.post("/imports", files={"file": (filename, content)})


def counters(html):
    """{"Inserted": 3, ...} as displayed on the page of a run."""
    found = re.findall(r"<dt[^>]*>(\w+)</dt>\s*<dd[^>]*>(\d+)</dd>", html)
    return {name: int(value) for name, value in found}


def lines(html):
    """[(key, outcome, reason), ...] as displayed on the page of a run."""
    return re.findall(
        r'<td class="text-break">([^<]*)</td>\s*<td><span[^>]*>(\w+)</span></td>\s*<td>([^<]*)</td>',
        html,
    )


def test_run_page_shows_counters_and_every_record(client):
    page = upload(client, "requests_unknown_equipment.xml")
    assert re.fullmatch(r"/imports/\d+", page.url.path)  # redirected after the upload
    assert counters(page.text) == {"Inserted": 2, "Updated": 0, "Skipped": 0, "Rejected": 1}
    assert lines(page.text) == [
        ("REQ-2026-001", "Inserted", "New intervention, open"),
        ("REQ-2026-004", "Rejected", "Unknown equipment PUMP-99 at site CAS."),
        ("REQ-2026-003", "Inserted", "New intervention, open"),
    ]
    assert "1 of 3 records was rejected" in page.text


def test_refused_file_is_shown_with_its_errors(client):
    page = upload(client, "requests_contract_violation.xml")
    assert page.status_code == 200
    assert "File refused. Nothing was imported." in page.text
    assert "Line 15: Element &#39;priority&#39;" in page.text
    assert counters(page.text) == {}
    listing = client.get("/imports").text
    assert "requests_contract_violation.xml" in listing
    assert "File refused" in listing


@pytest.mark.parametrize("files", [None, {"file": ("notes.txt", b"hello")}, {"file": ("", b"")}])
def test_missing_or_unknown_file_type(client, files):
    page = client.post("/imports", files=files)
    assert page.status_code == 422
    assert "Choose a .json or .xml file, then import again." in page.text
    assert "No file was imported yet." in page.text


def test_file_name_is_cleaned_and_escaped(client):
    page = upload(client, "C:\\folder\\<b>x</b>.xml", (SAMPLES / "requests_valid.xml").read_bytes())
    assert "C:" not in page.text
    assert "<b>x" not in page.text


def test_author_is_the_current_user(client):
    salma = helpers.user_id(client.app.state.pool, "s.alaoui")
    client.post("/current-user", data={"user_id": salma})
    assert "imported by Salma Alaoui" in upload(client, "requests_valid.xml").text


def test_unknown_run_and_sidebar(client):
    assert client.get("/imports/999").status_code == 404
    assert client.get("/imports/abc").status_code == 404
    page = client.get("/imports").text
    assert re.search(r'href="/imports" aria-current="page">Imports<', page)
