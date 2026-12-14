import logging
import re
from urllib.parse import quote
from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse

from app import chains, waha
from app.database import (
    clear_style_samples,
    count_style_samples,
    get_reply_language,
    reopen_escalation,
    set_reply_language,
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
from app.style import learn_from_history
from app.templating import templates
from app.webhook import cancel_all_replies, cancel_reply

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

@router.get("/", response_class=HTMLResponse)
async def admin_dashboard(request: Request):
    try:
        stats = await get_dashboard_stats()
        session = await waha.get_session()
        paused = await is_paused()
        samples = await count_style_samples()
        model_ready = await chains.model_available(await get_custom_model())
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
        {
            "stats": stats,
            "connected": session["status"] == "WORKING",
            "me": session.get("me") or {},
            "paused": paused,
            "samples": samples,
            "model_ready": model_ready,
            "success": request.query_params.get("success"),
            "error": request.query_params.get("error"),
        },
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
    number = re.sub(r"\D", "", wa_number)
    if not 8 <= len(number) <= 15:
        return RedirectResponse(
            url="/admin/contacts?error=Enter+the+full+number+with+country+code,+like+919876543210",
            status_code=303,
        )
    try:
        contact = await add_contact(number, name.strip() or None)
        logger.info("Admin added contact %s (%s)", contact["wa_number"], contact["name"])
        return RedirectResponse(url="/admin/contacts?success=The+bot+can+now+reply+to+this+contact", status_code=303)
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
        new_state = "allowed" if not contact["whitelisted"] else "blocked"
        if contact["whitelisted"]:
            cancel_reply(contact_id)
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
async def admin_resolve_escalation(
    escalation_id: int,
    action: str = Form(...),
    reply: str = Form(""),
):
    detail_url = f"/admin/escalations/{escalation_id}"
    if action not in ("approved", "rejected"):
        return RedirectResponse(url=f"{detail_url}?error=Invalid+action", status_code=303)
    reply = reply.strip()
    if action == "approved" and not reply:
        return RedirectResponse(url=f"{detail_url}?error=Write+a+reply+first", status_code=303)
    try:
        escalation = await get_escalation(escalation_id)
        if not escalation:
            return RedirectResponse(url="/admin/escalations?error=Escalation+not+found", status_code=303)
        # Claim it before sending, so a double click cannot send twice.
        if not await resolve_escalation(escalation_id, action):
            return RedirectResponse(url="/admin/escalations?error=Already+handled", status_code=303)

        if action == "approved":
            if not await waha.send_text(escalation["wa_number"], reply):
                await reopen_escalation(escalation_id)
                return RedirectResponse(
                    url=f"{detail_url}?error=WhatsApp+did+not+accept+the+message.+It+is+still+pending.",
                    status_code=303,
                )
            # Approved by the owner, so it does not count towards the bot's limits.
            await save_message(escalation["contact_id"], "assistant", reply, source="approved")

        logger.info("Admin %s escalation %d", action, escalation_id)
        message = "Reply+sent" if action == "approved" else "Dismissed"
        return RedirectResponse(url=f"/admin/escalations?success={message}", status_code=303)
    except Exception as e:
        logger.error("Failed to resolve escalation %d: %s", escalation_id, e)
        return RedirectResponse(url=f"{detail_url}?error={quote(str(e))}", status_code=303)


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
        if not paused:
            cancel_all_replies()
        new_state = "paused" if not paused else "resumed"
        logger.info("Admin toggled kill switch: bot %s", new_state)
        return RedirectResponse(url=f"/admin/kill-switch?success=Bot+{new_state}", status_code=303)
    except Exception as e:
        logger.error("Failed to toggle kill switch: %s", e)
        return RedirectResponse(url=f"/admin/kill-switch?error={quote(str(e))}", status_code=303)


@router.get("/style", response_class=HTMLResponse)
async def admin_style(request: Request):
    return templates.TemplateResponse(
        request,
        "admin/style.html",
        {
            "samples": await count_style_samples(),
            "language": await get_reply_language(),
            "success": request.query_params.get("success"),
            "error": request.query_params.get("error"),
        },
    )


@router.post("/style/learn")
async def admin_learn_style():
    if (await waha.get_session())["status"] != "WORKING":
        return RedirectResponse(url="/admin/style?error=Connect+WhatsApp+first", status_code=303)
    added, failed = await learn_from_history()
    result = f"success=Learned+{added}+new+examples"
    if failed:
        result += f"&error=Could+not+read+{failed}+chats"
    return RedirectResponse(url=f"/admin/style?{result}", status_code=303)


@router.post("/style/clear")
async def admin_clear_style():
    await clear_style_samples()
    return RedirectResponse(url="/admin/style?success=Learned+examples+deleted", status_code=303)


@router.post("/style/language")
async def admin_reply_language(language: str = Form(...)):
    if language not in ("english", "match"):
        return RedirectResponse(url="/admin/style?error=Unknown+language+option", status_code=303)
    await set_reply_language(language)
    return RedirectResponse(url="/admin/style?success=Saved", status_code=303)


@router.get("/settings", response_class=HTMLResponse)
async def admin_settings(request: Request):
    from app import config

    model = await get_custom_model() or config.OLLAMA_MODEL
    names = (
        "REPLY_WAIT_SECONDS", "OWNER_TAKEOVER_MINUTES", "RATE_LIMIT_PER_HOUR", "DAILY_REPLY_LIMIT",
        "MAX_MESSAGE_AGE_SECONDS", "MAX_HISTORY", "MY_NUMBER", "KILL_SWITCH_KEYWORD",
        "KILL_SWITCH_RESUME_KEYWORD", "OLLAMA_KEEP_ALIVE", "OLLAMA_BASE_URL", "WAHA_BASE_URL",
        "WAHA_SESSION", "PORT",
    )
    settings = [(name, getattr(config, name)) for name in names]
    return templates.TemplateResponse(
        request,
        "admin/settings.html",
        {
            "settings": [(n, "(not set)" if v is None else v) for n, v in settings],
            "current_model": model,
            "success": request.query_params.get("success"),
            "error": request.query_params.get("error"),
        },
    )


@router.post("/settings/model")
async def admin_update_model(model: str = Form(...)):
    model = model.strip()
    # Switching to a model that is not installed would break every reply.
    if not await chains.model_available(model):
        error = quote(f"{model or 'That model'} is not installed. Run: ollama pull {model}")
        return RedirectResponse(url=f"/admin/settings?error={error}", status_code=303)
    await set_custom_model(model)
    chains.init_chains(model=model)
    logger.info("Admin switched model to %s", model)
    return RedirectResponse(url="/admin/settings?success=Model+switched+to+" + quote(model), status_code=303)
