"""Format validation of the intervention forms and filters."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_validator


def _no_null_character(value: str) -> str:
    # PostgreSQL cannot store this character in a text column.
    if "\x00" in value:
        raise ValueError("null character")
    return value


ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(_no_null_character),
]
LongText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=5000),
    AfterValidator(_no_null_character),
]
RequiredLongText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=5000),
    AfterValidator(_no_null_character),
]
Id = Annotated[int, Field(ge=1, le=2**63 - 1)]  # PostgreSQL bigint
PageNumber = Annotated[int, Field(ge=1, le=100_000)]
Priority = Literal["low", "medium", "high", "critical"]
Status = Literal["open", "assigned", "in_progress", "closed", "cancelled"]


class NewIntervention(BaseModel):
    creation_key: UUID
    equipment_id: Id
    title: ShortText
    description: LongText = ""
    priority: Priority
    reason: ShortText


class Assignment(BaseModel):
    technician_id: Id
    reason: ShortText


class StatusChange(BaseModel):
    reason: ShortText


class InterventionFilters(BaseModel):
    site_id: Id | None = None
    status: Status | None = None
    priority: Priority | None = None
    technician_id: Id | None = None
    date_from: date | None = None
    date_to: date | None = None
    page: PageNumber = 1

    @model_validator(mode="before")
    @classmethod
    def ignore_empty_fields(cls, data: dict) -> dict:
        """An unused filter is sent by the browser as an empty text."""
        return {name: value for name, value in data.items() if value != ""}
