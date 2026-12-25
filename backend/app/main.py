import logging

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from .api import auth, me, network, system, users
from .db import engine

logger = logging.getLogger("api")
app = FastAPI(title="Wi-Fi Manager", docs_url=None, redoc_url=None, openapi_url=None)
v1 = APIRouter(prefix="/api/v1")
for m in (auth, me, network, system, users):
    v1.include_router(m.router)
app.include_router(v1)

FRIENDLY = {"username": "Use 3 to 32 letters, numbers, dots or dashes.", "full_name": "Enter the full name.",
            "department": "Enter the department.", "password": "Use at least 8 characters.",
            "new": "The password is too short.", "new_password": "Use at least 12 characters.",
            "secret": "Use 16 to 64 letters and numbers.", "expires_on": "Enter a date."}


@app.middleware("http")
async def guard(request: Request, call_next):
    # A form on another website cannot set this header, so it cannot act for a signed-in admin.
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-requested-with") != "wifi-manager":
        return JSONResponse({"detail": "Request refused"}, 403)
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers.setdefault("Cache-Control", "no-store")
    return r


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, e: RequestValidationError):
    """{"detail": {field: message}}, and never the value that was typed."""
    out = {}
    for x in e.errors():
        f = str(x["loc"][-1])
        own = x["msg"].removeprefix("Value error, ") if x["type"] == "value_error" else ""
        out[f] = own or FRIENDLY.get(f, "This value is not right.")
    return JSONResponse({"detail": out}, 422)


@app.exception_handler(OperationalError)
async def no_db(_: Request, e: OperationalError):
    logger.error("Database not reachable")
    return JSONResponse({"detail": "The database is not reachable. Try again in a minute."}, 503)


@app.get("/health/live")
def live():
    return {"status": "ok"}


@app.get("/health/ready")
def ready():
    with engine().connect() as c:
        c.execute(text("select 1"))
    return {"status": "ok"}
