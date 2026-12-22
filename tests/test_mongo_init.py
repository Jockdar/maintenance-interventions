"""MongoDB indexes, and consistency of the sample reports with the SQL demo data."""

import json

import pytest

from scripts.init_mongo import SAMPLES, create_indexes, load_samples


def read_samples():
    return [json.loads(path.read_text(encoding="utf-8")) for path in SAMPLES.glob("*.json")]


def test_creating_indexes_twice_changes_nothing(mongo_db):
    create_indexes(mongo_db)
    first = mongo_db.reports.index_information()
    create_indexes(mongo_db)
    assert mongo_db.reports.index_information() == first
    assert set(first) == {
        "_id_",
        "one_report_per_intervention",
        "out_of_tolerance_by_date",
        "report_text",
    }
    assert first["one_report_per_intervention"]["unique"] is True


def test_samples_are_refused_in_the_test_database(mongo_db):
    with pytest.raises(ValueError):
        load_samples(mongo_db)
    assert mongo_db.reports.count_documents({}) == 0


def test_samples_cover_both_types():
    samples = read_samples()
    types = [report["type"] for report in samples]
    assert types.count("inspection") >= 2
    assert types.count("repair") >= 2
    measurements = [m for report in samples for m in report.get("measurements", [])]
    for m in measurements:
        assert m["out_of_tolerance"] == (not m["min"] <= m["value"] <= m["max"])
    assert any(m["out_of_tolerance"] for m in measurements)


def test_each_sample_matches_a_completed_closure(seeded_db):
    closures = seeded_db.execute(
        """
        SELECT closure_operation.id::text, intervention.id::text, report_type,
               site.code, equipment.code, username
        FROM closure_operation
        JOIN intervention ON intervention.id = intervention_id
        JOIN equipment ON equipment.id = equipment_id
        JOIN site ON site.id = site_id
        JOIN app_user ON app_user.id = closure_operation.author_id
        WHERE closure_operation.status = 'completed' AND intervention.status = 'closed'
        """
    ).fetchall()
    fields = ("_id", "intervention_id", "type", "site_code", "equipment_code", "author")
    samples = [tuple(report[field] for field in fields) for report in read_samples()]
    assert sorted(samples) == sorted(closures)
