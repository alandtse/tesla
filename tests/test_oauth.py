"""Tests for Tesla OAuth2 PKCE helpers."""

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from custom_components.tesla_custom.const import (
    AUTH_DOMAIN_CN,
    AUTH_DOMAIN_GLOBAL,
    DEFAULT_TOKEN_TTL_SECONDS,
    OAUTH_CLIENT_ID,
    OAUTH_REDIRECT_URI,
    OAUTH_SCOPE,
)
from custom_components.tesla_custom.oauth import (
    TeslaOAuthAuthError,
    TeslaOAuthConnectionError,
    async_exchange_oauth_code,
    build_authorize_url,
    decode_jwt_payload,
    extract_auth_code,
    generate_pkce_params,
)


def _make_jwt(payload: dict) -> str:
    """Build an unsigned JWT string containing the given payload."""
    header = (
        base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}')
        .rstrip(b"=")
        .decode("ascii")
    )
    body = (
        base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8"))
        .rstrip(b"=")
        .decode("ascii")
    )
    return f"{header}.{body}.sig"


def test_generate_pkce_params() -> None:
    """Test PKCE verifier, S256 challenge, and state generation."""
    code_verifier, code_challenge, state = generate_pkce_params()

    assert len(code_verifier) == 86
    expected_digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    expected_challenge = (
        base64.urlsafe_b64encode(expected_digest).rstrip(b"=").decode("ascii")
    )
    assert code_challenge == expected_challenge
    assert "=" not in code_challenge
    assert state


@pytest.mark.parametrize(
    ("auth_domain", "expected_base"),
    [
        (AUTH_DOMAIN_GLOBAL, AUTH_DOMAIN_GLOBAL),
        (f"{AUTH_DOMAIN_CN}/", AUTH_DOMAIN_CN),
    ],
)
def test_build_authorize_url(auth_domain: str, expected_base: str) -> None:
    """Test authorize URL construction for global and China domains."""
    url = build_authorize_url("challenge123", "state456", auth_domain)
    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == (
        f"{expected_base}/oauth2/v3/authorize"
    )
    assert query == {
        "client_id": [OAUTH_CLIENT_ID],
        "code_challenge": ["challenge123"],
        "code_challenge_method": ["S256"],
        "redirect_uri": [OAUTH_REDIRECT_URI],
        "response_type": ["code"],
        "scope": [OAUTH_SCOPE],
        "state": ["state456"],
    }


def test_extract_auth_code() -> None:
    """Test extracting authorization codes from URLs and raw strings."""
    assert extract_auth_code(f"{OAUTH_REDIRECT_URI}?code=abc123&state=xyz") == "abc123"
    assert extract_auth_code("  raw-code-value  ") == "raw-code-value"

    with pytest.raises(ValueError, match="empty"):
        extract_auth_code("   ")

    with pytest.raises(ValueError, match="Missing code"):
        extract_auth_code(f"{OAUTH_REDIRECT_URI}?state=only")

    with pytest.raises(ValueError, match="Missing code"):
        extract_auth_code(f"{OAUTH_REDIRECT_URI}?code=")


def test_decode_jwt_payload() -> None:
    """Test decoding valid and malformed JWT payloads."""
    token = _make_jwt({"sub": "user-1", "email": "driver@example.com"})
    assert decode_jwt_payload(token) == {
        "sub": "user-1",
        "email": "driver@example.com",
    }

    non_dict_body = base64.urlsafe_b64encode(b'["a","b"]').rstrip(b"=").decode("ascii")
    invalid_json_body = (
        base64.urlsafe_b64encode(b"not-json").rstrip(b"=").decode("ascii")
    )
    assert decode_jwt_payload("not-a-jwt") == {}
    assert decode_jwt_payload("a.!!!.c") == {}
    assert decode_jwt_payload(f"a.{invalid_json_body}.c") == {}
    assert decode_jwt_payload(f"a.{non_dict_body}.c") == {}


