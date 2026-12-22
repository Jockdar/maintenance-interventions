"""Health page: confirms that both databases answer."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.db import mongo, postgres
from app.templating import templates

router = APIRouter()


@router.get("/health", response_class=HTMLResponse)
def health(request: Request):
    databases = {
        "PostgreSQL": postgres.is_available(request.app.state.pool),
        "MongoDB": mongo.is_available(request.app.state.mongo),
    }
    return templates.TemplateResponse(
        request,
        "health.html",
        {"databases": databases},
        status_code=200 if all(databases.values()) else 503,
    )
