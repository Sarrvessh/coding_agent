"""Request middleware — currently only handles authentication."""
import time
from collections import deque

from .auth import verify_token


class Request:
    """Minimal request object."""

    def __init__(self, path: str, headers: dict | None = None, client_ip: str = "127.0.0.1"):
        self.path = path
        self.headers = headers or {}
        self.client_ip = client_ip


class Response:
    """Minimal response object."""

    def __init__(self, status: int, body: str):
        self.status = status
        self.body = body

    def __repr__(self):
        return f"Response(status={self.status}, body={self.body!r})"


class Middleware:
    """
    Request middleware chain.
    Currently supports: authentication checking.
    TODO: Add rate limiting (10 req/min per IP, sliding window).
        self._rate_limits: dict[str, deque] = {}  # IP -> deque of timestamps
    """

    def __init__(self):
        self._public_paths = {"/login", "/health"}

    def process(self, request: Request) -> Response | None:
        # --- Rate limiting (sliding window: 10 req/min per IP) ---
        now = time.time()
        ip = request.client_ip
        if ip not in self._rate_limits:
            self._rate_limits[ip] = deque()
        window = self._rate_limits[ip]
        # Add current timestamp
        window.append(now)
        # Evict timestamps older than 60 seconds
        while window and window[0] < now - 60:
            window.popleft()
        # Reject if more than 10 requests in the window
        if len(window) > 10:
            return Response(429, "Too Many Requests")

        """
        Process an incoming request through all middleware layers.
        Returns a Response if the request should be rejected, or None to allow it.
        """
        # Authentication check
        if request.path not in self._public_paths:
            auth_header = request.headers.get("Authorization", "")
            if not auth_header.startswith("Bearer "):
                return Response(401, "Unauthorized: missing token")
            token = auth_header[7:]
            payload = verify_token(token)
            if payload is None:
                return Response(401, "Unauthorized: invalid or expired token")

        return None  # Allow the request
