"""Closing page: closing an intervention with its report, and resuming a pending closure."""

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from pydantic import ValidationError

from app.routes.common import current_user, get_pool, get_reports, render
from app.routes.interventions import INVALID_FORM, detail_page, redirect_to_detail
from app.schemas.messages import error_messages
from app.services import browse, closure, lifecycle
from app.services.errors import BusinessError

router = APIRouter()

REPORT_TYPES = ["inspection", "repair"]

NEXT_STEPS = {
    "closure_pending": "Go back to the intervention. If its closure is still pending, use \"Resume closure\".",
    "transition_refused": "Go back to the intervention to see its current status.",
    "operation_id_reused": "Go back to the intervention and open a new closing form.",
    "no_closure": "Check the current status below.",
    "report_not_saved": 'Do not enter the report again. When MongoDB is available, use "Resume closure".',
}


async def read_closure_form(request: Request) -> dict:
    """The submitted form, in the shape of the Closure model.

    A field like "actions.description" is sent once per line, so its values become
    the lines of "actions". Empty lines are ignored.
    """
    form = await request.form()
    report, lists = {}, {}
    for name in form:
        values = [value for value in form.getlist(name) if isinstance(value, str)]
        if name == "symptoms":
            lists[name] = [value for value in values if value.strip()]
        elif "." in name:
            list_name, field = name.split(".", 1)
            lines = lists.setdefault(list_name, [])
            for position, value in enumerate(values):
                if position == len(lines):
                    lines.append({})
                lines[position][field] = value
        elif values:
            report[name] = values[-1]
    for name, lines in lists.items():
        report[name] = [
            line for line in lines
            if isinstance(line, str) or any(value.strip() for value in line.values())
        ]
    names = ("operation_id", "reason", "simulate_interruption")
    return {**{name: report.pop(name, "") for name in names}, "report": report}


def closing_page(request, intervention_id, typed: dict, errors=(), hint=None, status_code=200):
    detail = browse.get_intervention(get_pool(request), intervention_id)
    context = {
        **detail, "report_types": REPORT_TYPES, "typed": typed, "errors": errors, "hint": hint,
        "demo_mode": request.app.state.settings.demo_mode,
    }
    return render(request, "intervention_close.html", context, status_code)


@router.get("/interventions/{intervention_id}/close")
def show_closing_page(request: Request, intervention_id: UUID, type: str = ""):
    detail = browse.get_intervention(get_pool(request), intervention_id)
    if "close" not in detail["actions"]:
        error = "The closing form is available only while the work is in progress."
        hint = "Check the current status below."
        if detail["closure_pending"]:
            error = "A report was already entered, and the closure is pending."
            hint = 'Use "Resume closure" below.'
        return detail_page(request, intervention_id, {}, [error], hint, 409)
    typed = {
        "operation_id": uuid4(),
        "reason": lifecycle.DEFAULT_REASONS["close"],
        "report": {"type": type},
    }
    return closing_page(request, intervention_id, typed)


@router.post("/interventions/{intervention_id}/close")
def close(request: Request, intervention_id: UUID, form: dict = Depends(read_closure_form)):
    asked = form["simulate_interruption"] == "on"
    closing = {name: form[name] for name in ("operation_id", "reason", "report")}
    try:
        result = closure.close(
            get_pool(request),
            get_reports(request),
            intervention_id,
            closing,
            author_id=current_user(request)["id"],
            # Outside demo mode, the server ignores this field.
            simulate_interruption=asked and request.app.state.settings.demo_mode,
        )
    except ValidationError as error:
        return closing_page(
            request, intervention_id, form, error_messages(error), INVALID_FORM, 422
        )
    except BusinessError as error:
        hint = NEXT_STEPS.get(error.code)
        if error.code == "report_not_saved":  # the closure is pending: show it
            return detail_page(request, intervention_id, {}, [error.message], hint, 503)
        return closing_page(request, intervention_id, form, [error.message], hint, 409)
    return redirect_to_detail(result, "closed")


@router.post("/interventions/{intervention_id}/resume")
def resume(request: Request, intervention_id: UUID):
    try:
        result = closure.resume(get_pool(request), get_reports(request), intervention_id)
    except BusinessError as error:
        status_code = 503 if error.code == "report_not_saved" else 409
        hint = NEXT_STEPS.get(error.code)
        return detail_page(request, intervention_id, {}, [error.message], hint, status_code)
    return redirect_to_detail(result, "resumed")
