"""Reads an import file and checks it against its contract.

The result is a list of records. Nothing here touches a database.
"""

import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator
from lxml import etree

CONTRACTS = Path(__file__).parents[2] / "contracts"
MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_ERRORS = 50  # enough to correct a file, and the page stays readable

KIND_OF_EXTENSION = {".json": "equipment_json", ".xml": "requests_xml"}
REQUEST_FIELDS = ("site_code", "equipment_code", "title", "description", "priority")


class FileRefused(Exception):
    """The whole file is refused. Each error says where the problem is."""

    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        shown = [error[:300] for error in errors[:MAX_ERRORS]]
        if len(errors) > MAX_ERRORS:
            shown.append(f"And {len(errors) - MAX_ERRORS} more errors.")
        self.errors = shown


def read_records(kind: str, content: bytes) -> list[dict]:
    if len(content) > MAX_FILE_SIZE:
        raise FileRefused(["Whole file: it is larger than 5 MB."])
    if not content.strip():
        raise FileRefused(["Line 1: the file is empty."])
    return read_equipment(content) if kind == "equipment_json" else read_requests(content)


# Equipment catalog (JSON) ----------------------------------------------------


def read_equipment(content: bytes) -> list[dict]:
    try:
        document = json.loads(content)
    except json.JSONDecodeError as error:
        raise FileRefused([f"Line {error.lineno}, column {error.colno}: {error.msg}."])
    except UnicodeDecodeError as error:
        raise FileRefused([f"Byte {error.start + 1}: the text is not valid UTF-8."])
    except (ValueError, RecursionError):
        raise FileRefused(["Whole file: it contains a value that cannot be read."])

    schema = json.loads((CONTRACTS / "equipment.schema.json").read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema).iter_errors(document), key=lambda e: list(e.path))
    if errors:
        raise FileRefused([f"{_json_location(error)}: {_json_message(error)}" for error in errors])
    return document["equipment"]


def _json_location(error) -> str:
    """["equipment", 1, "name"] -> Record 2, name"""
    path = list(error.absolute_path)
    if len(path) < 2:
        return "Top level"
    return ", ".join([f"Record {path[1] + 1}", *map(str, path[2:])])


def _json_message(error) -> str:
    if error.validator == "pattern":
        return (
            "this text is empty, begins or ends with a space, "
            "or contains a character that is not allowed."
        )
    if error.validator == "type":
        expected = {"string": "a text", "array": "a list", "object": "an object"}
        return f"this must be {expected[error.validator_value]}."
    if error.validator == "maxLength":
        return f"this text is too long (maximum {error.validator_value} characters)."
    if error.validator == "minItems":
        return "the list of equipment is empty."
    return f"{error.message}."


# Intervention requests (XML) -------------------------------------------------


def read_requests(content: bytes) -> list[dict]:
    root = _parse_xml(content)
    # A new schema object each time: it stores its errors, so it cannot be shared.
    schema = etree.XMLSchema(etree.parse(CONTRACTS / "requests.xsd"))
    if not schema.validate(root):
        raise FileRefused([f"Line {e.line}: {_xml_message(e.message)}" for e in schema.error_log])
    return [
        {
            "external_ref": _clean(request.get("external_ref")),
            **{field: _clean_field(field, request.findtext(field)) for field in REQUEST_FIELDS},
        }
        for request in root.iterfind("request")
    ]


# The messages of the XSD library that a user could not understand, in plain words.
XML_MESSAGES = [
    (r"\[facet 'minLength'\] .*", "this text is empty."),
    (r"\[facet 'maxLength'\] .*'(\d+)';.*'(\d+)'\.",
     r"this text has \1 characters, and the maximum is \2."),
    (r"\[facet 'enumeration'\] The value '(.*)' is not an element of the set \{(.*)\}\.",
     r"'\1' is not accepted. Accepted values: \2."),
    (r"This element is not expected\. Expected is (?:one of )?\( (.*) \)\.",
     r"it is not expected here. Expected: \1."),
    (r"Missing child element\(s\)\. Expected is (?:one of )?\( (.*) \)\.",
     r"something is missing inside it. Expected: \1."),
    (r"No matching global declaration .*", "the main element must be 'requests'."),
]


def _xml_message(message: str) -> str:
    for pattern, plain in XML_MESSAGES:
        message = re.sub(pattern, plain, message, flags=re.DOTALL)
    return message


def _parse_xml(content: bytes):
    # A new parser each time, for the same reason as the schema.
    parser = etree.XMLParser(
        resolve_entities=False,  # an entity is never replaced by its content
        load_dtd=False,  # no DTD is loaded
        no_network=True,  # no network access
        remove_comments=True,
        remove_pis=True,
    )
    try:
        root = etree.fromstring(content, parser)
    except etree.XMLSyntaxError as error:
        # parser.error_log and not error.error_log, which also holds the errors of older files.
        found = [f"Line {e.line}, column {e.column}: {e.message}." for e in parser.error_log]
        raise FileRefused(found or [f"Line {error.lineno or 1}: {error.msg}."])
    # A request never needs a DOCTYPE. It is the only place where entities are declared.
    if root.getroottree().docinfo.doctype:
        raise FileRefused(
            [f"Before line {root.sourceline}: a DOCTYPE declaration is not allowed."]
        )
    return root


def _clean(text: str) -> str:
    """The value as the XSD sees it (xs:token): no surrounding or repeated spaces."""
    return re.sub(r"[ \t\r\n]+", " ", text).strip(" ")


def _clean_field(field: str, text: str) -> str:
    # The description keeps its line breaks.
    return text.strip() if field == "description" else _clean(text)
