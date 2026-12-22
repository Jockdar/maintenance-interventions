"""Format validation of the stock forms."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.interventions import Id

MAX_QUANTITY = 1_000_000


class ReservationLine(BaseModel):
    part_id: Id
    quantity: Annotated[int, Field(ge=1, le=MAX_QUANTITY)]


class Reservation(BaseModel):
    reservation_id: UUID
    lines: Annotated[list[ReservationLine], Field(min_length=1, max_length=100)]


class Receipt(BaseModel):
    operation_key: UUID
    site_id: Id
    part_id: Id
    quantity: Annotated[int, Field(ge=1, le=MAX_QUANTITY)]


class Adjustment(BaseModel):
    operation_key: UUID
    site_id: Id
    part_id: Id
    quantity: Annotated[int, Field(ge=-MAX_QUANTITY, le=MAX_QUANTITY)]
