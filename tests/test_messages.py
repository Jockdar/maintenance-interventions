"""Every rejection says what failed, what did not change, and what to do next."""

import ast
import re
from pathlib import Path

import pytest

from app.routes import closure, interventions, reference, reports, stock
from app.schemas.import_files import FileRefused, read_records

SERVICES = Path(__file__).parent.parent / "app" / "services"

# Rejected records of an import: their page says that they changed nothing, and to
# correct the file and import it again.
IMPORT_CODES = {"duplicate_key", "unknown_site", "unknown_equipment", "created_meanwhile"}
UNCHANGED = re.compile(r"[Nn]othing was|No (other )?(parts|intervention)|are unchanged")


def rejections():
    """(code, constant parts of the message) of every BusinessError in the services."""
    for path in sorted(SERVICES.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "BusinessError":
                texts = [n.value for n in ast.walk(node.args[1])
                         if isinstance(n, ast.Constant) and isinstance(n.value, str)]
                yield path.name, node.args[0].value, "".join(texts)


def test_every_rejection_has_a_next_step():
    known = IMPORT_CODES.union(
        *(module.NEXT_STEPS for module in (closure, interventions, reference, reports, stock))
    )
    found = list(rejections())
    assert len(found) > 25
    # "..._not_found" can also be shown alone: the error page says where to go.
    missing = [(f, c) for f, c, _ in found if c not in known and not c.endswith("_not_found")]
    assert missing == []


def test_every_rejection_says_what_did_not_change():
    silent = [
        (file, code) for file, code, message in rejections()
        if not UNCHANGED.search(message)
        and file != "imports.py"  # said once by the page of the import
        and code != "closure_pending"  # its end depends on the action: see test_recovery.py
    ]
    assert silent == []


def errors_of(kind, content):
    with pytest.raises(FileRefused) as refusal:
        read_records(kind, content)
    return refusal.value.errors


def test_refused_files_are_explained_in_plain_words():
    request = (
        '<request external_ref="A"><site_code></site_code><equipment_code>P</equipment_code>'
        f"<title>{'x' * 201}</title><description/><priority>urgent</priority></request>"
    )
    found = errors_of("requests_xml", f"<requests>{request}</requests>".encode())
    assert found == [
        "Line 1: Element 'site_code': this text is empty.",
        "Line 1: Element 'title': this text has 201 characters, and the maximum is 200.",
        "Line 1: Element 'priority': 'urgent' is not accepted. "
        "Accepted values: 'low', 'medium', 'high', 'critical'.",
    ]
    assert errors_of("requests_xml", b"<other/>") == [
        "Line 1: Element 'other': the main element must be 'requests'."
    ]
    record = b'{"equipment": [{"site_code": 1, "code": "A", "name": "B", "category": "C"}]}'
    assert errors_of("equipment_json", record) == ["Record 1, site_code: this must be a text."]


def test_a_malformed_file_never_shows_the_errors_of_another_file():
    errors_of("requests_xml", b"<requests><secret/></requests>")
    errors_of("requests_xml", b"<requests><first></requests>")
    [error] = errors_of("requests_xml", b"<requests>")
    assert error.startswith("Line 1, column 11: ")


@pytest.mark.parametrize("value", ["x", "-1", "9" * 30, "\x00", "' OR 1=1 --", "<b>", "🔧"])
def test_no_address_ever_shows_a_technical_error(client, reports, value):
    names = {
        "/": ("site_id", "status", "priority", "technician_id", "date_from", "date_to", "page"),
        "/stock": ("site_id",),
        "/stock/receive": ("site_id", "part_id"),
        "/stock/movements": ("site_id", "part_id", "page"),
        "/reports": ("type", "site_code", "text", "out_of_tolerance", "page"),
        "/reference/equipment": ("days", "notice"),
    }
    for address, fields in names.items():
        for field in fields:
            page = client.get(address, params={field: value})
            assert page.status_code in (200, 404, 422), (address, field)
            for technical in ("Traceback", "psycopg", "pymongo", "pydantic", "SELECT "):
                assert technical not in page.text
