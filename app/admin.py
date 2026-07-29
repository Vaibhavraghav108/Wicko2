import logging
from urllib.parse import quote
import jinja2
from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.database import (
    get_contact,
    fetch_all_contacts,
    add_contact,
    set_whitelisted,
    fetch_pending_escalations,
    fetch_recent_resolved_escalations,
    get_escalation,
    resolve_escalation,
    get_dashboard_stats,
    is_paused,
    set_paused,
    save_message,
    get_custom_model,
    set_custom_model,
)
from app.utils import send_via_waha
import app.chains as chains

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader("templates"),
    cache_size=0,
)
templates = Jinja2Templates(env=jinja_env)


@router.get("/", response_class=HTMLResponse)
async def admin_dashboard(request: Request):
    try:
        stats = await get_dashboard_stats()
    except Exception as e:
        logger.error("Failed to load dashboard stats: %s", e)
        return templates.TemplateResponse(
            request,
            "errors/500.html",
            {"message": "Unable to load dashboard. Please try again in a few moments."},
            status_code=500,
        )
    return templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        {"stats": stats},
    )


@router.get("/contacts", response_class=HTMLResponse)
async def admin_contacts(request: Request):
    try:
        contacts = await fetch_all_contacts()
    except Exception as e:
        logger.error("Failed to load contacts: %s", e)
        return templates.TemplateResponse(
            request,
            "errors/500.html",
            {"message": "Unable to load contacts. Please try again in a few moments."},
            status_code=500,
        )
    return templates.TemplateResponse(
        request,
        "admin/contacts.html",
        {
            "contacts": contacts,
            "success": request.query_params.get("success"),
            "error": request.query_params.get("error"),
        },
    )


@router.post("/contacts/add")
async def admin_add_contact(
    request: Request,
    wa_number: str = Form(...),
    name: str = Form(""),
):
    if not wa_number.strip():
        return RedirectResponse(url="/admin/contacts?error=Phone+number+is+required", status_code=303)
    try:
        contact = await add_contact(wa_number.strip(), name.strip() or None)
        logger.info("Admin added contact %s (%s)", contact["wa_number"], contact["name"])
        return RedirectResponse(url="/admin/contacts?success=Contact+added", status_code=303)
    except Exception as e:
        logger.error("Failed to add contact: %s", e)
        return RedirectResponse(url=f"/admin/contacts?error={quote(str(e))}", status_code=303)


@router.post("/contacts/{contact_id}/toggle-whitelist")
async def admin_toggle_whitelist(contact_id: int):
    try:
        contact = await get_contact(contact_id)
        if not contact:
            return RedirectResponse(url="/admin/contacts?error=Contact+not+found", status_code=303)
        await set_whitelisted(contact_id, not contact["whitelisted"])
        new_state = "whitelisted" if not contact["whitelisted"] else "unlisted"
        logger.info("Admin toggled contact %d to %s", contact_id, new_state)
        return RedirectResponse(url=f"/admin/contacts?success=Contact+{new_state}", status_code=303)
    except Exception as e:
        logger.error("Failed to toggle whitelist: %s", e)
        return RedirectResponse(url=f"/admin/contacts?error={quote(str(e))}", status_code=303)


@router.get("/escalations", response_class=HTMLResponse)
async def admin_escalations(request: Request):
    try:
        pending = await fetch_pending_escalations()
        resolved = await fetch_recent_resolved_escalations()
    except Exception as e:
        logger.error("Failed to load escalations: %s", e)
        return templates.TemplateResponse(
            request,
            "errors/500.html",
            {"message": "Unable to load escalations. Please try again in a few moments."},
            status_code=500,
        )
    return templates.TemplateResponse(
        request,
        "admin/escalations.html",
        {
            "pending_escalations": pending,
            "resolved_escalations": resolved,
            "success": request.query_params.get("success"),
            "error": request.query_params.get("error"),
        },
    )


@router.get("/escalations/{escalation_id}", response_class=HTMLResponse)
async def admin_escalation_detail(request: Request, escalation_id: int):
    try:
        escalation = await get_escalation(escalation_id)
    except Exception as e:
        logger.error("Failed to load escalation %d: %s", escalation_id, e)
        return templates.TemplateResponse(
            request,
            "errors/500.html",
            {"message": "Unable to load escalation details. Please try again in a few moments."},
            status_code=500,
        )
    if not escalation:
        return templates.TemplateResponse(
            request,
            "errors/404.html",
            {"message": "Escalation not found."},
            status_code=404,
        )
    return templates.TemplateResponse(
        request,
        "admin/escalation_detail.html",
        {
            "escalation": escalation,
            "success": request.query_params.get("success"),
            "error": request.query_params.get("error"),
        },
    )


