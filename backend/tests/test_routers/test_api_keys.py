"""Optional API keys on the endpoints that change data (API_KEYS, security.require_api_key)."""

import logging
from dataclasses import dataclass, field

import pymupdf
import pytest
from pydantic import SecretStr, ValidationError
from starlette.requests import Request

import main
from config import Settings, settings
from main import app
from routers import analytics, claims, documents, extraction, rag, validation
from security import APIKeyError, APIKeyRoute, log_api_key_mode, require_api_key

KEY = "test-api-key-0123456789"
OTHER_KEY = "second-api-key-abcdefghij"
WRONG_KEY = "wrong-api-key-zyxwvutsrqp"
ADMIN_KEY = "test-admin-key-123"

MISSING_DETAIL = (
    "This endpoint changes data and needs an API key: send it in the X-API-Key header "
    "or as Authorization: Bearer <key>."
)


def _pdf() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "Invoice total charges $1,250.00 for patient John Doe.")
    return document.tobytes()


@dataclass(frozen=True)
class Call:
    """One request to an endpoint: its OpenAPI path template, a concrete path and a body."""

    method: str
    template: str
    path: str
    json: dict | None = None
    upload: bool = False
    extra: dict = field(default_factory=dict)

    def send(self, client, headers: dict | None = None):
        kwargs = dict(self.extra)
        if self.json is not None:
            kwargs["json"] = self.json
        if self.upload:
            kwargs["files"] = {"file": ("invoice.pdf", _pdf(), "application/pdf")}
        return client.request(self.method, self.path, headers=headers or {}, **kwargs)

    def __str__(self) -> str:
        return f"{self.method} {self.template}"


PROTECTED = [
    Call("POST", "/api/documents/upload", "/api/documents/upload", upload=True),
    Call("DELETE", "/api/documents/{document_id}", "/api/documents/doc-test-001"),
    Call("POST", "/api/extract/{document_id}", "/api/extract/doc-test-001"),
    Call("PUT", "/api/claims/{claim_id}", "/api/claims/claim-test-001", json={"status": "rejected"}),
    Call("DELETE", "/api/claims/{claim_id}", "/api/claims/claim-test-001"),
    Call("POST", "/api/rag/index/{document_id}", "/api/rag/index/doc-test-001"),
    Call("POST", "/api/rag/index-all", "/api/rag/index-all"),
    Call("POST", "/api/validate/{claim_id}", "/api/validate/claim-test-001"),
    Call("POST", "/api/batch-validate", "/api/batch-validate", json={"claim_ids": ["claim-test-001"]}),
]

# Reads, search and the health checks stay open when API_KEYS is set.
OPEN = [
    Call("GET", "/api/health", "/api/health"),
    Call("GET", "/api/health/groq", "/api/health/groq"),
    Call("GET", "/api/documents", "/api/documents"),
    Call("GET", "/api/documents/{document_id}", "/api/documents/doc-test-001"),
    Call("GET", "/api/claims", "/api/claims"),
    Call("GET", "/api/claims/{claim_id}", "/api/claims/claim-test-001"),
    Call("GET", "/api/claims/{claim_id}/documents", "/api/claims/claim-test-001/documents"),
    Call("GET", "/api/extract/{document_id}/results", "/api/extract/doc-test-001/results"),
    Call("POST", "/api/rag/query", "/api/rag/query", json={"question": "Which hospital treated Jane Smith?"}),
    Call("GET", "/api/rag/stats", "/api/rag/stats"),
    Call("GET", "/api/validate/flagged", "/api/validate/flagged"),
    Call("GET", "/api/analytics/overview", "/api/analytics/overview"),
    Call("GET", "/api/analytics/claims-trend", "/api/analytics/claims-trend"),
    Call("GET", "/api/analytics/risk-distribution", "/api/analytics/risk-distribution"),
    Call("GET", "/api/analytics/recent-claims", "/api/analytics/recent-claims"),
]

UPDATE = PROTECTED[3]
BATCH = PROTECTED[8]


@pytest.fixture
def api_keys(monkeypatch):
    monkeypatch.setattr(settings, "API_KEYS", [SecretStr(KEY), SecretStr(OTHER_KEY)])


async def _snapshot(test_db, storage_dir) -> tuple:
    """Everything a write could change: both collections, stored files and the search index."""
    from services.rag_service import rag_service

    claims = await test_db.claims.find().sort("_id").to_list(length=None)
    documents = await test_db.documents.find().sort("_id").to_list(length=None)
    files = sorted(path.name for path in storage_dir.rglob("*")) if storage_dir.exists() else []
    stats = await rag_service.get_index_stats()
    return claims, documents, files, stats.get("total_chunks")


