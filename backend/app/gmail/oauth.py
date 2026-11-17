"""Google OAuth 2.0 for a web server app, with PKCE (D-002). Plain HTTPS calls, no Google SDK."""

import base64
import contextlib
import hashlib
import secrets
from urllib.parse import urlencode

import httpx

from app.config import get_settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - an address, not a secret
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPE = "https://www.googleapis.com/auth/gmail.modify"
TIMEOUT = httpx.Timeout(20.0)


class OAuthError(Exception):
    """Google refused, or answered something unexpected. The message is safe to show."""


def new_pkce() -> tuple[str, str]:
    """(code_verifier, code_challenge) for S256."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def authorize_url(redirect_uri: str, state: str, challenge: str) -> str:
    params = {
        "client_id": get_settings().google_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        # Always show the consent screen, so Google always returns a refresh token.
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _token_request(data: dict[str, str]) -> dict:
    s = get_settings()
    data = {**data, "client_id": s.google_client_id, "client_secret": s.google_client_secret}
    try:
        response = httpx.post(TOKEN_URL, data=data, timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        raise OAuthError("Could not reach Google.") from exc
    if response.status_code != 200:
        try:
            reason = response.json().get("error", "")
        except ValueError:
            reason = ""
        raise OAuthError(f"Google refused ({response.status_code} {reason}).".replace(" )", ")"))
    return response.json()


def exchange_code(code: str, verifier: str, redirect_uri: str) -> dict:
    """The authorisation code for tokens: {access_token, expires_in, refresh_token, scope}."""
    return _token_request(
        {
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    )


def refresh_access_token(refresh_token: str) -> tuple[str, int]:
    """A new access token: (token, seconds it lasts)."""
    data = _token_request({"refresh_token": refresh_token, "grant_type": "refresh_token"})
    return data["access_token"], int(data.get("expires_in", 3600))


def revoke(token: str) -> None:
    """Best effort: tell Google to end the app's access."""
    with contextlib.suppress(httpx.HTTPError):
        httpx.post(REVOKE_URL, data={"token": token}, timeout=TIMEOUT)