@router.post("/escalations/{escalation_id}/resolve")
async def admin_resolve_escalation(escalation_id: int, action: str = Form(...)):
    if action not in ("approved", "rejected"):
        return RedirectResponse(url=f"/admin/escalations/{escalation_id}?error=Invalid+action", status_code=303)
    try:
        escalation = await get_escalation(escalation_id)
        if not escalation:
            return RedirectResponse(url="/admin/escalations?error=Escalation+not+found", status_code=303)

        if action == "approved" and escalation.get("draft_reply"):
            wa_number = escalation["wa_number"]
            draft = escalation["draft_reply"]
            success = await send_via_waha(wa_number, draft)
            if not success:
                logger.error("WAHA send failed for approved escalation %d", escalation_id)
                return RedirectResponse(
                    url=f"/admin/escalations/{escalation_id}?error=Failed+to+send+WhatsApp+message.+Escalation+remains+pending.",
                    status_code=303,
                )
            await save_message(escalation["contact_id"], "assistant", draft)
            logger.info("Sent approved escalation %d reply to %s", escalation_id, wa_number)

        await resolve_escalation(escalation_id, action)
        logger.info("Admin %s escalation %d", action, escalation_id)
        return RedirectResponse(url=f"/admin/escalations?success=Escalation+{action}", status_code=303)
    except Exception as e:
        logger.error("Failed to resolve escalation %d: %s", escalation_id, e)
        return RedirectResponse(url=f"/admin/escalations/{escalation_id}?error={quote(str(e))}", status_code=303)


@router.get("/kill-switch", response_class=HTMLResponse)
async def admin_kill_switch(request: Request):
    try:
        paused = await is_paused()
    except Exception as e:
        logger.error("Failed to check kill switch: %s", e)
        return templates.TemplateResponse(
            request,
            "errors/500.html",
            {"message": "Unable to load kill switch status. Please try again in a few moments."},
            status_code=500,
        )
    from app.config import KILL_SWITCH_KEYWORD, KILL_SWITCH_RESUME_KEYWORD
    return templates.TemplateResponse(
        request,
        "admin/kill_switch.html",
        {
            "paused": paused,
            "kill_switch_keyword": KILL_SWITCH_KEYWORD,
            "kill_switch_resume_keyword": KILL_SWITCH_RESUME_KEYWORD,
            "success": request.query_params.get("success"),
            "error": request.query_params.get("error"),
        },
    )


@router.post("/kill-switch/toggle")
async def admin_toggle_kill_switch():
    try:
        paused = await is_paused()
        await set_paused(not paused)
        new_state = "paused" if not paused else "resumed"
        logger.info("Admin toggled kill switch: bot %s", new_state)
        return RedirectResponse(url=f"/admin/kill-switch?success=Bot+{new_state}", status_code=303)
    except Exception as e:
        logger.error("Failed to toggle kill switch: %s", e)
        return RedirectResponse(url=f"/admin/kill-switch?error={quote(str(e))}", status_code=303)


@router.get("/settings", response_class=HTMLResponse)
async def admin_settings(request: Request):
    from app.config import (
        WAHA_BASE_URL, WAHA_SESSION, OLLAMA_BASE_URL, OLLAMA_MODEL,
        MY_NUMBER, RATE_LIMIT_PER_HOUR, MAX_HISTORY, KILL_SWITCH_KEYWORD,
        KILL_SWITCH_RESUME_KEYWORD, HOST, PORT, STYLE_EXAMPLES_PATH,
        LONG_PAUSE_PROBABILITY, LONG_PAUSE_MIN_SECONDS, LONG_PAUSE_MAX_SECONDS,
    )
    custom_model = await get_custom_model()
    settings_list = [
        ("WAHA_BASE_URL", WAHA_BASE_URL),
        ("WAHA_SESSION", WAHA_SESSION),
        ("OLLAMA_BASE_URL", OLLAMA_BASE_URL),
        ("OLLAMA_MODEL", custom_model or OLLAMA_MODEL),
        ("MY_NUMBER", MY_NUMBER or "(not set)"),
        ("RATE_LIMIT_PER_HOUR", str(RATE_LIMIT_PER_HOUR)),
        ("MAX_HISTORY", str(MAX_HISTORY)),
        ("KILL_SWITCH_KEYWORD", KILL_SWITCH_KEYWORD),
        ("KILL_SWITCH_RESUME_KEYWORD", KILL_SWITCH_RESUME_KEYWORD),
        ("HOST", HOST),
        ("PORT", str(PORT)),
        ("STYLE_EXAMPLES_PATH", STYLE_EXAMPLES_PATH),
        ("LONG_PAUSE_PROBABILITY", str(LONG_PAUSE_PROBABILITY)),
        ("LONG_PAUSE_MIN_SECONDS", str(LONG_PAUSE_MIN_SECONDS)),
        ("LONG_PAUSE_MAX_SECONDS", str(LONG_PAUSE_MAX_SECONDS)),
    ]
    return templates.TemplateResponse(
        request,
        "admin/settings.html",
        {
            "settings": settings_list,
            "current_model": custom_model or OLLAMA_MODEL,
            "success": request.query_params.get("success"),
            "error": request.query_params.get("error"),
        },
    )


@router.post("/settings/model")
async def admin_update_model(request: Request, model: str = Form(...)):
    if not model.strip():
        return RedirectResponse(url="/admin/settings?error=Model+name+is+required", status_code=303)
    try:
        await set_custom_model(model.strip())
        chains.init_chains(model=model.strip())
        logger.info("Admin switched model to %s", model.strip())
        return RedirectResponse(url="/admin/settings?success=Model+switched+to+" + quote(model.strip()), status_code=303)
    except Exception as e:
        logger.error("Failed to switch model: %s", e)
        return RedirectResponse(url=f"/admin/settings?error={quote(str(e))}", status_code=303)