# --- Protected endpoints ----------------------------------------------------------


@pytest.mark.parametrize("call", PROTECTED, ids=str)
async def test_a_request_without_a_key_is_refused_and_changes_nothing(
    async_client, test_db, storage_dir, api_keys, call
):
    before = await _snapshot(test_db, storage_dir)

    response = await call.send(async_client)

    assert response.status_code == 401
    assert response.json() == {"detail": MISSING_DETAIL, "code": "api_key_missing"}
    assert response.headers["www-authenticate"] == "Bearer"
    assert await _snapshot(test_db, storage_dir) == before


@pytest.mark.parametrize("call", PROTECTED, ids=str)
async def test_a_wrong_key_is_refused_and_changes_nothing(async_client, test_db, storage_dir, api_keys, call):
    before = await _snapshot(test_db, storage_dir)

    response = await call.send(async_client, {"X-API-Key": WRONG_KEY})

    assert response.status_code == 401
    assert response.json() == {"detail": "The API key is not valid.", "code": "api_key_invalid"}
    assert response.headers["www-authenticate"] == 'Bearer error="invalid_token"'
    assert await _snapshot(test_db, storage_dir) == before


@pytest.mark.parametrize("call", PROTECTED, ids=str)
async def test_the_right_key_is_accepted(async_client, api_keys, mock_llm, call):
    response = await call.send(async_client, {"X-API-Key": KEY})

    assert response.status_code == 200, response.text


async def test_every_configured_key_is_accepted(async_client, test_db, api_keys):
    response = await UPDATE.send(async_client, {"X-API-Key": OTHER_KEY})

    assert response.status_code == 200
    assert (await test_db.claims.find_one({"_id": "claim-test-001"}))["status"] == "rejected"


@pytest.mark.parametrize("call", [PROTECTED[0], UPDATE, BATCH], ids=str)
async def test_the_key_can_be_sent_as_a_bearer_token(async_client, api_keys, call):
    accepted = await call.send(async_client, {"Authorization": f"Bearer {KEY}"})
    wrong = await call.send(async_client, {"Authorization": f"Bearer {WRONG_KEY}"})
    other_scheme = await call.send(async_client, {"Authorization": f"Basic {KEY}"})

    assert accepted.status_code == 200
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "api_key_invalid"
    assert other_scheme.status_code == 401
    assert other_scheme.json()["code"] == "api_key_missing"


async def test_x_api_key_takes_precedence_over_authorization(async_client, api_keys):
    response = await UPDATE.send(async_client, {"X-API-Key": WRONG_KEY, "Authorization": f"Bearer {KEY}"})

    assert response.status_code == 401
    assert response.json()["code"] == "api_key_invalid"


@pytest.mark.parametrize("call", PROTECTED, ids=str)
async def test_without_api_keys_configured_no_key_is_needed(async_client, mock_llm, call):
    """Demo mode: API_KEYS is empty, so every endpoint works as before."""
    assert settings.API_KEYS == []

    response = await call.send(async_client)

    assert response.status_code == 200, response.text


async def test_without_api_keys_configured_a_key_sent_anyway_is_ignored(async_client):
    response = await UPDATE.send(async_client, {"X-API-Key": WRONG_KEY})

    assert response.status_code == 200


@pytest.mark.parametrize("call", OPEN, ids=str)
async def test_reads_search_and_health_checks_need_no_key(async_client, api_keys, mock_llm, call):
    response = await call.send(async_client)

    assert response.status_code == 200, response.text


def test_openapi_lists_the_key_on_exactly_the_endpoints_that_change_data():
    """Every POST, PUT and DELETE endpoint requires the key, except search, which only reads."""
    schema = app.openapi()
    protected, open_writes = set(), set()
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            schemes = {name for requirement in operation.get("security", []) for name in requirement}
            if {"APIKey", "APIKeyBearer"} <= schemes:
                protected.add(f"{method.upper()} {path}")
            elif method != "get":
                open_writes.add(f"{method.upper()} {path}")

    assert protected == {str(call) for call in PROTECTED}
    assert open_writes == {"POST /api/rag/query"}
    assert schema["components"]["securitySchemes"]["APIKey"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": "One of the server's API_KEYS. Endpoints that change data require it when API_KEYS is set.",
    }
    assert schema["components"]["securitySchemes"]["APIKeyBearer"]["scheme"] == "bearer"


