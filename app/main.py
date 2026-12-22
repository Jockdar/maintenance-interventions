"""FastAPI application."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.config import load_settings
from app.db import mongo, postgres
from app.routes import closure, health, imports, interventions, reference, reports, stock, users
from app.routes.common import render
from app.services.errors import BusinessError
from app.templating import templates


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    app.state.settings = settings
    app.state.pool = postgres.create_pool(settings.database_url)
    app.state.pool.open()
    app.state.mongo = mongo.create_client(settings.mongo_url)
    yield
    app.state.pool.close()
    app.state.mongo.close()


app = FastAPI(title="Maintenance Intervention Management", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"))
app.include_router(health.router)
app.include_router(users.router)
app.include_router(interventions.router)
app.include_router(closure.router)
app.include_router(reports.router)
app.include_router(stock.router)
app.include_router(imports.router)
app.include_router(reference.router)


# Error pages: the user never sees a technical message.


@app.exception_handler(BusinessError)
def business_error(request: Request, error: BusinessError):
    status_code = 404 if error.code.endswith("_not_found") else 409
    return render(request, "error.html", {"message": error.message}, status_code)


@app.exception_handler(RequestValidationError)
def invalid_address(request: Request, error: RequestValidationError):
    """The only input that FastAPI validates itself is the ID in the address."""
    return render(request, "error.html", {"message": "This page does not exist."}, 404)


@app.exception_handler(HTTPException)
def http_error(request: Request, error: HTTPException):
    message = (
        "This page does not exist."
        if error.status_code == 404
        else "This request is not accepted here. Nothing was changed."
    )
    return render(request, "error.html", {"message": message}, error.status_code)


@app.exception_handler(Exception)
def unexpected_error(request: Request, error: Exception):
    """The details go to the server log. No database access: it may be the cause."""
    message = "The operation could not be completed. Check the current state, then try again."
    return templates.TemplateResponse(
        request, "error.html", {"message": message}, status_code=500
    )
