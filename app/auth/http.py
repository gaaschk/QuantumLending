"""Apply request size bounds and prevent API responses from being cached."""

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.auth.dependencies import route_path

_CREDENTIAL_PATHS = frozenset({"/api/v1/auth/login", "/api/v1/auth/accept-invitation"})
_MAX_CREDENTIAL_BODY = 8192


class AuthHTTPPolicy:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not route_path(scope).startswith("/api/"):
            await self.app(scope, receive, send)
            return

        async def send_api(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["cache-control"] = "no-store"
            await send(message)

        if scope["method"] == "POST" and route_path(scope) in _CREDENTIAL_PATHS:
            headers = Headers(scope=scope)
            content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                response = JSONResponse({"detail": "Expected a JSON request"}, status_code=415)
                await response(scope, receive, send_api)
                return
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > _MAX_CREDENTIAL_BODY:
                    response = JSONResponse({"detail": "Request body too large"}, status_code=413)
                    await response(scope, receive, send_api)
                    return
                body.extend(chunk)
                if not message.get("more_body"):
                    break

            async def replay():
                nonlocal body
                if body is not None:
                    message = {"type": "http.request", "body": bytes(body)}
                    body = None
                    return message
                return await receive()

            await self.app(scope, replay, send_api)
        else:
            await self.app(scope, receive, send_api)
