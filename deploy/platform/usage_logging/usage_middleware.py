"""Usage logging middleware for API platform."""

import asyncio
import time

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from .usage_logger import usage_logger


class UsageMiddleware(BaseHTTPMiddleware):
    """Middleware that logs request timing and metadata."""

    async def dispatch(self, request: Request, call_next):
        """Process request and log usage metrics."""
        start_time = time.perf_counter()

        # Process the request
        response = await call_next(request)

        # Calculate duration
        duration_ms = (time.perf_counter() - start_time) * 1000

        # Get user from request state (set by credit middleware)
        user = getattr(request.state, "user_id", "anonymous")

        # Log the request
        usage_logger.log(
            user=user,
            endpoint=request.url.path,
            method=request.method,
            status=response.status_code,
            duration_ms=duration_ms,
        )

        # Schedule async flush (non-blocking)
        asyncio.create_task(usage_logger.flush())

        return response
