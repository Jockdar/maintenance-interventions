"""Imports page: upload, result of a run, previous runs."""

import re
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import UploadFile

from app.routes.common import current_user, get_pool, render
from app.schemas.import_files import KIND_OF_EXTENSION, MAX_FILE_SIZE
from app.schemas.interventions import Id
from app.services import imports

router = APIRouter()


async def read_upload(request: Request) -> tuple[str, bytes]:
    """Name and content of the uploaded file. The name is empty if no file was chosen."""
    file = (await request.form()).get("file")
    if not isinstance(file, UploadFile) or not file.filename:
        return "", b""
    # Keep only the name, without its folder and without unprintable characters.
    name = re.split(r"[/\\]", file.filename)[-1]
    name = "".join(character for character in name if character.isprintable())[-200:]
    # One byte more than the limit is enough to know that the file is too large.
    return name, await file.read(MAX_FILE_SIZE + 1)


def imports_page(request: Request, errors: list[str], status_code: int = 200):
    context = {"errors": errors, "runs": imports.list_runs(get_pool(request))}
    return render(request, "imports.html", context, status_code)


@router.get("/imports")
def show_imports_page(request: Request):
    return imports_page(request, errors=[])


@router.post("/imports")
def upload(request: Request, file: tuple[str, bytes] = Depends(read_upload)):
    filename, content = file
    if not filename:
        return imports_page(request, ["No file was chosen."], 422)
    kind = KIND_OF_EXTENSION.get(PurePosixPath(filename).suffix.lower())
    if kind is None:
        return imports_page(request, [f"{filename} is not a .json or .xml file."], 422)
    run_id = imports.import_file(
        get_pool(request),
        kind=kind,
        filename=filename,
        content=content,
        author_id=current_user(request)["id"],
    )
    return RedirectResponse(f"/imports/{run_id}", status_code=303)


@router.get("/imports/{run_id}")
def show_run_page(request: Request, run_id: Id):
    return render(request, "import_run.html", imports.get_run(get_pool(request), run_id))
