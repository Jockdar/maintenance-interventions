"""Reference data page, one tab per kind."""

from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError

from app.routes.common import get_pool, read_form, render
from app.schemas import reference as schemas
from app.schemas.interventions import Id
from app.schemas.messages import error_messages
from app.services import browse, reference
from app.services.errors import BusinessError

router = APIRouter()

Kind = Literal["sites", "equipment", "technicians", "parts"]

# For each kind: its name, the model of each form, its code, then its other fields.
KINDS = {
    "sites": {
        "name": "site", "new": schemas.NewSite, "changes": schemas.SiteChanges,
        "code": ("code", "Code"), "fields": [("name", "Name", 200)],
    },
    "equipment": {
        "name": "equipment", "new": schemas.NewEquipment, "changes": schemas.EquipmentChanges,
        "code": ("code", "Code"), "fields": [("name", "Name", 200), ("category", "Category", 50)],
    },
    "technicians": {
        "name": "technician", "new": schemas.NewTechnician, "changes": schemas.TechnicianChanges,
        "code": ("employee_code", "Employee code"), "fields": [("full_name", "Full name", 200)],
    },
    "parts": {
        "name": "part", "new": schemas.NewPart, "changes": schemas.PartChanges,
        "code": ("reference", "Reference"), "fields": [("name", "Name", 200)],
    },
}
PERIODS = {30: "Last 30 days", 90: "Last 90 days", 365: "Last 12 months"}
NOTICES = {
    "created": "Created. It is in the list below, and the other pages can use it now.",
    "saved": "Changes saved. They are visible in the whole application.",
}
NEXT_STEPS = {
    "duplicate_code": "Choose another code, or go back to the list and edit the existing record.",
    "unknown_site": "Choose another site, then submit again.",
}
INVALID_FORM = "Nothing was saved. Correct the form, then submit again."


@router.get("/reference")
def default_tab():
    return RedirectResponse("/reference/sites", status_code=303)


@router.get("/reference/{kind}")
def list_page(request: Request, kind: Kind, days: str = "90", notice: str = ""):
    pool = get_pool(request)
    period = int(days) if days in map(str, PERIODS) else 90
    context = {
        "kinds": KINDS,
        "kind": kind,
        "records": reference.list_records(pool, kind),
        "top": reference.top_equipment(pool, period) if kind == "equipment" else [],
        "periods": PERIODS,
        "period": period,
        "notice": NOTICES.get(notice),
    }
    return render(request, "reference.html", context)


def edit_page(request, kind, typed: dict, record=None, errors=(), hint=None, status_code=200):
    """The form to create a record, or to edit one if "record" is given."""
    context = {
        "kind": kind, "config": KINDS[kind], "record": record, "typed": typed,
        "errors": errors, "hint": hint, "sites": browse.list_sites(get_pool(request)),
    }
    return render(request, "reference_edit.html", context, status_code)


@router.get("/reference/{kind}/new")
def show_new_page(request: Request, kind: Kind):
    return edit_page(request, kind, {"is_active": True})


@router.post("/reference/{kind}/new")
def create(request: Request, kind: Kind, form: dict = Depends(read_form)):
    try:
        data = KINDS[kind]["new"].model_validate(form)
        reference.create(get_pool(request), kind, data.model_dump())
    except ValidationError as error:
        return edit_page(request, kind, form, None, error_messages(error), INVALID_FORM, 422)
    except BusinessError as error:
        hint = NEXT_STEPS[error.code]
        return edit_page(request, kind, form, None, [error.message], hint, 409)
    return RedirectResponse(f"/reference/{kind}?notice=created", status_code=303)


@router.get("/reference/{kind}/{record_id}")
def show_edit_page(request: Request, kind: Kind, record_id: Id):
    record = reference.get_record(get_pool(request), kind, record_id)
    return edit_page(request, kind, record, record)


@router.post("/reference/{kind}/{record_id}")
def update(request: Request, kind: Kind, record_id: Id, form: dict = Depends(read_form)):
    """The code is not in these models: even if it is sent, it is never changed."""
    record = reference.get_record(get_pool(request), kind, record_id)
    try:
        data = KINDS[kind]["changes"].model_validate(form)
        reference.update(get_pool(request), kind, record_id, data.model_dump())
    except ValidationError as error:
        return edit_page(request, kind, form, record, error_messages(error), INVALID_FORM, 422)
    return RedirectResponse(f"/reference/{kind}?notice=saved", status_code=303)
