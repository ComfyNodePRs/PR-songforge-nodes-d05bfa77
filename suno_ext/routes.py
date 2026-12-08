"""Small HTTP routes on ComfyUI's own server, so sign-in doesn't block the queue.

POST /suno/sign_in   starts a browser sign-in in the background and returns {"auth_url"}
                     (or {"signed_in": true} when a working token is already saved).
GET  /suno/status    sign-in status (never tokens).
"""

from __future__ import annotations

import threading
from typing import Any

from . import oauth

_state: dict[str, Any] = {"running": False, "error": None}
_lock = threading.Lock()


def status_payload() -> dict[str, Any]:
    st = oauth.status()
    return {"signed_in": st["signed_in"], "expires_at": st["expires_at"], "sign_in_running": _state["running"],
            "last_error": _state["error"]}


def begin_sign_in(force: bool = False, starter=oauth.start_login) -> dict[str, Any]:
    """Start a login whose wait runs in a thread; return the link for the browser."""
    from .mcp_client import reset_shared_client
    if not force:
        try:
            oauth.access_token()
            return {"signed_in": True}
        except Exception:
            pass
    with _lock:
        if _state["running"]:
            return {"error": "A sign-in is already waiting in the browser."}
        attempt = starter(open_browser=False)  # the browser tab is opened by the page itself
        _state.update(running=True, error=None)

    def wait():
        try:
            attempt.wait(600)
            reset_shared_client()
        except Exception as exc:  # message is safe (AuthError never holds tokens)
            _state["error"] = str(exc)
        finally:
            _state["running"] = False

    threading.Thread(target=wait, daemon=True, name="suno-sign-in").start()
    return {"auth_url": attempt.auth_url}


def register() -> None:
    try:
        from aiohttp import web
        from server import PromptServer  # type: ignore
    except Exception:
        return  # not running inside ComfyUI
    routes = PromptServer.instance.routes

    @routes.post("/suno/sign_in")
    async def _sign_in(request):  # noqa: ANN001
        try:
            body = await request.json()
        except Exception:
            body = {}
        try:
            return web.json_response(begin_sign_in(force=bool(body.get("force"))))
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=500)

    @routes.get("/suno/status")
    async def _status(request):  # noqa: ANN001
        return web.json_response(status_payload())
