import asyncio
import time
from collections import OrderedDict, deque
from math import ceil

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

EXEMPT_PATHS = {"/", "/docs", "/openapi.json", "/health"}
DEFAULT_MAX_REQUESTS = 60
DEFAULT_WINDOW_SECONDS = 60
MAX_TRACKED_CLIENTS = 10_000


class RateLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        max_requests: int = DEFAULT_MAX_REQUESTS,
        window_seconds: int = DEFAULT_WINDOW_SECONDS,
        max_clients: int = MAX_TRACKED_CLIENTS,
    ) -> None:
        if max_requests < 1 or window_seconds < 1 or max_clients < 1:
            raise ValueError("Rate-limit settings must be positive integers.")
        self.app = app
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_clients = max_clients
        self.requests: OrderedDict[str, deque[float]] = OrderedDict()
        self.lock = asyncio.Lock()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self._is_exempt(scope["path"]):
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        client_ip = client[0] if client else "unknown"
        now = time.monotonic()
        retry_after: int | None = None

        async with self.lock:
            timestamps = self.requests.get(client_ip)
            if timestamps is None:
                if len(self.requests) >= self.max_clients:
                    self.requests.popitem(last=False)
                timestamps = deque()
                self.requests[client_ip] = timestamps
            else:
                self.requests.move_to_end(client_ip)

            cutoff = now - self.window_seconds
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= self.max_requests:
                retry_after = max(
                    1,
                    ceil(self.window_seconds - (now - timestamps[0])),
                )
            else:
                timestamps.append(now)

        if retry_after is not None:
            response = JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded. Try again later."},
                headers={"Retry-After": str(retry_after)},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)

    @staticmethod
    def _is_exempt(path: str) -> bool:
        return (
            path in EXEMPT_PATHS
            or path == "/app"
            or path.startswith("/app/")
        )