async def test_exchange_oauth_code_success_with_jwt_claims() -> None:
    """Test token exchange request payload and JWT claim extraction."""
    captured: dict = {}
    access_token = _make_jwt({"sub": "acct-123", "exp": 1900000000})
    id_token = _make_jwt({"email": "owner@example.com", "sub": "id-sub"})

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["json"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "access_token": access_token,
                "refresh_token": "refresh-xyz",
                "id_token": id_token,
                "expires_in": 3600,
            },
        )

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        bundle = await async_exchange_oauth_code(
            client,
            f"{AUTH_DOMAIN_CN}/",
            "auth-code-1",
            "verifier-1",
        )

    assert captured == {
        "method": "POST",
        "url": f"{AUTH_DOMAIN_CN}/oauth2/v3/token",
        "json": {
            "grant_type": "authorization_code",
            "client_id": OAUTH_CLIENT_ID,
            "code": "auth-code-1",
            "code_verifier": "verifier-1",
            "redirect_uri": OAUTH_REDIRECT_URI,
        },
    }
    assert bundle == {
        "access_token": access_token,
        "refresh_token": "refresh-xyz",
        "expiration": 1900000000.0,
        "email": "owner@example.com",
        "account_id": "acct-123",
    }


async def test_exchange_oauth_code_expiration_and_claim_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test expiration and claim fallbacks when JWT exp or id_token email are absent."""
    monkeypatch.setattr(
        "custom_components.tesla_custom.oauth.time.time",
        lambda: 1000.0,
    )
    access_token = _make_jwt({"email": "fallback@example.com"})
    id_token = _make_jwt({"sub": "id-account-456"})

    responses = [
        httpx.Response(
            200,
            json={
                "access_token": access_token,
                "refresh_token": "refresh-1",
                "id_token": id_token,
                "expires_in": 3600,
            },
        ),
        httpx.Response(
            200,
            json={
                "access_token": access_token,
                "refresh_token": "refresh-2",
                "expires_in": "invalid",
            },
        ),
    ]

    def _handler(_request: httpx.Request) -> httpx.Response:
        return responses.pop(0)

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        bundle_with_ttl = await async_exchange_oauth_code(
            client,
            AUTH_DOMAIN_GLOBAL,
            "code-1",
            "verifier-1",
        )
        bundle_default_ttl = await async_exchange_oauth_code(
            client,
            AUTH_DOMAIN_GLOBAL,
            "code-2",
            "verifier-2",
        )

    assert bundle_with_ttl == {
        "access_token": access_token,
        "refresh_token": "refresh-1",
        "expiration": 4600.0,
        "email": "fallback@example.com",
        "account_id": "id-account-456",
    }
    assert bundle_default_ttl == {
        "access_token": access_token,
        "refresh_token": "refresh-2",
        "expiration": 1000.0 + DEFAULT_TOKEN_TTL_SECONDS,
        "email": "fallback@example.com",
        "account_id": "",
    }


@pytest.mark.parametrize(
    ("status_code", "payload"),
    [
        (400, {"error": "invalid_request", "error_description": "bad code"}),
        (401, {"error": "unauthorized_client"}),
        (403, {"error": "access_denied"}),
        (200, {"error": "invalid_grant"}),
    ],
)
async def test_exchange_oauth_code_auth_errors(
    status_code: int,
    payload: dict,
) -> None:
    """Test authentication rejections raise TeslaOAuthAuthError."""

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=payload)

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(TeslaOAuthAuthError):
            await async_exchange_oauth_code(
                client,
                AUTH_DOMAIN_GLOBAL,
                "bad-code",
                "verifier",
            )


@pytest.mark.parametrize(
    "response_or_error",
    [
        httpx.ConnectError("connection reset"),
        httpx.Response(429, json={"error": "rate_limited"}),
        httpx.Response(500, json={"error": "server_error"}),
        httpx.Response(418, json={"error": "teapot"}),
        httpx.Response(200, text="not-json"),
        httpx.Response(200, json=["unexpected"]),
        httpx.Response(200, json={"refresh_token": "only-refresh"}),
        httpx.Response(200, json={"access_token": "only-access"}),
    ],
)
async def test_exchange_oauth_code_connection_errors(
    response_or_error: httpx.Response | Exception,
) -> None:
    """Test network, server, format, and missing-token errors raise connection error."""

    def _handler(_request: httpx.Request) -> httpx.Response:
        if isinstance(response_or_error, Exception):
            raise response_or_error
        return response_or_error

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(TeslaOAuthConnectionError):
            await async_exchange_oauth_code(
                client,
                AUTH_DOMAIN_GLOBAL,
                "code",
                "verifier",
            )
