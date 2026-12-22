"""Stock page: stock of a site, receipts and adjustments."""

from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError

from app.routes.common import current_user, get_pool, read_form, render
from app.schemas.interventions import Id, PageNumber
from app.schemas.messages import error_messages
from app.schemas.stock import Adjustment, Receipt
from app.services import browse, stock
from app.services.errors import BusinessError

router = APIRouter()

NOTICES = {
    "received": "Parts received. The quantities below are up to date.",
    "adjusted": "Stock adjusted. The quantities below are up to date.",
    "already_received": "Already received: this form was submitted before. "
    "Nothing was added again. Open a new form for another receipt.",
    "already_adjusted": "Already adjusted: this form was submitted before. "
    "Nothing was changed again. Open a new form for another adjustment.",
}

NEXT_STEPS = {
    "below_reserved": "Enter a smaller decrease, or cancel an intervention that holds this part.",
    "part_not_found": "Choose a site and a part, then submit again.",
    "invalid_quantity": "Correct the quantity, then submit again.",
    "operation_key_reused": "Go back to the stock and open a new form.",
}


@router.get("/stock")
def stock_page(request: Request, site_id: str = "", notice: str = ""):
    pool = get_pool(request)
    sites = browse.list_sites(pool)
    site = next((s for s in sites if str(s["id"]) == site_id), None)
    if site is None and site_id:
        raise BusinessError("site_not_found", "This site does not exist. Nothing was changed.")
    site = site or sites[0]
    return render(
        request,
        "stock.html",
        {
            "sites": sites,
            "site": site,
            "rows": stock.site_stock(pool, site["id"]),
            "notice": NOTICES.get(notice),
        },
    )


@router.get("/stock/movements")
def movements_page(request: Request, site_id: Id, part_id: Id, page: PageNumber = 1):
    pool = get_pool(request)
    site = next((s for s in browse.list_sites(pool) if s["id"] == site_id), None)
    part = next((p for p in browse.list_parts(pool) if p["id"] == part_id), None)
    if site is None or part is None:
        raise BusinessError(
            "part_not_found", "This site or part does not exist. Nothing was changed."
        )
    result = stock.part_movements(pool, site_id, part_id, page)
    context = {"site": site, "part": part, "result": result}
    return render(request, "stock_movements.html", context)


def change_page(request: Request, kind: str, typed: dict, errors=(), hint=None, status_code=200):
    """The same form for a receipt and an adjustment."""
    pool = get_pool(request)
    sites, parts = browse.list_sites(pool), browse.list_parts(pool)
    site = next((s for s in sites if str(s["id"]) == typed.get("site_id")), None)
    part = next((p for p in parts if str(p["id"]) == typed.get("part_id")), None)
    row = None
    if site and part:
        rows = stock.site_stock(pool, site["id"])
        row = next(r for r in rows if r["part_id"] == part["id"])
    context = {
        "kind": kind, "typed": typed, "errors": errors, "hint": hint,
        "sites": sites, "parts": parts, "site": site, "part": part, "row": row,
    }
    return render(request, "stock_change.html", context, status_code)


@router.get("/stock/receive")
def show_receive_page(request: Request):
    return change_page(request, "receive", {**request.query_params, "operation_key": uuid4()})


@router.get("/stock/adjust")
def show_adjust_page(request: Request):
    return change_page(request, "adjust", {**request.query_params, "operation_key": uuid4()})


def change_stock(request: Request, form: dict, kind: str, schema, service, done: str):
    try:
        data = schema.model_validate(form)
        already_done = service(
            get_pool(request), **data.model_dump(), author_id=current_user(request)["id"]
        )
    except ValidationError as error:
        hint = "Nothing was changed. Correct the form, then submit again."
        return change_page(request, kind, form, error_messages(error), hint, 422)
    except BusinessError as error:
        hint = NEXT_STEPS.get(error.code)
        return change_page(request, kind, form, [error.message], hint, 409)
    notice = f"already_{done}" if already_done else done
    return RedirectResponse(f"/stock?site_id={data.site_id}&notice={notice}", status_code=303)


@router.post("/stock/receive")
def receive(request: Request, form: dict = Depends(read_form)):
    return change_stock(request, form, "receive", Receipt, stock.receive, "received")


@router.post("/stock/adjust")
def adjust(request: Request, form: dict = Depends(read_form)):
    return change_stock(request, form, "adjust", Adjustment, stock.adjust, "adjusted")
