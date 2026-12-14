"""First page people see: link WhatsApp by scanning a QR code."""
import logging

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app import waha
from app.templating import templates
from app.webhook import cancel_all_replies

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/")
async def home():
    connected = (await waha.get_session())["status"] == "WORKING"
    return RedirectResponse(url="/admin/" if connected else "/connect")


@router.get("/connect", response_class=HTMLResponse)
async def connect_page(request: Request):
    return templates.TemplateResponse(
        request, "connect.html", {"error": request.query_params.get("error")},
    )


@router.get("/connect/status")
async def connect_status():
    session = await waha.get_session()
    if session["status"] == "STOPPED":
        try:
            await waha.start_session()
            session["status"] = "STARTING"
        except httpx.HTTPError as e:
            logger.warning("Could not start the WhatsApp session: %s", e)
    return {"status": session["status"]}


@router.get("/connect/qr.png")
async def connect_qr():
    image = await waha.get_qr()
    if not image:
        return Response(status_code=404)
    return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/connect/restart")
async def connect_restart():
    try:
        await waha.restart_session()
    except httpx.HTTPError as e:
        logger.error("Could not restart the WhatsApp session: %s", e)
        return RedirectResponse(url="/connect?error=Could+not+get+a+new+code.+Try+again.", status_code=303)
    return RedirectResponse(url="/connect", status_code=303)


@router.post("/connect/logout")
async def connect_logout():
    cancel_all_replies()
    try:
        await waha.logout_session()
    except httpx.HTTPError as e:
        logger.error("Could not disconnect: %s", e)
        return RedirectResponse(url="/admin/?error=Could+not+disconnect.+Try+again.", status_code=303)
    return RedirectResponse(url="/connect", status_code=303)
