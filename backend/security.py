"""
IntelliClaim AI - API protection

- Per-client rate limits (slowapi) on endpoints that write data or call an
  AI provider. Limits are keyed by endpoint, so varying a path parameter
  does not open a fresh bucket.
- Optional API keys: when API_KEYS is set, every endpoint that changes data
  requires one of them in the X-API-Key header (or as Authorization: Bearer).
  Reads, search and the health check stay open. A client that sends too many
  wrong keys is refused until the minute is over.
- An optional admin key: when ADMIN_API_KEY is set, destructive and costly
  endpoints require it in the X-Admin-Key header. It is checked on its own:
  a delete needs both keys when both are configured, and the admin key is
  not accepted as an API key.

Keys are compared in constant time and never logged.
"""

import hashlib
import hmac
import logging
from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Header, HTTPException, Request, Response, Security
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from limits import parse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

from config import settings

logger = logging.getLogger("intelliclaim.security")

# Per-client limits
UPLOAD_LIMIT = "10/minute"
WRITE_LIMIT = "30/minute"
AI_LIMIT = "10/minute"
SEARCH_LIMIT = "20/minute"
BULK_LIMIT = "3/minute"
PROVIDER_CHECK_LIMIT = "5/minute"
# Wrong API keys per client, counted across every protected endpoint. Past it the
# client's keys are refused (429) until the minute is over, right or wrong, so the
# response cannot confirm a guess either.
API_KEY_FAILURE_LIMIT = "10/minute"

API_KEY_HEADER = "X-API-Key"
# The `code` of a 401 from check_api_key, which tells clients to ask for a key.
API_KEY_MISSING = "api_key_missing"
API_KEY_INVALID = "api_key_invalid"


def client_ip(request: Request) -> str:
    """The caller's address, accounting for TRUSTED_PROXY_COUNT reverse proxies.

    Each proxy appends the address it received the request from to
    X-Forwarded-For, so with N trusted proxies the client is the Nth entry
    from the right; anything further left was supplied by the client itself.
    """
    hops = settings.TRUSTED_PROXY_COUNT
    if hops > 0:
        forwarded = request.headers.get("x-forwarded-for", "")
        addresses = [part.strip() for part in forwarded.split(",") if part.strip()]
        if addresses:
            return addresses[max(len(addresses) - hops, 0)]
    return request.client.host if request.client else "unknown"


limiter = Limiter(key_func=client_ip, key_style="endpoint", enabled=settings.RATE_LIMIT_ENABLED)

# Wrong keys are counted in the same storage as the other limits, in one bucket per
# client address whatever the endpoint. The bucket is keyed by address, never by the
# key sent: limit keys end up in slowapi's log lines and storage.
_FAILURE_LIMIT = parse(API_KEY_FAILURE_LIMIT)
_FAILURE_SCOPE = "api-key-failures"


async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """429 in the API's {"detail": ...} shape, with Retry-After."""
    retry_after = exc.limit.limit.get_expiry() if exc.limit is not None else 60
    logger.warning("Rate limit reached by %s on %s (%s)", client_ip(request), request.url.path, exc.detail)
    return JSONResponse(
        status_code=429,
        content={"detail": f"Too many requests ({exc.detail}). Please try again later."},
        headers={"Retry-After": str(retry_after)},
    )


# --- API keys ---------------------------------------------------------------------


class APIKeyError(HTTPException):
    """401 for a missing or wrong API key; `code` says which (API_KEY_MISSING or API_KEY_INVALID)."""

    def __init__(self, code: str, detail: str) -> None:
        challenge = 'Bearer error="invalid_token"' if code == API_KEY_INVALID else "Bearer"
        super().__init__(status_code=401, detail=detail, headers={"WWW-Authenticate": challenge})
        self.code = code


async def api_key_error_handler(request: Request, exc: APIKeyError) -> JSONResponse:
    """The API's {"detail": ...} shape plus `code`, which the frontend reads to ask for a key."""
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.detail, "code": exc.code}, headers=exc.headers
    )


def presented_api_key(request: Request) -> str | None:
    """The key in X-API-Key or, when that header is empty or absent, in Authorization: Bearer."""
    key = request.headers.get(API_KEY_HEADER)
    if key:
        return key
    scheme, _, credentials = request.headers.get("authorization", "").partition(" ")
    credentials = credentials.strip()
    if scheme.lower() == "bearer" and credentials:
        return credentials
    return None


