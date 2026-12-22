import logging
import time
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .routes import chat, staff, webhooks
from .settings import check_startup
from .text import clean

check_startup()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("desk")

app = FastAPI(title="AI service desk (demo)")
for r in (webhooks.router, chat.router, staff.public, staff.router):
    app.include_router(r)


MAX_BODY = 15_000_000  # the largest thing we accept is a 2 MB photo


class BodyLimit:
    """Counts the bytes as they arrive, because a sender can leave out or invent the Content-Length."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        size = 0

        async def counted():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_BODY:
                raise HTTPException(413, "This request is too large.")
            return message
        await self.app(scope, counted, send)


app.add_middleware(BodyLimit)


@app.middleware("http")
async def request_id(request: Request, call_next):
    rid, start = uuid.uuid4().hex[:8], time.monotonic()
    response = await call_next(request)
    response.headers["X-Request-Id"] = rid
    if request.method != "GET" or response.status_code >= 400:  # polling would drown the log
        # The route, not the path: a job link's token must not end up in the log.
        route = getattr(request.scope.get("route"), "path", "-")
        log.info("rid=%s %s %s %s %dms", rid, request.method, route, response.status_code,
                 (time.monotonic() - start) * 1000)
    return response


@app.exception_handler(RequestValidationError)
def invalid(request: Request, e: RequestValidationError):
    """Say what is wrong without sending the visitor's data back: FastAPI's own answer repeats a 10 MB photo."""
    problems = {str(p["loc"][-1]): p["msg"].removeprefix("Value error, ") for p in e.errors()}
    if "photo" in problems:
        problems["photo"] = "The photo is too large. The limit is 2 MB."
    detail = " ".join(v if k == "photo" else f"{k}: {v}." for k, v in problems.items())
    return JSONResponse({"detail": clean(detail)[:500]}, 422)


@app.get("/healthz")
def health():
    return {"ok": True}
