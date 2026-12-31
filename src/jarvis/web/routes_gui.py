"""Authenticated REST routes for autonomous GUI state and direct user actions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

if TYPE_CHECKING:
    from jarvis.web.server import WebControlServer


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def build_gui_routes(panel: WebControlServer) -> list[Route]:
    """Build authenticated `/api/gui/state` and `/api/gui/action` endpoints."""

    async def get_gui_state(_request: Request) -> Response:
        return JSONResponse(panel.gui_controller.get_state())

    async def post_gui_action(request: Request) -> Response:
        body = await _json_body(request)
        res = await panel.gui_controller.handle_user_action(body)
        ok = bool(res.get("ok", False))
        status_code = 200 if ok else 400
        payload = {**res, "ok": ok, "state": panel.gui_controller.get_state()}
        return JSONResponse(payload, status_code=status_code)

    return [
        Route("/api/gui/state", get_gui_state, methods=["GET"]),
        Route("/api/gui/action", post_gui_action, methods=["POST"]),
    ]


__all__ = ["build_gui_routes"]
