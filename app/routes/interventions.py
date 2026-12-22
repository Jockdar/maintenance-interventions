"""Intervention pages: the list, one intervention with its actions, and the creation form."""

from urllib.parse import urlencode
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError

from app.routes.common import current_user, get_pool, get_reports, read_form, render
from app.schemas.interventions import (
    Assignment,
    InterventionFilters,
    NewIntervention,
    StatusChange,
)
from app.schemas.messages import error_messages
from app.schemas.stock import Reservation
from app.services import browse, lifecycle, stock
from app.services.errors import BusinessError
from app.services.shared import Result
from app.templating import label

router = APIRouter()

STEPS = ["open", "assigned", "in_progress", "closed"]

# Shown on the detail page after the redirect: what happened, then what to do next.
NOTICES = {
    "created": "Intervention created. Next step: assign a technician.",
    "assigned": "Technician assigned. Next step: start the work.",
    "started": "Work started. Next step: when the work is done, close the intervention with a report.",
    "reserved": "Parts reserved. They are listed below. Continue the work.",
    "cancelled": "Intervention cancelled. Its reserved parts, if any, are available again. "
    "Nothing more to do: its history is kept below.",
    "closed": "Intervention closed. Its report is saved below, and its reserved parts, if any, "
    "are consumed. Nothing more to do.",
    "resumed": "Closure resumed and completed. The report is saved below, and the reserved parts, "
    "if any, are consumed. Nothing more to do.",
    "already_created": "Already created: this form was submitted before, so no second "
    "intervention was created. Continue with the one below.",
    "already_assigned": "Already assigned to this technician. Nothing was changed. "
    "Continue with the next step below.",
    "already_started": "Already started. Nothing was changed. Continue the work.",
    "already_reserved": "Already reserved: this form was submitted before. "
    "Nothing was reserved again. Continue the work.",
    "already_closed": "Already closed. Nothing was changed, and the report you just sent was not "
    "saved. The final report is the one shown below.",
    "already_resumed": "Already closed: the closure was completed before. Nothing was changed, and "
    "there is nothing more to do.",
    "already_cancelled": "Already cancelled. Nothing was changed, and there is nothing more to do.",
}

# The service says what happened. The page adds what the user can do next.
NEXT_STEPS = {
    "equipment_not_found": "Choose another equipment, then submit again.",
    "technician_not_found": "Choose another technician, then submit again.",
    "technician_inactive": "Choose another technician, then submit again.",
    "already_assigned": "Continue with the technician shown below.",
    "transition_refused": "Check the current status below, then use an action shown on this page.",
    "closure_pending": 'Use "Resume closure" below to complete it first.',
    "parts_short": "Reduce the quantities, or receive parts first on the Stock page.",
    "reservation_refused": "Check the current status below, then use an action shown on this page.",
    "reservation_id_reused": "Check the parts below. To reserve more, reload this page first.",
    "part_not_found": "Choose another part, then submit again.",
    "invalid_quantity": "Correct the quantities, then submit again.",
    "no_part": "Choose at least one part, then submit again.",
    "reason_required": "Type a reason, then submit again.",
}
INVALID_FORM = "Nothing was saved. Correct the form, then submit again."


def redirect_to_detail(result: Result, done: str) -> RedirectResponse:
    notice = f"already_{done}" if result.already_done else done
    return RedirectResponse(
        f"/interventions/{result.intervention_id}?notice={notice}", status_code=303
    )


def next_step(actions: list[str]) -> str | None:
    """The action that moves the intervention forward, if there is one."""
    return next((action for action in actions if action in ("assign", "start", "close", "resume")), None)


# List of interventions -------------------------------------------------------


def status_tabs(pool, values: dict) -> list[dict]:
    """One tab per status, with its count. The other filters are kept in each address."""
    counts = browse.count_by_status(pool, values)
    others = {name: value for name, value in values.items() if name != "status"}
    tabs = [{"text": "All", "status": None, "count": sum(counts.values())}]
    for status in [*STEPS, "cancelled"]:
        tabs.append({"text": label(status), "status": status, "count": counts.get(status, 0)})
    for tab in tabs:
        query = {**others, "status": tab["status"]} if tab["status"] else others
        tab["url"] = "/?" + urlencode(query)
        tab["active"] = tab["status"] == values.get("status")
    return tabs


@router.get("/")
def list_page(request: Request):
    pool = get_pool(request)
    errors, tabs = [], []
    try:
        filters = InterventionFilters.model_validate(dict(request.query_params))
        values = filters.model_dump(exclude_none=True, exclude={"page"})
        result = browse.search_interventions(pool, values, filters.page)
        tabs = status_tabs(pool, values)
    except ValidationError as error:
        errors = error_messages(error)
        result = {"rows": [], "page": 1, "has_next": False}
        values = {}

    for row in result["rows"]:
        row["next_step"] = next_step(
            lifecycle.available_actions(row["status"], closure_pending=row["closure_pending"])
        )

    def page_url(page: int) -> str:
        return "/?" + urlencode({**values, "page": page})

    return render(
        request,
        "interventions.html",
        {
            "errors": errors,
            "result": result,
            "tabs": tabs,
            "values": values,
            "typed": dict(request.query_params),
            "first_url": page_url(1),
            "previous_url": page_url(result["page"] - 1) if result["page"] > 1 else None,
            "next_url": page_url(result["page"] + 1) if result["has_next"] else None,
            "sites": browse.list_sites(pool),
            "technicians": browse.list_technicians(pool),
        },
        status_code=422 if errors else 200,
    )


