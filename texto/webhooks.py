"""Helpers for verifying and parsing Texto webhooks."""

import hashlib
import hmac
import json
from typing import Any, Dict, Optional, Union


def verify_webhook_signature(
    payload: Union[str, bytes],
    signature: Optional[str],
    secret: str,
) -> bool:
    """Verify the ``X-Texto-Signature`` header against the raw request body.

    :param payload: Raw request body exactly as received (do not re-serialise).
    :param signature: Value of the ``X-Texto-Signature`` header, e.g. ``sha256=abc...``.
    :param secret: Signing secret shown when you rotated the webhook secret.
    """
    if not signature or not secret:
        return False
    if isinstance(signature, bytes):
        try:
            signature = signature.decode("ascii")
        except UnicodeDecodeError:
            return False
    if not isinstance(signature, str) or not isinstance(secret, str):
        return False
    signature = signature.strip()
    provided = signature[7:] if signature.lower().startswith("sha256=") else signature
    raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    expected = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided.strip().lower(), expected)


def parse_webhook_event(
    payload: Union[str, bytes],
    signature: Optional[str],
    secret: Optional[str],
) -> Dict[str, Any]:
    """Verify (when a secret is supplied) and decode a webhook body.

    An explicitly supplied empty secret is treated as a configuration error
    rather than "no verification". Raises ``ValueError`` when the signature
    does not match or the payload is not a JSON object.
    """
    if secret is not None:
        if not secret:
            raise ValueError("Texto webhook secret is empty; refusing to skip signature verification")
        if not verify_webhook_signature(payload, signature, secret):
            raise ValueError("Texto webhook signature verification failed")
    event = json.loads(payload)
    if not isinstance(event, dict):
        raise ValueError("Texto webhook payload must be a JSON object")
    return event


def is_inbound_event(event: Dict[str, Any]) -> bool:
    """Return True when the event is an inbound (reply) message webhook."""
    if not isinstance(event, dict):
        raise ValueError("event must be a JSON object returned by parse_webhook_event")
    return event.get("event") == "message.inbound"
