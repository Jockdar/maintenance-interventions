"""Reports page: search in the reports."""

from urllib.parse import urlencode

from fastapi import APIRouter, Request
from pydantic import ValidationError

from app.routes.common import get_pool, get_reports, render
from app.schemas.messages import error_messages
from app.schemas.report_filters import ReportFilters
from app.services import browse
from app.services.errors import BusinessError

router = APIRouter()

INVALID_FILTER = "The list was not loaded. Correct the filter, or clear the filters."
NEXT_STEPS = {
    "reports_unavailable": "Wait a moment, then load this page again. "
    "The other pages still work.",
}


@router.get("/reports")
def reports_page(request: Request):
    pool = get_pool(request)
    errors, hint, status_code = [], None, 200
    result, values = {"rows": [], "page": 1, "has_next": False}, {}
    try:
        filters = ReportFilters.model_validate(dict(request.query_params))
        values = filters.model_dump(exclude_none=True, exclude={"page"})
        result = browse.search_reports(pool, get_reports(request), values, filters.page)
    except ValidationError as error:
        errors, hint, status_code = error_messages(error), INVALID_FILTER, 422
    except BusinessError as error:
        errors, hint, status_code = [error.message], NEXT_STEPS[error.code], 503

    def page_url(page: int) -> str:
        return "/reports?" + urlencode({**values, "page": page})

    context = {
        "errors": errors,
        "hint": hint,
        "result": result,
        "values": values,
        "typed": dict(request.query_params),
        "sites": browse.list_sites(pool),
        "first_url": page_url(1),
        "previous_url": page_url(result["page"] - 1) if result["page"] > 1 else None,
        "next_url": page_url(result["page"] + 1) if result["has_next"] else None,
    }
    return render(request, "reports.html", context, status_code)