def test_every_protected_route_checks_the_key_before_its_body_is_read():
    """APIKeyRoute, the early check, sees only a route's own dependencies, so each protected route
    must declare require_api_key itself and come from a router that uses APIKeyRoute."""
    routes = {}
    for module in (analytics, claims, documents, extraction, rag, validation):
        for route in module.router.routes:
            for method in route.methods:
                routes[f"{method} /api{route.path}"] = route

    for call in PROTECTED:
        route = routes[str(call)]
        assert isinstance(route, APIKeyRoute), call
        assert any(dependency.dependency is require_api_key for dependency in route.dependencies), call


async def test_the_key_is_checked_before_the_request_body_is_read(async_client, api_keys, monkeypatch):
    """An anonymous upload is refused before the multipart parser sees it, and so are JSON bodies."""
    reads = []
    original_form, original_body = Request.form, Request.body

    def spy_form(self, *args, **kwargs):
        reads.append("form")
        return original_form(self, *args, **kwargs)

    async def spy_body(self):
        reads.append("body")
        return await original_body(self)

    monkeypatch.setattr(Request, "form", spy_form)
    monkeypatch.setattr(Request, "body", spy_body)

    for call in (PROTECTED[0], UPDATE, BATCH):
        assert (await call.send(async_client)).status_code == 401
        assert (await call.send(async_client, {"X-API-Key": WRONG_KEY})).status_code == 401
    assert reads == []

    assert (await PROTECTED[0].send(async_client, {"X-API-Key": KEY})).status_code == 200
    assert reads == ["form"]


