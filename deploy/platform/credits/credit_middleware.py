"""Credit-based authentication middleware for API platform."""

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from .credit_store import CreditStore

# Endpoints that don't require authentication
EXEMPT_PATHS = {
    "/health",
    "/docs",
    "/openapi.json",
    "/favicon.ico",
    "/redoc",
    "/",
    "/playground",
}


class CreditMiddleware(BaseHTTPMiddleware):
    """Middleware that validates tokens and deducts credits per request."""

    def __init__(self, app, store_path: str = "/app/platform-data/users.json"):
        super().__init__(app)
        self.store = CreditStore(store_path)

    async def dispatch(self, request: Request, call_next):
        """Process request: validate token, check credits, deduct on success."""
        path = request.url.path

        # Skip auth for exempt paths
        if path in EXEMPT_PATHS or path.startswith("/static"):
            return await call_next(request)

        # Extract token from Authorization header
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=401,
                content={
                    "error": "unauthorized",
                    "message": "Missing or invalid Authorization header",
                },
            )

        token = auth_header[7:]  # Remove "Bearer " prefix

        # Validate token
        user_info = self.store.get_user_by_token(token)
        if not user_info:
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized", "message": "Invalid token"},
            )

        user_id, user_data = user_info

        # Check credits before processing
        if user_data.credits_remaining <= 0:
            return JSONResponse(
                status_code=402,
                content={"error": "insufficient_credits", "credits_remaining": 0},
            )

        # Deduct credit
        try:
            remaining = self.store.deduct_credits(user_id, 1)
        except ValueError:
            return JSONResponse(
                status_code=402,
                content={"error": "insufficient_credits", "credits_remaining": 0},
            )

        # Store user info in request state for downstream use (e.g., logging)
        request.state.user_id = user_id
        request.state.credits_remaining = remaining

        # Process request
        response = await call_next(request)

        # Add remaining credits to response headers
        response.headers["X-Credits-Remaining"] = str(remaining)

        return response
