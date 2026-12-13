import hashlib
import hmac
import logging

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from helpers.config import Setting, get_setting

logger = logging.getLogger("uvicorn.error")

# Clients send the key in this header: "X-API-Key: <key>"
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def require_api_key(
    api_key: str = Security(api_key_header),
    setting: Setting = Depends(get_setting),
):
    """Reject the request unless it carries the correct X-API-Key header.

    Fails closed: if API_KEY is not configured on the server, every protected
    request is refused instead of the API silently becoming public.
    """
    if not setting.API_KEY:
        logger.error("API_KEY is not configured; refusing protected request.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server authentication is not configured",
        )

    # compare_digest takes the same time whether the key is right or wrong,
    # so an attacker cannot guess it character by character from timings.
    if not api_key or not hmac.compare_digest(
        api_key.encode("utf-8"), setting.API_KEY.encode("utf-8")
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )


def is_valid_meta_signature(raw_body: bytes, signature_header: str, app_secret: str) -> bool:
    """Check Meta's X-Hub-Signature-256 header.

    Meta signs every webhook body with HMAC-SHA256 using the app secret and
    sends "sha256=<hex digest>". Only Meta knows the secret, so a matching
    signature proves the request really came from Meta and was not altered.
    """
    if not app_secret or not signature_header or not signature_header.startswith("sha256="):
        return False

    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    received = signature_header[len("sha256="):]
    return hmac.compare_digest(expected, received)
