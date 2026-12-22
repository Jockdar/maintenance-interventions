"""Filters of the report search (Reports page)."""

from typing import Literal

from pydantic import BaseModel, model_validator

from app.schemas.interventions import PageNumber, ShortText


class ReportFilters(BaseModel):
    type: Literal["inspection", "repair"] | None = None
    site_code: ShortText | None = None
    text: ShortText | None = None
    out_of_tolerance: Literal["true"] | None = None
    page: PageNumber = 1

    @model_validator(mode="before")
    @classmethod
    def ignore_empty_fields(cls, data: dict) -> dict:
        """An unused filter is sent by the browser as an empty text."""
        return {name: value for name, value in data.items() if value.strip() != ""}
