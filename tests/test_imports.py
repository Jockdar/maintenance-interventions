"""Import rules, tested on the services, without the web pages."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import psycopg
import pytest

from app.repositories import sql_interventions
from app.schemas.import_files import MAX_FILE_SIZE
from app.services import imports
from app.services.errors import BusinessError
from tests import helpers
from tests.test_lifecycle import wait_for_blocked_sessions

SAMPLES = Path(__file__).parent.parent / "samples" / "imports"
TABLES = ["equipment", "intervention", "status_event", "import_run", "import_line"]


def run_import(pool, content, filename):
    kind = "equipment_json" if filename.endswith(".json") else "requests_xml"
    run_id = imports.import_file(
        pool, kind=kind, filename=filename, content=content, author_id=helpers.user_id(pool)
    )
    return imports.get_run(pool, run_id)


def import_sample(pool, filename):
    return run_import(pool, (SAMPLES / filename).read_bytes(), filename)


def outcomes(result):
    return [(line["record_key"], line["outcome"]) for line in result["lines"]]


def counters(result):
    return tuple(result["run"][name] for name in ("inserted", "updated", "skipped", "rejected"))


def content_of(pool, tables=TABLES):
    with pool.connection() as conn:
        return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in tables}


def imported(pool, external_ref):
    return helpers.fetch_one(
        pool, "SELECT * FROM intervention WHERE external_ref = %s", (external_ref,)
    )


def request_xml(*refs, title="Leak"):
    requests = "".join(
        f"""<request external_ref="{ref}"><site_code>FES</site_code>
        <equipment_code>PUMP-01</equipment_code><title>{title}</title>
        <description></description><priority>low</priority></request>"""
        for ref in refs
    )
    return f"<requests>{requests}</requests>".encode()


# Equipment catalog (JSON) ----------------------------------------------------


def test_equipment_inserted_then_skipped_then_updated(pool):
    first = import_sample(pool, "equipment_valid.json")
    assert outcomes(first) == [
        ("FES / PUMP-01", "skipped"),  # already in the demo data
        ("FES / FAN-01", "inserted"),
        ("CAS / CRANE-01", "inserted"),
    ]
    before = content_of(pool, ["equipment"])
    second = import_sample(pool, "equipment_valid.json")
    assert counters(second) == (0, 0, 3, 0)
    assert content_of(pool, ["equipment"]) == before

    modified = import_sample(pool, "equipment_modified.json")
    assert counters(modified) == (0, 1, 2, 0)
    assert modified["lines"][1]["reason"] == "Changed: name"
    fan = helpers.fetch_one(pool, "SELECT name FROM equipment WHERE code = 'FAN-01'")
    assert fan["name"] == "Extraction fan, 2nd floor"


def test_equipment_missing_from_the_file_is_kept(pool):
    before = helpers.fetch_one(pool, "SELECT count(*) AS n FROM equipment")["n"]
    import_sample(pool, "equipment_valid.json")
    after = helpers.fetch_one(pool, "SELECT count(*) AS n FROM equipment")["n"]
    assert after == before + 2


def test_equipment_of_an_unknown_site_is_rejected(pool):
    result = import_sample(pool, "equipment_unknown_site.json")
    assert counters(result) == (2, 0, 0, 1)
    assert result["lines"][1]["outcome"] == "rejected"
    assert "Unknown site RABAT" in result["lines"][1]["reason"]
    assert helpers.fetch_one(pool, "SELECT 1 FROM site WHERE code = 'RABAT'") is None


def test_duplicate_equipment_key_keeps_the_first(pool):
    result = import_sample(pool, "equipment_duplicate_key.json")
    assert [outcome for _, outcome in outcomes(result)] == ["inserted", "rejected", "inserted"]
    assert "Same key as record 1" in result["lines"][1]["reason"]
    fan = helpers.fetch_one(pool, "SELECT name FROM equipment WHERE code = 'FAN-01'")
    assert fan["name"] == "Extraction fan"


# Intervention requests (XML) -------------------------------------------------


def test_requests_are_inserted_open_with_their_creation_event(pool):
    result = import_sample(pool, "requests_valid.xml")
    assert counters(result) == (3, 0, 0, 0)
    intervention = imported(pool, "REQ-2026-001")
    assert (intervention["status"], intervention["title"]) == ("open", "Abnormal noise")
    assert (intervention["priority"], intervention["description"]) == ("high", "Noise at start-up")
    [event] = helpers.snapshot(pool, intervention["id"])["events"]
    assert (event["from_status"], event["to_status"]) == (None, "open")
    assert event["author_id"] == helpers.user_id(pool)
    assert event["reason"] == "Imported from requests_valid.xml"


def test_request_with_unknown_equipment_is_rejected_and_the_others_continue(pool):
    result = import_sample(pool, "requests_unknown_equipment.xml")
    assert outcomes(result) == [
        ("REQ-2026-001", "inserted"),
        ("REQ-2026-004", "rejected"),
        ("REQ-2026-003", "inserted"),
    ]
    assert result["lines"][1]["reason"] == "Unknown equipment PUMP-99 at site CAS."
    assert imported(pool, "REQ-2026-004") is None


def test_request_with_unknown_site_names_the_site_and_the_equipment(pool):
    content = request_xml("REQ-9").replace(b"FES", b"RABAT")
    [line] = run_import(pool, content, "r.xml")["lines"]
    assert line["outcome"] == "rejected"
    assert line["reason"] == "Unknown site RABAT, for equipment PUMP-01."


def test_duplicate_reference_keeps_the_first(pool):
    result = import_sample(pool, "requests_duplicate_key.xml")
    assert [outcome for _, outcome in outcomes(result)] == ["inserted", "rejected", "inserted"]
    assert imported(pool, "REQ-2026-001")["title"] == "Abnormal noise"


def test_known_reference_with_other_content_is_never_modified(pool):
    import_sample(pool, "requests_valid.xml")
    tables = ["intervention", "status_event"]
    before = content_of(pool, tables)
    result = import_sample(pool, "requests_modified.xml")
    assert counters(result) == (0, 0, 3, 0)
    assert [line["reason"] for line in result["lines"]] == [
        "Already imported, differences not applied",
        "Already imported",
        "Already imported, differences not applied",
    ]
    assert content_of(pool, tables) == before


@pytest.mark.parametrize("final_status", ["in_progress", "cancelled"])
def test_replay_keeps_the_status_and_the_history(pool, final_status):
    import_sample(pool, "requests_valid.xml")
    intervention_id = imported(pool, "REQ-2026-001")["id"]
    if final_status == "in_progress":
        helpers.assign(pool, intervention_id)
        helpers.start(pool, intervention_id)
    else:
        helpers.cancel(pool, intervention_id)
    tables = ["intervention", "status_event"]
    before = content_of(pool, tables)

    result = import_sample(pool, "requests_valid.xml")
    assert counters(result) == (0, 0, 3, 0)
    assert content_of(pool, tables) == before
    assert imported(pool, "REQ-2026-001")["status"] == final_status


def test_spaces_and_comments_do_not_create_differences(pool):
    run_import(pool, request_xml("REQ-1", title="Water leak"), "a.xml")
    content = request_xml(" REQ-1 ", title="\n  Water <!-- note --> leak ")
    [line] = run_import(pool, content, "b.xml")["lines"]
    assert (line["outcome"], line["reason"]) == ("skipped", "Already imported")


# Refused files ---------------------------------------------------------------


@pytest.mark.parametrize(
    "filename, locations",
    [
        ("equipment_malformed.json", ["Line 4, column 1: "]),
        ("equipment_contract_violation.json", ["Record 2: 'name'", "Record 3, name: "]),
        ("requests_malformed.xml", ["Line 9, column "]),
        ("requests_contract_violation.xml", ["Line 15: Element 'priority'"]),
    ],
)
def test_refused_file_imports_nothing_but_the_run_is_saved(pool, filename, locations):
    tables = ["equipment", "intervention", "status_event", "import_line"]
    before = content_of(pool, tables)
    result = import_sample(pool, filename)
    assert result["run"]["accepted"] is False
    assert result["lines"] == []
    for location in locations:
        assert location in result["run"]["file_error"]
    assert content_of(pool, tables) == before
    assert imports.list_runs(pool)[0]["filename"] == filename


def equipment_json(**changes):
    record = {"site_code": "FES", "code": "X-1", "name": "X", "category": "x", **changes}
    return json.dumps({"equipment": [record]}).encode()


@pytest.mark.parametrize(
    "content, filename",
    [
        (b"", "empty.json"),
        (b"  \n", "empty.xml"),
        (b"\xff\xfe\xfa", "binary.xml"),
        (b'{"equipment": "\xff"}', "not-utf8.json"),
        (b"[" * 200_000, "nested.json"),
        (b"[]", "list.json"),
        (b"<other/>", "other.xml"),
        (b" " * (MAX_FILE_SIZE + 1), "large.json"),
        (equipment_json(code="a\x00b"), "null.json"),
        (equipment_json(code="a\ud800b"), "half-character.json"),
        (equipment_json(code="X-1\n"), "newline.json"),
        (equipment_json(code="x" * 5000), "long.json"),
        (equipment_json(status="closed"), "extra-field.json"),
        (request_xml("x" * 51), "long.xml"),
        (request_xml(" "), "blank.xml"),
        (
            request_xml("REQ-1").replace(b"</priority>", b"</priority><status>closed</status>"),
            "status.xml",
        ),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_unusable_files_are_refused_cleanly(pool, content, filename):
    result = run_import(pool, content, filename)
    assert result["run"]["accepted"] is False
    assert result["run"]["file_error"]
    assert result["lines"] == []


def test_external_entity_is_never_read(pool, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET")
    content = (
        f'<!DOCTYPE requests [<!ENTITY leak SYSTEM "{secret.as_uri()}">]>\n'.encode()
        + request_xml("REQ-1", title="&leak;")
    )
    result = run_import(pool, content, "malicious.xml")
    assert result["run"]["accepted"] is False
    assert "DOCTYPE declaration is not allowed" in result["run"]["file_error"]
    assert imported(pool, "REQ-1") is None
    assert "TOP-SECRET" not in str(content_of(pool))


def test_external_dtd_is_never_downloaded(pool):
    received = []

    class Recorder(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.path)
            self.send_error(404)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Recorder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        doctype = (
            f'<!DOCTYPE requests SYSTEM "{url}/x.dtd" '
            f'[<!ENTITY % p SYSTEM "{url}/p"> %p; <!ENTITY e SYSTEM "{url}/e">]>\n'
        )
        content = doctype.encode() + request_xml("REQ-1", title="&e;")
        assert run_import(pool, content, "malicious.xml")["run"]["accepted"] is False
    finally:
        server.shutdown()
        server.server_close()
    assert received == []


# Transaction, savepoints and lock ------------------------------------------------


def test_unexpected_error_leaves_no_partial_data(pool, seeded_db):
    """A trigger makes PostgreSQL fail on the second record, after the first one worked."""
    seeded_db.execute(
        """
        CREATE FUNCTION fail() RETURNS trigger LANGUAGE plpgsql AS
            $$ BEGIN RAISE EXCEPTION 'simulated failure'; END $$;
        CREATE TRIGGER fail_on_second BEFORE INSERT ON intervention
            FOR EACH ROW WHEN (NEW.external_ref = 'REQ-2026-002') EXECUTE FUNCTION fail();
        """
    )
    before = content_of(pool)
    with pytest.raises(psycopg.errors.RaiseException):
        import_sample(pool, "requests_valid.xml")
    assert content_of(pool) == before

    # The lock was released: after the repair, the same file is imported normally.
    seeded_db.execute("DROP TRIGGER fail_on_second ON intervention")
    assert counters(import_sample(pool, "requests_valid.xml")) == (3, 0, 0, 0)


def test_savepoint_cancels_only_the_rejected_record(pool, monkeypatch):
    """The second record is refused after its intervention was already inserted."""
    real_add_event = sql_interventions.add_event
    calls = []

    def add_event(*args):
        calls.append(args)
        if len(calls) == 2:
            raise BusinessError("test", "Refused after the insert")
        real_add_event(*args)

    monkeypatch.setattr(sql_interventions, "add_event", add_event)
    result = import_sample(pool, "requests_valid.xml")
    assert counters(result) == (2, 0, 0, 1)
    assert imported(pool, "REQ-2026-001") is not None
    assert imported(pool, "REQ-2026-002") is None
    assert imported(pool, "REQ-2026-003") is not None


def test_simultaneous_imports_wait_for_the_lock(pool, seeded_db):
    """Two files with the same new keys in opposite orders: a deadlock without the lock."""
    files = [request_xml("REQ-A", "REQ-B"), request_xml("REQ-B", "REQ-A")]
    with ThreadPoolExecutor(max_workers=2) as threads:
        with seeded_db.transaction():
            seeded_db.execute("SELECT pg_advisory_xact_lock(501)")
            futures = [threads.submit(run_import, pool, content, "r.xml") for content in files]
            wait_for_blocked_sessions(seeded_db, 2)
            waiting = seeded_db.execute(
                "SELECT query FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event = 'advisory'"
            ).fetchall()
        results = [future.result(timeout=10) for future in futures]
    assert len(waiting) == 2
    assert all("pg_advisory_xact_lock" in query for (query,) in waiting)
    assert sorted(counters(result) for result in results) == [(0, 0, 2, 0), (2, 0, 0, 0)]
