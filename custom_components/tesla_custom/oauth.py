"""Tesla OAuth2 PKCE authorization and token exchange helpers."""

import base64
import hashlib
import json
import secrets
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from .const import (
    DEFAULT_TOKEN_TTL_SECONDS,
    OAUTH_CLIENT_ID,
    OAUTH_REDIRECT_URI,
    OAUTH_SCOPE,
)

AUTH_ERROR_CODES = {"invalid_grant", "login_required", "unauthorized_client"}


class TeslaOAuthError(Exception):
    """Base exception for Tesla OAuth2 errors."""


class TeslaOAuthAuthError(TeslaOAuthError):
    """Authorization code is invalid or authentication was rejected."""


class TeslaOAuthConnectionError(TeslaOAuthError):
    """OAuth2 network or server error."""


def generate_pkce_params() -> tuple[str, str, str]:
    """Generate PKCE parameter tuple (code_verifier, code_challenge, state)."""
    code_verifier = secrets.token_urlsafe(64)[:86]
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    state = secrets.token_urlsafe(16)
    return code_verifier, code_challenge, state


def build_authorize_url(
    code_challenge: str,
    state: str,
    auth_domain: str,
) -> str:
    """Build the Tesla OAuth2 PKCE authorization URL."""
    params = {
        "client_id": OAUTH_CLIENT_ID,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "redirect_uri": OAUTH_REDIRECT_URI,
        "response_type": "code",
        "scope": OAUTH_SCOPE,
        "state": state,
    }
    return f"{auth_domain.rstrip('/')}/oauth2/v3/authorize?{urlencode(params)}"


def extract_auth_code(callback_input: str) -> str:
    """Extract the authorization code from a callback URL or raw code string."""
    cleaned = callback_input.strip()
    if not cleaned:
        raise ValueError("Callback input is empty")

    if "://" in cleaned or "?" in cleaned:
        parsed = urlparse(cleaned)
        codes = parse_qs(parsed.query).get("code")
        if codes and codes[0].strip():
            return codes[0].strip()
        raise ValueError("Missing code parameter in callback URL")

    return cleaned


def decode_jwt_payload(token: str) -> dict[str, Any]:
    """Safely decode the payload segment of a JWT."""
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    payload_segment = parts[1]
    padding = "=" * (-len(payload_segment) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload_segment + padding)
        payload = json.loads(decoded.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


async def async_exchange_oauth_code(
    client: httpx.AsyncClient,
    auth_domain: str,
    code: str,
    code_verifier: str,
) -> dict[str, Any]:
    """Exchange an authorization code and code_verifier for OAuth2 tokens and account info."""
    token_url = f"{auth_domain.rstrip('/')}/oauth2/v3/token"
    body = {
        "grant_type": "authorization_code",
        "client_id": OAUTH_CLIENT_ID,
        "code": code,
        "code_verifier": code_verifier,
        "redirect_uri": OAUTH_REDIRECT_URI,
    }
    try:
        response = await client.post(token_url, json=body)
    except httpx.HTTPError as err:
        raise TeslaOAuthConnectionError(f"Token request failed: {err}") from err

    status = response.status_code
    if status == 429 or status >= 500:
        raise TeslaOAuthConnectionError(f"Token service error (HTTP {status})")

    try:
        payload = response.json()
    except ValueError as err:
        raise TeslaOAuthConnectionError(
            f"Invalid JSON from token endpoint (HTTP {status})"
        ) from err

    if not isinstance(payload, dict):
        raise TeslaOAuthConnectionError(
            f"Unexpected token response format (HTTP {status})"
        )

    if status in (400, 401, 403) or payload.get("error") in AUTH_ERROR_CODES:
        detail = payload.get("error_description") or payload.get("error") or status
        raise TeslaOAuthAuthError(f"Token exchange failed: {detail}")
    if status >= 400:
        raise TeslaOAuthConnectionError(f"Token exchange error (HTTP {status})")

    access_token = payload.get("access_token")
    refresh_token = payload.get("refresh_token")
    if not isinstance(access_token, str) or not access_token:
        raise TeslaOAuthConnectionError(
            "Token response missing valid access_token"
        )
    if not isinstance(refresh_token, str) or not refresh_token:
        raise TeslaOAuthConnectionError(
            "Token response missing valid refresh_token"
        )

    access_payload = decode_jwt_payload(access_token)
    id_token = payload.get("id_token")
    id_payload = decode_jwt_payload(id_token) if isinstance(id_token, str) else {}

    exp_value = access_payload.get("exp")
    if isinstance(exp_value, (int, float)) and not isinstance(exp_value, bool):
        expiration = float(exp_value)
    else:
        try:
            expires_in = int(payload.get("expires_in", DEFAULT_TOKEN_TTL_SECONDS))
        except (TypeError, ValueError):
            expires_in = DEFAULT_TOKEN_TTL_SECONDS
        expiration = time.time() + expires_in

    email = id_payload.get("email") or access_payload.get("email") or ""
    account_id = access_payload.get("sub") or id_payload.get("sub") or ""

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expiration": expiration,
        "email": email if isinstance(email, str) else "",
        "account_id": account_id if isinstance(account_id, str) else "",
    }
