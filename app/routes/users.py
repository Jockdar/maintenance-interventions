"""Current user selector."""

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse

from app.routes.common import USER_COOKIE, get_pool, read_form
from app.services import browse

router = APIRouter()


@router.post("/current-user")
def change_current_user(request: Request, form: dict = Depends(read_form)):
    known_ids = {str(user["id"]) for user in browse.list_users(get_pool(request))}
    is_known = form.get("user_id") in known_ids

    if "HX-Request" in request.headers:
        # HTMX: the page stays as it is, with everything already typed in its forms.
        # On an error status, the page reloads and shows the real current user.
        response = Response(status_code=204 if is_known else 400)
    else:
        # Without JavaScript. Only a path of this application: never another site.
        next_page = form.get("next", "/")
        if not next_page.startswith("/") or next_page.startswith("//") or "\\" in next_page:
            next_page = "/"
        response = RedirectResponse(next_page, status_code=303)

    if is_known:
        response.set_cookie(USER_COOKIE, form["user_id"], httponly=True, samesite="lax")
    return response
