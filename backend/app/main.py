import logging

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError, OperationalError

from .api import auth, devices, excel, help, me, network, system, user_sites, users
from .db import engine

logger = logging.getLogger("api")
app = FastAPI(title="Wi-Fi Manager", docs_url=None, redoc_url=None, openapi_url=None)
v1 = APIRouter(prefix="/api/v1")
for m in (auth, devices, excel, help, me, network, system, user_sites, users):
    v1.include_router(m.router)
app.include_router(v1)

FRIENDLY = {"username": "Use 3 to 32 letters, numbers, dots or dashes.", "full_name": "Enter the full name.",
            "department": "Enter the department.", "password": "Use at least 8 characters.",
            "new": "The password is too short.", "new_password": "Use at least 12 characters.",
            "secret": "Use 16 to 64 letters and numbers.", "expires_on": "Enter a date from 2000 to 2099.",
            "starts_on": "Enter a date from 2000 to 2099.",
            "title": "Enter a title, up to 120 characters.", "body": "Write what to do."}


@app.middleware("http")
async def guard(request: Request, call_next):
    # A form on another website cannot set this header, so it cannot act for a signed-in admin.
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-requested-with") != "wifi-manager":
        return JSONResponse({"detail": "Request refused"}, 403)
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers.setdefault("Cache-Control", "no-store")
    return r


class BodyLimit:
    """Refuses large requests while they arrive, before sign-in is checked, so they cannot fill the memory."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = 6_000_000 if scope["path"] == "/api/v1/users-import" else 64_000
        parts, size, more = [], 0, True
        while more:
            m = await receive()
            if m["type"] != "http.request":
                return
            parts.append(m.get("body", b""))
            size, more = size + len(parts[-1]), m.get("more_body", False)
            if size > limit:
                return await JSONResponse({"detail": "The request is too large"}, 413,
                                          {"Connection": "close"})(scope, receive, send)
        body = iter([{"type": "http.request", "body": b"".join(parts), "more_body": False}])

        async def replay():
            return next(body, None) or await receive()
        await self.app(scope, replay, send)


app.add_middleware(BodyLimit)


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


@app.exception_handler(IntegrityError)
async def same_moment(_: Request, e: IntegrityError):
    return JSONResponse({"detail": "Someone else just changed the same thing. Reload and try again."}, 409)


@app.exception_handler(DataError)
@app.exception_handler(UnicodeError)
async def bad_text(_: Request, e: Exception):
    return JSONResponse({"detail": "The request holds characters that cannot be saved."}, 422)


@app.get("/health/live")
def live():
    return {"status": "ok"}


@app.get("/health/ready")
def ready():
    with engine().connect() as c:
        c.execute(text("select 1"))
    return {"status": "ok"}
