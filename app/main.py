import logging
from contextlib import asynccontextmanager
import jinja2
from fastapi import FastAPI, Request
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.database import init_db, get_contact_by_number, get_custom_model
from app.chains import init_chains
from app.webhook import router as webhook_router
from app.admin import router as admin_router
from app.config import HOST, PORT, MY_NUMBER

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI):
    logger.info("Initializing database...")
    await init_db()
    logger.info("Initializing LangChain chains...")
    custom_model = await get_custom_model()
    if custom_model:
        logger.info("Using custom model from database: %s", custom_model)
    init_chains(model=custom_model)

    if MY_NUMBER:
        contact = await get_contact_by_number(MY_NUMBER)
        if not contact or not contact.get("whitelisted"):
            logger.warning(
                "MY_NUMBER (%s) is not whitelisted in the database — "
                "the kill switch keyword will never reach process_incoming "
                "because webhook() drops non-whitelisted senders first. "
                "Add it via seed_whitelist.sql or directly in Postgres.",
                MY_NUMBER,
            )

    logger.info("WhatsApp Auto-Reply Agent started")
    yield
    logger.info("Shutting down...")


jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader("templates"),
    cache_size=0,
)
templates = Jinja2Templates(env=jinja_env)

app = FastAPI(title="WhatsApp Auto-Reply Agent", lifespan=lifespan)
app.include_router(webhook_router)
app.include_router(admin_router)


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
    uvicorn.run("app.main:app", host=HOST, port=PORT, reload=True)
