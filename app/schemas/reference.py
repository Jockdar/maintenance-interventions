"""Format validation of the reference data forms.

Each kind has one model to create, and one to edit without its code.
"""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, StringConstraints

from app.schemas.interventions import Id, ShortText


def _printable(value: str) -> str:
    if not value.isprintable():
        raise ValueError("control character")
    return value


# The same limit as the import contracts, so that a file can refer to any code.
Code = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
    AfterValidator(_printable),
]


class SiteChanges(BaseModel):
    name: ShortText


class NewSite(SiteChanges):
    code: Code


class EquipmentChanges(BaseModel):
    name: ShortText
    category: Code


class NewEquipment(EquipmentChanges):
    site_id: Id
    code: Code


class TechnicianChanges(BaseModel):
    full_name: ShortText
    is_active: bool = False  # an unticked box is not sent


class NewTechnician(TechnicianChanges):
    employee_code: Code


class PartChanges(BaseModel):
    name: ShortText


class NewPart(PartChanges):
    reference: Code
