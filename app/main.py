from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.ask import router as ask_router
from app.api.documents import router as documents_router
from app.api.search import router as search_router
from app.api.suggestions import router as suggestions_router
from app.errors import ApiError, InvalidPayloadError
from app.ui import mount_ui

app = FastAPI(title="Redline Search API", version="0.1.0")
app.include_router(documents_router)
app.include_router(search_router)
app.include_router(suggestions_router)
app.include_router(ask_router)

UI_MOUNTED = mount_ui(app)


@app.exception_handler(ApiError)
async def handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Replace FastAPI's default 422 {"detail": [...]} with our error shape.
    # Drop each issue's "input": it echoes what was sent, which for a missing
    # field is the whole request body (10MB back for one typo).
    issues = [{k: v for k, v in e.items() if k != "input"} for e in exc.errors()]
    err = InvalidPayloadError(
        "Request is invalid",
        details={"issues": jsonable_encoder(issues)},
    )
    return JSONResponse(status_code=err.status_code, content=err.to_dict())


HTTP_ERROR_CODES = {404: "ROUTE_NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    # Framework-level errors (unknown route, wrong method) in our error shape too.
    body = {
        "error": str(exc.detail),
        "code": exc.status_code,
        "errorCode": HTTP_ERROR_CODES.get(exc.status_code, "HTTP_ERROR"),
    }
    return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/ui/" if UI_MOUNTED else "/docs")
