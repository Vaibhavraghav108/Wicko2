import asyncio
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import chains, waha
from app.admin import router as admin_router
from app.config import HOST, PORT, WEBHOOK_SECRET
from app.connect import router as connect_router
from app.database import get_custom_model, init_db
from app.security import local_only
from app.templating import templates
from app.webhook import router as webhook_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
# These log every request, including polling and the numbers in chat URLs.
for name in ("httpx", "httpx2"):
    logging.getLogger(name).setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


async def start_whatsapp():
    """Bring the WhatsApp session up once WAHA is reachable."""
    for _ in range(60):
        status = (await waha.get_session())["status"]
        if status == "STOPPED":
            try:
                await waha.start_session()
            except httpx.HTTPError as e:
                logger.warning("Could not start the WhatsApp session: %s", e)
            return
        if status != "UNREACHABLE":
            return
        await asyncio.sleep(2)
    logger.warning("WAHA did not become reachable")


@asynccontextmanager
async def lifespan(application: FastAPI):
    if not WEBHOOK_SECRET:
        logger.error("WEBHOOK_SECRET is not set, so no WhatsApp messages will be accepted. Run: python3 start.py")
    await init_db()
    chains.init_chains(model=await get_custom_model())
    background = [asyncio.create_task(start_whatsapp()), asyncio.create_task(chains.warm_up())]
    logger.info("WhatsApp Auto-Reply Agent started")
    yield
    for task in background:
        task.cancel()


app = FastAPI(title="WhatsApp Auto-Reply Agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.middleware("http")(local_only)
app.include_router(connect_router)
app.include_router(webhook_router)
app.include_router(admin_router)


@app.get("/health")
async def health():
    return {"app": "wicko2"}


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return templates.TemplateResponse(
            request,
            "errors/404.html",
            {"message": "The page you requested does not exist."},
            status_code=404,
        )
    from fastapi.exception_handlers import http_exception_handler as default_handler
    return await default_handler(request, exc)


@app.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    logger.exception("Unhandled exception: %s", exc)
    return templates.TemplateResponse(
        request,
        "errors/500.html",
        {"message": "An unexpected error occurred. Please try again in a few moments."},
        status_code=500,
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=HOST, port=PORT, access_log=False)
