"""Every sample import file gives the expected result against its contract."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from lxml import etree

ROOT = Path(__file__).parent.parent
IMPORTS = ROOT / "samples" / "imports"

# Unknown site or equipment and duplicate keys respect the contract:
# the import rejects those records one by one.
EXPECTED = {
    "equipment_valid.json": "valid",
    "equipment_modified.json": "valid",
    "equipment_unknown_site.json": "valid",
    "equipment_duplicate_key.json": "valid",
    "equipment_malformed.json": "malformed",
    "equipment_contract_violation.json": "violation",
    "requests_valid.xml": "valid",
    "requests_modified.xml": "valid",
    "requests_unknown_equipment.xml": "valid",
    "requests_duplicate_key.xml": "valid",
    "requests_malformed.xml": "malformed",
    "requests_contract_violation.xml": "violation",
}


def check_json(path):
    schema = json.loads((ROOT / "contracts" / "equipment.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return "malformed"
    return "valid" if Draft202012Validator(schema).is_valid(document) else "violation"


def check_xml(path):
    schema = etree.XMLSchema(etree.parse(ROOT / "contracts" / "requests.xsd"))
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    try:
        document = etree.parse(path, parser)
    except etree.XMLSyntaxError:
        return "malformed"
    return "valid" if schema.validate(document) else "violation"


def test_every_sample_file_has_an_expected_result():
    assert {path.name for path in IMPORTS.iterdir()} == set(EXPECTED)


@pytest.mark.parametrize("filename, expected", EXPECTED.items())
def test_sample_against_contract(filename, expected):
    check = check_json if filename.endswith(".json") else check_xml
    assert check(IMPORTS / filename) == expected
