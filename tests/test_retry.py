from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest
import requests
import responses

import texto.client as client_module
from texto import (
    Texto,
    TextoConnectionError,
    TextoRateLimitError,
    TextoServerError,
)
from texto.client import _parse_retry_after

BASE = "https://api.texto.com.au"


@pytest.fixture
def sleeps(monkeypatch):
    recorded = []
    monkeypatch.setattr(client_module.time, "sleep", recorded.append)
    return recorded


class TestParseRetryAfter:
    @pytest.mark.parametrize(
        "header, expected",
        [
            ("0", 0.0),
            ("60", 60.0),
            (" 12 ", 12.0),
            ("1.5", 1.5),
            ("0.25", 0.25),
        ],
    )
    def test_delta_seconds(self, header, expected):
        assert _parse_retry_after(header) == expected

    def test_future_http_date(self):
        header = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=20), usegmt=True)
        seconds = _parse_retry_after(header)
        assert seconds is not None
        assert 0 < seconds <= 30

    def test_past_http_date_clamps_to_zero(self):
        header = format_datetime(datetime.now(timezone.utc) - timedelta(minutes=5), usegmt=True)
        assert _parse_retry_after(header) == 0.0

    @pytest.mark.parametrize("header", [None, "", "   ", "soon", "nan", "inf", "-inf", "not-a-date"])
    def test_unparseable_values(self, header):
        assert _parse_retry_after(header) is None


class TestRetrySchedule:
    @responses.activate
    def test_backoff_schedule(self, sleeps):
        for _ in range(3):
            responses.add(responses.GET, f"{BASE}/balance", json={"error": "boom"}, status=503)
        responses.add(responses.GET, f"{BASE}/balance", json={"credits": 10})

        assert Texto(api_key="txt_test", max_retries=3).balance() == 10
        assert sleeps == [0.5, 1.0, 2.0]
        assert len(responses.calls) == 4

    @responses.activate
    def test_429_retry_waits_for_retry_after_header(self, sleeps):
        responses.add(
            responses.GET,
            f"{BASE}/balance",
            json={"error": "slow down"},
            status=429,
            headers={"Retry-After": "30"},
        )
        responses.add(responses.GET, f"{BASE}/balance", json={"credits": 5})

        assert Texto(api_key="txt_test", max_retries=1).balance() == 5
        assert sleeps == [30.0]

    @responses.activate
    def test_decimal_retry_after_is_honoured(self, sleeps):
        responses.add(
            responses.GET,
            f"{BASE}/balance",
            json={"error": "slow down"},
            status=429,
            headers={"Retry-After": "1.5"},
        )
        responses.add(responses.GET, f"{BASE}/balance", json={"credits": 5})

        assert Texto(api_key="txt_test", max_retries=1).balance() == 5
        assert sleeps == [1.5]

    @responses.activate
    def test_retry_after_below_backoff_uses_backoff(self, sleeps):
        responses.add(
            responses.GET,
            f"{BASE}/balance",
            json={"error": "slow down"},
            status=429,
            headers={"Retry-After": "0"},
        )
        responses.add(responses.GET, f"{BASE}/balance", json={"credits": 5})

        assert Texto(api_key="txt_test", max_retries=1).balance() == 5
        assert sleeps == [0.5]

    @responses.activate
    def test_http_date_retry_after_is_honoured(self, sleeps):
        header = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=15), usegmt=True)
        responses.add(
            responses.GET,
            f"{BASE}/balance",
            json={"error": "slow down"},
            status=429,
            headers={"Retry-After": header},
        )
        responses.add(responses.GET, f"{BASE}/balance", json={"credits": 5})

        assert Texto(api_key="txt_test", max_retries=1).balance() == 5
        assert len(sleeps) == 1
        assert 10 <= sleeps[0] <= 20

    @responses.activate
    def test_post_is_not_retried(self, sleeps):
        responses.add(responses.POST, f"{BASE}/send", json={"error": "boom"}, status=503)

        with pytest.raises(TextoServerError):
            Texto(api_key="txt_test", max_retries=2).send(to="0400000000", message="hi")
        assert len(responses.calls) == 1
        assert sleeps == []

    @responses.activate
    def test_idempotency_key_enables_post_retry(self, sleeps):
        responses.add(responses.POST, f"{BASE}/send", json={"error": "boom"}, status=503)
        responses.add(responses.POST, f"{BASE}/send", json={"message_id": "m1"})

        result = Texto(api_key="txt_test", max_retries=1).request(
            "POST", "/send", json_body={"to": "0400000000", "message": "hi"}, idempotency_key="abc"
        )

        assert result == {"message_id": "m1"}
        assert len(responses.calls) == 2
        assert [call.request.headers["Idempotency-Key"] for call in responses.calls] == ["abc", "abc"]

    @responses.activate
    def test_lowercase_method_is_retried(self, sleeps):
        responses.add(responses.GET, f"{BASE}/balance", json={"error": "boom"}, status=503)
        responses.add(responses.GET, f"{BASE}/balance", json={"credits": 10})

        assert Texto(api_key="txt_test", max_retries=1).request("get", "/balance") == {"credits": 10}
        assert len(responses.calls) == 2
        assert sleeps == [0.5]

    def test_connection_error_is_retried_then_raised(self, monkeypatch, sleeps):
        texto = Texto(api_key="txt_test", max_retries=2)
        attempts = []

        def fake_request(*args, **kwargs):
            attempts.append(args)
            raise requests.ConnectionError("network down")

        monkeypatch.setattr(texto.session, "request", fake_request)

        with pytest.raises(TextoConnectionError):
            texto.balance()
        assert len(attempts) == 3
        assert sleeps == [0.5, 1.0]


class TestErrorDetails:
    @responses.activate
    def test_rate_limit_error_exposes_decimal_retry_after(self):
        responses.add(
            responses.GET,
            f"{BASE}/balance",
            json={"error": "slow down"},
            status=429,
            headers={"Retry-After": "2.5"},
        )
        with pytest.raises(TextoRateLimitError) as exc:
            Texto(api_key="txt_test", max_retries=0).balance()
        assert exc.value.retry_after == 2.5

    @responses.activate
    def test_rate_limit_error_exposes_date_retry_after(self):
        header = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=10), usegmt=True)
        responses.add(
            responses.GET,
            f"{BASE}/balance",
            json={"error": "slow down"},
            status=429,
            headers={"Retry-After": header},
        )
        with pytest.raises(TextoRateLimitError) as exc:
            Texto(api_key="txt_test", max_retries=0).balance()
        assert exc.value.retry_after is not None
        assert 5 <= exc.value.retry_after <= 15

    @responses.activate
    def test_final_retryable_error_carries_request_id_and_retry_after(self, sleeps):
        for _ in range(2):
            responses.add(
                responses.GET,
                f"{BASE}/balance",
                json={"error": "slow down"},
                status=429,
                headers={"Retry-After": "60", "X-Request-Id": "req_123"},
            )

        with pytest.raises(TextoRateLimitError) as exc:
            Texto(api_key="txt_test", max_retries=1).balance()
        assert exc.value.request_id == "req_123"
        assert exc.value.retry_after == 60.0
        assert sleeps == [60.0]
