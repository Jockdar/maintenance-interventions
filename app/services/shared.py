"""Shared by the services that change an intervention."""

from dataclasses import dataclass
from uuid import UUID

from app.repositories import sql_closures, sql_interventions
from app.services.errors import BusinessError


@dataclass(frozen=True)
class Result:
    intervention_id: UUID
    already_done: bool = False


def lock_intervention(conn, intervention_id) -> dict:
    """First lock of every operation. The closure operation, then the stock rows, come after."""
    intervention = sql_interventions.lock(conn, intervention_id)
    if intervention is None:
        raise BusinessError(
            "intervention_not_found", "This intervention does not exist. Nothing was changed."
        )
    return intervention


def refuse_if_closure_pending(conn, intervention_id, refusal: str) -> None:
    """Second lock: the closure operation, if there is one.

    While a closure is pending, other changes are refused.
    """
    closure = sql_closures.lock(conn, intervention_id)
    if closure is not None and closure["status"] == "pending":
        raise BusinessError(
            "closure_pending", f"The closure of this intervention is pending, so {refusal}"
        )
