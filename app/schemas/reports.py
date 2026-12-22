"""Both report types, inspection and repair, and the closing form."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    NaiveDatetime,
    computed_field,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.config import MOROCCO
from app.schemas.interventions import LongText, RequiredLongText, ShortText


def _from_moroccan_time(value: datetime) -> datetime:
    return value.replace(tzinfo=MOROCCO).astimezone(UTC)


MoroccanTime = Annotated[NaiveDatetime, AfterValidator(_from_moroccan_time)]
Number = Annotated[float, Field(allow_inf_nan=False)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # unknown fields are refused


class ChecklistItem(Strict):
    item: ShortText
    ok: bool
    comment: LongText = ""


class Measurement(Strict):
    name: ShortText
    unit: ShortText
    value: Number
    min: Number
    max: Number

    @model_validator(mode="after")
    def check_limits(self):
        if self.min > self.max:
            raise PydanticCustomError(
                "report_rule", "The minimum must not be greater than the maximum."
            )
        return self

    @computed_field
    @property
    def out_of_tolerance(self) -> bool:
        """Always computed here. Sent by a form, it is an unknown field, so it is refused."""
        return not self.min <= self.value <= self.max


class Action(Strict):
    description: ShortText
    duration_min: Annotated[int, Field(ge=1, le=100_000)]


class CommonFields(Strict):
    performed_at: MoroccanTime
    summary: RequiredLongText


class Inspection(CommonFields):
    type: Literal["inspection"]
    checklist: list[ChecklistItem] = []
    measurements: list[Measurement] = []

    @model_validator(mode="after")
    def check_not_empty(self):
        if not self.checklist and not self.measurements:
            raise PydanticCustomError(
                "report_rule", "Add at least one checklist item or one measurement."
            )
        return self


class Repair(CommonFields):
    type: Literal["repair"]
    symptoms: Annotated[list[ShortText], Field(min_length=1)]
    diagnosis: RequiredLongText
    actions: Annotated[list[Action], Field(min_length=1)]


class Closure(Strict):
    operation_id: UUID
    reason: ShortText
    report: Annotated[Inspection | Repair, Field(discriminator="type")]
