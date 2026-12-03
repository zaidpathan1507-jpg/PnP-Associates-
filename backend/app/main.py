from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from app.api.v1.router import api_router
from app.core.config import get_settings

settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0", description="Internal audit and surveillance management API foundation.")
app.include_router(api_router, prefix="/api/v1")


@app.exception_handler(OperationalError)
async def database_unavailable(_: Request, _error: OperationalError):
    return JSONResponse(status_code=503, content={"detail": "The database is temporarily unavailable. Try again shortly."})


@app.middleware("http")
async def private_api_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, exc: RequestValidationError):
    # Validation errors must not echo supplied passwords or other request data.
    errors = [{"field": str(error["loc"][-1]), "message": error["msg"]} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": "Check the submitted fields.", "errors": errors})
