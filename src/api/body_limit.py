"""ASGI middleware rejecting oversized API request bodies before they are parsed."""

from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

DEFAULT_MAX_BODY_BYTES = 64 * 1024


class RequestBodyLimitMiddleware:
    """Return HTTP 413 for ``/api/*`` bodies over ``max_body_bytes``.

    The declared ``Content-Length`` is checked first; bodies are then counted as they
    arrive, so a chunked or understated request is bounded as well.
    """

    def __init__(
        self,
        app: ASGIApp,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        path_prefix: str = "/api/",
    ) -> None:
        self._app = app
        self._max_body_bytes = max_body_bytes
        self._path_prefix = path_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(self._path_prefix):
            await self._app(scope, receive, send)
            return

        if self._declared_length(scope) > self._max_body_bytes:
            await self._reject(scope, receive, send)
            return

        if scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            await self._app(scope, receive, send)
            return

        buffered: list[Message] = []
        received_bytes = 0
        while True:
            message = await receive()
            buffered.append(message)
            if message["type"] != "http.request":
                break
            received_bytes += len(message.get("body", b""))
            if received_bytes > self._max_body_bytes:
                await self._reject(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        async def _replay() -> Message:
            return buffered.pop(0) if buffered else await receive()

        await self._app(scope, _replay, send)

    @staticmethod
    def _declared_length(scope: Scope) -> int:
        for name, value in scope["headers"]:
            if name == b"content-length":
                try:
                    return int(value)
                except ValueError:
                    return 0
        return 0

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            {"detail": f"Request body exceeds the {self._max_body_bytes}-byte limit."},
            status_code=413,
        )
        await response(scope, receive, send)
