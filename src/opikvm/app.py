from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .api import access, common, control, onboarding

app = FastAPI(title="Orange Pi KVM", docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Pydantic's default error includes input objects, including submitted secrets.
    return JSONResponse({'detail': 'Invalid request fields'}, status_code=422)


app.middleware('http')(access.authentication_boundary)
app.include_router(onboarding.router)
app.include_router(control.router)
app.include_router(common.router)