async def test_401s_carry_cors_headers_so_the_browser_can_read_them(async_client, api_keys):
    origin = {"Origin": "http://localhost:5173"}

    preflight = await async_client.options(
        "/api/claims/claim-test-001",
        headers={**origin, "Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "x-api-key"},
    )
    refused = await UPDATE.send(async_client, origin)

    assert preflight.status_code == 200
    assert "x-api-key" in preflight.headers["access-control-allow-headers"].lower()
    assert refused.status_code == 401
    assert refused.headers["access-control-allow-origin"] == "http://localhost:5173"


async def test_the_dependency_also_checks_the_key_on_its_own(api_keys):
    """A router without APIKeyRoute is still protected, only later (after its body is read)."""

    def request(headers: dict) -> Request:
        raw = [(name.lower().encode(), value.encode()) for name, value in headers.items()]
        return Request({"type": "http", "method": "POST", "path": "/api/x", "headers": raw, "client": ("10.0.0.9", 1)})

    with pytest.raises(APIKeyError) as missing:
        await require_api_key(request({}), None, None)
    with pytest.raises(APIKeyError) as wrong:
        await require_api_key(request({"X-API-Key": WRONG_KEY}), None, None)
    await require_api_key(request({"X-API-Key": KEY}), None, None)

    assert (missing.value.code, wrong.value.code) == ("api_key_missing", "api_key_invalid")


# --- With the admin key ------------------------------------------------------------


async def test_a_delete_needs_the_api_key_and_the_admin_key(async_client, test_db, api_keys, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_API_KEY", ADMIN_KEY)
    path = "/api/claims/claim-test-002"

    only_api_key = await async_client.delete(path, headers={"X-API-Key": KEY})
    only_admin_key = await async_client.delete(path, headers={"X-Admin-Key": ADMIN_KEY})
    admin_key_as_api_key = await async_client.delete(path, headers={"X-API-Key": ADMIN_KEY, "X-Admin-Key": ADMIN_KEY})

    assert only_api_key.status_code == 401
    assert only_api_key.json() == {"detail": "Missing or invalid X-Admin-Key header"}
    assert only_admin_key.status_code == 401
    assert only_admin_key.json()["code"] == "api_key_missing"
    assert admin_key_as_api_key.status_code == 401
    assert admin_key_as_api_key.json()["code"] == "api_key_invalid"
    assert await test_db.claims.count_documents({}) == 2

    both = await async_client.delete(path, headers={"X-API-Key": KEY, "X-Admin-Key": ADMIN_KEY})

    assert both.status_code == 200
    assert await test_db.claims.count_documents({}) == 1


async def test_the_api_key_does_not_open_the_admin_only_groq_check(async_client, api_keys, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_API_KEY", ADMIN_KEY)

    response = await async_client.get("/api/health/groq", headers={"X-API-Key": KEY})

    assert response.status_code == 401
    assert response.json() == {"detail": "Missing or invalid X-Admin-Key header"}


# --- Guessing ----------------------------------------------------------------------


async def test_a_client_sending_wrong_keys_is_refused_for_the_rest_of_the_minute(async_client, api_keys, rate_limits):
    alice = {"X-Forwarded-For": "203.0.113.10"}
    bob = {"X-Forwarded-For": "203.0.113.20"}
    for _ in range(10):  # API_KEY_FAILURE_LIMIT
        assert (await UPDATE.send(async_client, {**alice, "X-API-Key": WRONG_KEY})).status_code == 401

    throttled = await UPDATE.send(async_client, {**alice, "X-API-Key": WRONG_KEY})

    assert throttled.status_code == 429
    assert throttled.json() == {"detail": "Too many wrong API keys (10 per 1 minute). Please try again later."}
    assert throttled.headers["retry-after"] == "60"
    # The right key is refused too, so a guess cannot be confirmed, on every endpoint.
    assert (await UPDATE.send(async_client, {**alice, "X-API-Key": KEY})).status_code == 429
    assert (await BATCH.send(async_client, {**alice, "Authorization": f"Bearer {KEY}"})).status_code == 429
    # Other clients are not affected.
    assert (await UPDATE.send(async_client, {**bob, "X-API-Key": KEY})).status_code == 200


async def test_requests_without_a_key_do_not_count_as_wrong_keys(async_client, api_keys, rate_limits):
    for _ in range(15):
        assert (await UPDATE.send(async_client)).status_code == 401

    assert (await UPDATE.send(async_client, {"X-API-Key": KEY})).status_code == 200


# --- Logging -----------------------------------------------------------------------


async def test_keys_never_reach_the_logs_spans_or_responses(async_client, api_keys, rate_limits, caplog, spans):
    caplog.set_level(logging.DEBUG)
    short_key = "short-secret"

    log_api_key_mode()
    responses = [
        await UPDATE.send(async_client, {"X-API-Key": KEY}),
        await BATCH.send(async_client, {"Authorization": f"Bearer {OTHER_KEY}"}),
        await PROTECTED[0].send(async_client, {"X-API-Key": KEY}),
    ]
    for _ in range(11):  # past API_KEY_FAILURE_LIMIT, so the 429 path logs too
        responses.append(await UPDATE.send(async_client, {"X-API-Key": WRONG_KEY}))
    with pytest.raises(ValidationError) as invalid_setting:
        Settings(_env_file=None, API_KEYS=f"{KEY},{short_key}")

    assert [response.status_code for response in responses] == [200, 200, 200] + [401] * 10 + [429]
    span_attributes = [str(dict(span.attributes)) for span in spans.get_finished_spans()]
    seen = [
        caplog.text,
        *(record.getMessage() for record in caplog.records),
        *(response.text + str(response.headers) for response in responses),
        *span_attributes,
        repr(settings),
        str(invalid_setting.value),
    ]
    for secret in (KEY, OTHER_KEY, WRONG_KEY, short_key):
        assert not any(secret in text for text in seen), secret
    # The events themselves are logged, without the key.
    assert "Endpoints that change data require an API key (2 configured)" in caplog.text
    assert "Rejected a wrong API key from 127.0.0.1 on PUT /api/claims/claim-test-001" in caplog.text
    assert "after too many wrong keys" in caplog.text
    assert "every API key needs at least 16 characters" in str(invalid_setting.value)


async def test_startup_warns_once_that_writes_are_open_without_keys(monkeypatch, caplog):
    async def _no_database() -> None:
        return None

    monkeypatch.setattr(main, "connect_db", _no_database)
    monkeypatch.setattr(main, "close_db", _no_database)

    with caplog.at_level(logging.INFO, logger="intelliclaim"):
        async with main.lifespan(app):
            pass

    warnings = [record for record in caplog.records if record.name == "intelliclaim.security"]
    assert [record.levelno for record in warnings] == [logging.WARNING]
    assert warnings[0].getMessage().startswith("API_KEYS is not set: anyone can upload documents")


def test_startup_log_with_keys_names_only_how_many(api_keys, caplog):
    with caplog.at_level(logging.INFO, logger="intelliclaim.security"):
        log_api_key_mode()

    assert [(record.levelno, record.getMessage()) for record in caplog.records] == [
        (logging.INFO, "Endpoints that change data require an API key (2 configured)")
    ]