# New intervention ------------------------------------------------------------


def new_page(request: Request, typed: dict, errors: list[str], hint=None, status_code=200):
    pool = get_pool(request)
    return render(
        request,
        "intervention_new.html",
        {
            "typed": typed,
            "errors": errors,
            "hint": hint,
            "sites": browse.list_sites(pool),
            "equipment": browse.list_equipment(pool),
        },
        status_code=status_code,
    )


@router.get("/interventions/new")
def show_new_page(request: Request):
    typed = {"creation_key": uuid4(), "reason": lifecycle.DEFAULT_REASONS["create"]}
    return new_page(request, typed, errors=[])


@router.post("/interventions")
def create(request: Request, form: dict = Depends(read_form)):
    try:
        data = NewIntervention.model_validate(form)
        result = lifecycle.create(
            get_pool(request), **data.model_dump(), author_id=current_user(request)["id"]
        )
    except ValidationError as error:
        return new_page(request, form, error_messages(error), INVALID_FORM, status_code=422)
    except BusinessError as error:
        hint = NEXT_STEPS.get(error.code)
        return new_page(request, form, [error.message], hint, status_code=409)
    return redirect_to_detail(result, "created")


# One intervention and its actions --------------------------------------------


def progress(status: str, history: list[dict]) -> list[dict]:
    """The four steps of the progress bar: done, current, todo, or stopped if cancelled."""
    # The last event of a cancelled intervention says in which status it stopped.
    reached = history[-1]["from_status"] if status == "cancelled" else status
    position = STEPS.index(reached)
    steps = []
    for index, step in enumerate(STEPS):
        if index < position or status == "closed":
            state = "done"
        elif index > position:
            state = "todo"
        else:
            state = "stopped" if status == "cancelled" else "current"
        steps.append({"status": step, "state": state})
    return steps


def detail_page(
    request: Request,
    intervention_id: UUID,
    typed: dict,
    errors: list[str],
    hint=None,
    status_code=200,
):
    pool = get_pool(request)
    detail = browse.get_intervention(pool, intervention_id)
    intervention = detail["intervention"]
    return render(
        request,
        "intervention_detail.html",
        {
            **detail,
            "report": browse.get_report(get_reports(request), intervention),
            "steps": progress(intervention["status"], detail["history"]),
            "next_step": next_step(detail["actions"]),
            "technicians": browse.list_technicians(pool, only_active=True),
            "site_stock": stock.site_stock(pool, intervention["site_id"]),
            "reservation_id": typed.get("reservation_id") or uuid4(),
            "default_reasons": lifecycle.DEFAULT_REASONS,
            "notice": NOTICES.get(request.query_params.get("notice")),
            "typed": typed,
            "errors": errors,
            "hint": hint,
        },
        status_code=status_code,
    )


@router.get("/interventions/{intervention_id}")
def show_detail_page(request: Request, intervention_id: UUID):
    return detail_page(request, intervention_id, typed={}, errors=[])


def run_action(request: Request, intervention_id: UUID, form: dict, schema, service, done):
    """Common to all the actions: validate the form, call the service, show the result."""
    try:
        data = schema.model_validate(form)
        result = service(
            get_pool(request),
            intervention_id,
            **data.model_dump(),
            author_id=current_user(request)["id"],
        )
    except ValidationError as error:
        errors, hint, status_code = error_messages(error), INVALID_FORM, 422
    except BusinessError as error:
        errors, hint, status_code = [error.message], NEXT_STEPS.get(error.code), 409
    else:
        return redirect_to_detail(result, done)
    # "action" tells the page which form gets back what the user typed.
    typed = {**form, "action": service.__name__}
    return detail_page(request, intervention_id, typed, errors, hint, status_code)


@router.post("/interventions/{intervention_id}/assign")
def assign(request: Request, intervention_id: UUID, form: dict = Depends(read_form)):
    return run_action(
        request, intervention_id, form, Assignment, lifecycle.assign, "assigned"
    )


@router.post("/interventions/{intervention_id}/start")
def start(request: Request, intervention_id: UUID, form: dict = Depends(read_form)):
    return run_action(
        request, intervention_id, form, StatusChange, lifecycle.start, "started"
    )


@router.post("/interventions/{intervention_id}/cancel")
def cancel(request: Request, intervention_id: UUID, form: dict = Depends(read_form)):
    return run_action(
        request, intervention_id, form, StatusChange, lifecycle.cancel, "cancelled"
    )


async def read_reservation_form(request: Request) -> dict:
    """The part and quantity fields are repeated, one pair per line. Empty lines are ignored."""
    form = await request.form()
    pairs = zip(form.getlist("part_id"), form.getlist("quantity"))
    return {
        "reservation_id": form.get("reservation_id"),
        "lines": [{"part_id": p, "quantity": q} for p, q in pairs if p or q],
    }


@router.post("/interventions/{intervention_id}/reserve")
def reserve(
    request: Request, intervention_id: UUID, form: dict = Depends(read_reservation_form)
):
    return run_action(
        request, intervention_id, form, Reservation, stock.reserve, "reserved"
    )
