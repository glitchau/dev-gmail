"""Authenticator-app codes (TOTP, RFC 6238): 6 digits, 30-second steps, one step of drift."""

import hmac
import time

import pyotp
import segno

ISSUER = "dev-gmail"
STEP_SECONDS = 30


def new_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, username: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name=ISSUER)


def qr_data_uri(uri: str) -> str:
    """The otpauth:// URI as an SVG QR code, ready for an <img src>.

    It must be a standalone SVG with its xmlns: browsers draw nothing for an SVG image without it
    (the first version used svg_inline, which omits it).
    """
    return segno.make(uri, error="m").svg_data_uri(
        scale=5, border=2, dark="#0f172a", light="#ffffff"
    )


def matching_step(secret: str, code: str, now: float | None = None) -> int | None:
    """The time step `code` is valid for (now, or one step either side), or None."""
    code = code.strip().replace(" ", "")
    if len(code) != 6 or not code.isdigit():
        return None
    totp = pyotp.TOTP(secret)
    step = int((time.time() if now is None else now) // STEP_SECONDS)
    for candidate in (step, step - 1, step + 1):
        if hmac.compare_digest(totp.generate_otp(candidate), code):
            return candidate
    return None
