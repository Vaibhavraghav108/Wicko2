"""Keeps the panel private to this computer.

The server has to listen on every interface, because on Linux the WAHA
container reaches it through the Docker bridge. So access is decided per
request: webhooks prove themselves with a secret, everything else must come
from this computer.
"""
from ipaddress import ip_address
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import PlainTextResponse

LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}


def is_local_client(host: str | None) -> bool:
    try:
        address = ip_address(host or "")
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    return (mapped or address).is_loopback


def is_local_url(url: str) -> bool:
    try:
        return urlsplit(url).hostname in LOCAL_NAMES
    except ValueError:
        return False


async def local_only(request: Request, call_next):
    if request.url.path in ("/webhook", "/webhook/wicko2"):
        return await call_next(request)

    client = request.client.host if request.client else None
    origin = request.headers.get("origin")
    allowed = (
        is_local_client(client)
        # A website could point its own domain at 127.0.0.1 (DNS rebinding).
        and is_local_url(f"http://{request.headers.get('host', '')}")
        # Another website must not be able to submit our forms.
        and (origin is None or is_local_url(origin))
        and request.headers.get("sec-fetch-site") != "cross-site"
    )
    if not allowed:
        return PlainTextResponse("This panel only opens on the computer it runs on.", status_code=403)
    return await call_next(request)