def _is_api_key(candidate: str) -> bool:
    """Whether `candidate` is one of API_KEYS.

    Every configured key is compared, with hmac.compare_digest on SHA-256 digests,
    so the time taken depends neither on how much of a key matched, nor on the
    keys' lengths, nor on which key it was.
    """
    digest = hashlib.sha256(candidate.encode()).digest()
    matched = False
    for key in settings.API_KEYS:
        matched |= hmac.compare_digest(digest, hashlib.sha256(key.get_secret_value().encode()).digest())
    return matched


def _too_many_failures(client: str) -> bool:
    return limiter.enabled and not limiter.limiter.test(_FAILURE_LIMIT, client, _FAILURE_SCOPE)


def _record_failure(client: str) -> None:
    if limiter.enabled:
        limiter.limiter.hit(_FAILURE_LIMIT, client, _FAILURE_SCOPE)


def check_api_key(request: Request) -> None:
    """Raise unless the request carries one of API_KEYS; a no-op while API_KEYS is empty.

    401 (APIKeyError) for a missing or wrong key, 429 once the client has sent
    API_KEY_FAILURE_LIMIT wrong keys (rate limiting must be enabled).
    """
    if not settings.api_keys_enabled:
        return
    key = presented_api_key(request)
    if key is None:
        raise APIKeyError(
            API_KEY_MISSING,
            f"This endpoint changes data and needs an API key: send it in the {API_KEY_HEADER} header "
            "or as Authorization: Bearer <key>.",
        )
    client = client_ip(request)
    if _too_many_failures(client):
        logger.warning(
            "Refused an API key from %s on %s %s after too many wrong keys", client, request.method, request.url.path
        )
        raise HTTPException(
            status_code=429,
            detail=f"Too many wrong API keys ({_FAILURE_LIMIT}). Please try again later.",
            headers={"Retry-After": str(_FAILURE_LIMIT.get_expiry())},
        )
    if not _is_api_key(key):
        _record_failure(client)
        logger.warning("Rejected a wrong API key from %s on %s %s", client, request.method, request.url.path)
        raise APIKeyError(API_KEY_INVALID, "The API key is not valid.")


_api_key_header = APIKeyHeader(
    name=API_KEY_HEADER,
    scheme_name="APIKey",
    description="One of the server's API_KEYS. Endpoints that change data require it when API_KEYS is set.",
    auto_error=False,
)
_bearer = HTTPBearer(
    scheme_name="APIKeyBearer",
    description="The same API key, sent as Authorization: Bearer <key>.",
    auto_error=False,
)


async def require_api_key(
    request: Request,
    _header: Annotated[str | None, Security(_api_key_header)],
    _bearer_token: Annotated[HTTPAuthorizationCredentials | None, Security(_bearer)],
) -> None:
    """Require one of API_KEYS on an endpoint that changes data (a no-op while API_KEYS is empty).

    The two security parameters only put the schemes in the OpenAPI schema (the
    Authorize button in /docs). check_api_key reads the key from the request,
    because APIKeyRoute also calls it, before the body is read.
    """
    check_api_key(request)


class APIKeyRoute(APIRoute):
    """Checks the API key before the request body is read, on routes that depend on require_api_key.

    FastAPI parses the body before it resolves dependencies, so with the dependency
    alone an anonymous client could still make the server parse an upload of up to
    MAX_UPLOAD_MB (spooled to disk) before refusing it. Routers with protected routes
    use this route class; the dependency still runs, and documents the scheme.

    Only the route's own dependencies are seen, so require_api_key must be declared
    on the route (dependencies=[...] in its decorator), not on include_router.
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()
        if not any(dependency.dependency is require_api_key for dependency in self.dependencies):
            return handler

        async def check_key_first(request: Request) -> Response:
            check_api_key(request)
            return await handler(request)

        return check_key_first


def log_api_key_mode() -> None:
    """Say at startup whether endpoints that change data need a key: a warning when they are open."""
    if settings.api_keys_enabled:
        logger.info("Endpoints that change data require an API key (%d configured)", len(settings.API_KEYS))
    else:
        logger.warning(
            "API_KEYS is not set: anyone can upload documents, run extraction and validation, and change "
            "claims (demo mode). Set API_KEYS to require a key."
        )


# --- Admin key --------------------------------------------------------------------


async def require_admin_key(x_admin_key: Annotated[str | None, Header()] = None) -> None:
    """Require a matching X-Admin-Key header when ADMIN_API_KEY is configured."""
    expected = settings.ADMIN_API_KEY
    if not expected:
        return
    if x_admin_key is None or not hmac.compare_digest(x_admin_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Missing or invalid X-Admin-Key header")
