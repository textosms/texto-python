import hashlib
import hmac
import json

import pytest

from texto import is_inbound_event, parse_webhook_event, verify_webhook_signature

SECRET = "whsec_test"


def sign(payload, secret=SECRET):
    body = payload.encode("utf-8") if isinstance(payload, str) else payload
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


class TestVerifyWebhookSignature:
    def test_accepts_prefixed_and_bare_signature(self):
        body = json.dumps({"event": "message.inbound"})
        digest = sign(body)
        assert verify_webhook_signature(body, f"sha256={digest}", SECRET) is True
        assert verify_webhook_signature(body, digest, SECRET) is True

    def test_accepts_bytes_payload(self):
        body = b'{"event":"message.inbound"}'
        assert verify_webhook_signature(body, f"sha256={sign(body)}", SECRET) is True

    def test_accepts_uppercase_hex_digest(self):
        body = '{"event":"message.inbound"}'
        header = f"sha256={sign(body).upper()}"
        assert verify_webhook_signature(body, header, SECRET) is True

    def test_trims_surrounding_whitespace(self):
        body = '{"event":"message.inbound"}'
        header = f"  sha256={sign(body)}  "
        assert verify_webhook_signature(body, header, SECRET) is True

    @pytest.mark.parametrize("signature", [None, "", "   ", "sha256=", "deadbeef"])
    def test_rejects_missing_or_wrong_signature(self, signature):
        body = '{"event":"message.inbound"}'
        assert verify_webhook_signature(body, signature, SECRET) is False

    def test_rejects_wrong_secret(self):
        body = '{"event":"message.inbound"}'
        assert verify_webhook_signature(body, f"sha256={sign(body)}", "other") is False

    @pytest.mark.parametrize("signature", [b"", b"\xff\xfe"])
    def test_rejects_unusable_byte_signature(self, signature):
        body = '{"event":"message.inbound"}'
        assert verify_webhook_signature(body, signature, SECRET) is False


class TestParseWebhookEvent:
    def test_parses_verified_payload(self):
        body = json.dumps({"event": "message.inbound", "from": "0400000000"})
        event = parse_webhook_event(body, f"sha256={sign(body)}", SECRET)
        assert event == {"event": "message.inbound", "from": "0400000000"}

    def test_parses_bytes_payload(self):
        body = b'{"event":"message.inbound"}'
        event = parse_webhook_event(body, sign(body), SECRET)
        assert event == {"event": "message.inbound"}

    def test_skips_verification_without_secret(self):
        body = json.dumps({"event": "message.inbound"})
        assert parse_webhook_event(body, None, None) == {"event": "message.inbound"}

    def test_rejects_wrong_signature(self):
        body = json.dumps({"event": "message.inbound"})
        with pytest.raises(ValueError, match="verification failed"):
            parse_webhook_event(body, "sha256=" + "0" * 64, SECRET)

    def test_rejects_missing_signature_when_secret_set(self):
        body = json.dumps({"event": "message.inbound"})
        with pytest.raises(ValueError, match="verification failed"):
            parse_webhook_event(body, None, SECRET)

    def test_empty_secret_fails_closed(self):
        body = json.dumps({"event": "message.inbound"})
        with pytest.raises(ValueError, match="secret is empty"):
            parse_webhook_event(body, f"sha256={sign(body)}", "")

    @pytest.mark.parametrize("payload", ["[1, 2, 3]", '"hello"', "42", "null", "true"])
    def test_rejects_non_object_json(self, payload):
        with pytest.raises(ValueError, match="JSON object"):
            parse_webhook_event(payload, None, None)

    def test_rejects_invalid_json(self):
        with pytest.raises(ValueError):
            parse_webhook_event("{not json", None, None)


class TestIsInboundEvent:
    def test_inbound_event(self):
        assert is_inbound_event({"event": "message.inbound"}) is True

    @pytest.mark.parametrize("event", [{"event": "message.delivery_receipt"}, {}, {"event": None}])
    def test_other_events(self, event):
        assert is_inbound_event(event) is False

    @pytest.mark.parametrize("event", [None, [1, 2], "message.inbound", 42])
    def test_rejects_non_objects(self, event):
        with pytest.raises(ValueError, match="JSON object"):
            is_inbound_event(event)
