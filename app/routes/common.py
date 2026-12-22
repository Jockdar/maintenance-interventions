"""Shared by all pages: form reading, current user, page rendering."""

from fastapi import Request

from app.services import browse
from app.templating import templates

USER_COOKIE = "current_user_id"


async def read_form(request: Request) -> dict:
    """The submitted form as a dictionary, before validation."""
    form = await request.form()
    return {name: value for name, value in form.items() if isinstance(value, str)}


def get_pool(request: Request):
    return request.app.state.pool


def get_reports(request: Request):
    """The MongoDB collection of the reports."""
    state = request.app.state
    return state.mongo[state.settings.mongo_db].reports


def select_user(request: Request, users: list[dict]) -> dict:
    """The user of the cookie, or the first user if the cookie is missing or unknown."""
    selected = request.cookies.get(USER_COOKIE)
    return next((user for user in users if str(user["id"]) == selected), users[0])


def current_user(request: Request) -> dict:
    return select_user(request, browse.list_users(get_pool(request)))


def render(request: Request, template: str, context: dict, status_code: int = 200):
    """Renders a page with the current user, who is visible everywhere."""
    users = browse.list_users(get_pool(request))
    return templates.TemplateResponse(
        request,
        template,
        {"users": users, "current_user": select_user(request, users), **context},
        status_code=status_code,
    )
