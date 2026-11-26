from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.errors import ApiError, InvalidPayloadError

app = FastAPI(title="Redline Search API", version="0.1.0")

@app.exception_handler(ApiError)
async def handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Replace FastAPI's default 422 {"detail": [...]} with our error shape.
    err = InvalidPayloadError(
        "Request body is invalid",
        details={"issues": jsonable_encoder(exc.errors())},
    )
    return JSONResponse(status_code=err.status_code, content=err.to_dict())


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}