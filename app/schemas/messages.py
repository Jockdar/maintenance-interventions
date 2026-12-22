"""Turns Pydantic errors into sentences for the user."""

from pydantic import ValidationError

LABELS = {
    "creation_key": "Form identifier",
    "equipment_id": "Equipment",
    "technician_id": "Technician",
    "site_id": "Site",
    "date_from": "Start date",
    "date_to": "End date",
    "part_id": "Part",
    "reference": "Part reference",
    "site_code": "Site",
    "employee_code": "Employee code",
    "full_name": "Full name",
    "out_of_tolerance": "Out of tolerance",
    "operation_key": "Form identifier",
    "reservation_id": "Form identifier",
    "operation_id": "Form identifier",
    "performed_at": "Date of the work",
    "ok": "Result",
    "min": "Minimum",
    "max": "Maximum",
    "duration_min": "Duration",
}


# How a line of a list is named: ("measurements", 1, "value") -> Measurement 2, value
LINES = {
    "lines": "Line",
    "checklist": "Checklist item",
    "measurements": "Measurement",
    "symptoms": "Symptom",
    "actions": "Action",
}
EMPTY_LISTS = {
    "lines": "Choose at least one part.",
    "symptoms": "Add at least one symptom.",
    "actions": "Add at least one action.",
}


def _name(location: tuple) -> str:
    """The field as the user knows it, with its line number if it is in a list."""
    field = location[-1]
    for position, part in enumerate(location):
        if isinstance(part, int):
            line = f"{LINES[location[position - 1]]} {part + 1}"
            if position == len(location) - 1:
                return line
            return f"{line}, {LABELS.get(field, field).lower()}"
    return LABELS.get(field, field.replace("_", " ").capitalize())


def error_messages(error: ValidationError) -> list[str]:
    messages = []
    for item in error.errors():
        field, kind = item["loc"][-1], item["type"]
        name = _name(item["loc"])
        if kind == "report_rule":
            in_line = isinstance(field, int)
            messages.append(f"{name}: {item['msg']}" if in_line else item["msg"])
        elif kind.startswith("union_tag"):
            messages.append("Choose the type of report.")
        elif kind == "extra_forbidden":
            messages.append(f"{name} is not accepted in this form.")
        elif kind == "too_short" or (kind == "missing" and field in EMPTY_LISTS):
            messages.append(EMPTY_LISTS[field])
        elif kind in ("missing", "string_too_short") or item["input"] == "":
            messages.append(f"{name} is required.")
        elif kind == "string_too_long":
            messages.append(f"{name} is too long (maximum {item['ctx']['max_length']} characters).")
        elif field == "quantity":
            messages.append(f"{name} must be a whole number, maximum 1000000.")
        elif field == "duration_min":
            messages.append(f"{name} must be a whole number of minutes, from 1 to 100000.")
        elif kind in ("float_parsing", "finite_number"):
            messages.append(f"{name} must be a number.")
        else:
            messages.append(f"{name} is not valid.")
    return messages
