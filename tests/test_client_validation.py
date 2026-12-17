import json

import pytest
import requests
import responses

from texto import Texto

BASE = "https://api.texto.com.au"


class TestConstructor:
    @pytest.mark.parametrize("api_key", [None, "", "   ", 123])
    def test_rejects_missing_api_key(self, api_key):
        with pytest.raises(ValueError, match="API key"):
            Texto(api_key=api_key)

    @pytest.mark.parametrize("base_url", [None, "", "   ", "api.texto.com.au", "ftp://api.texto.com.au"])
    def test_rejects_invalid_base_url(self, base_url):
        with pytest.raises(ValueError, match="base_url"):
            Texto(api_key="txt_test", base_url=base_url)

    def test_strips_trailing_slash_from_base_url(self):
        assert Texto(api_key="txt_test", base_url="https://example.test/").base_url == "https://example.test"

    @pytest.mark.parametrize("max_retries", [-1, 1.5, "2", True, False, None])
    def test_rejects_invalid_max_retries(self, max_retries):
        with pytest.raises(ValueError, match="max_retries"):
            Texto(api_key="txt_test", max_retries=max_retries)

    def test_accepts_zero_max_retries(self):
        assert Texto(api_key="txt_test", max_retries=0).max_retries == 0

    @pytest.mark.parametrize("timeout", [0, -1, -0.5, float("nan"), float("inf"), "5", True, None])
    def test_rejects_invalid_timeout(self, timeout):
        with pytest.raises(ValueError, match="timeout"):
            Texto(api_key="txt_test", timeout=timeout)

    @pytest.mark.parametrize("timeout", [0.5, 5, 30.0])
    def test_accepts_positive_timeout(self, timeout):
        assert Texto(api_key="txt_test", timeout=timeout).timeout == timeout


class TestSessionLifecycle:
    def test_closes_own_session_on_exit(self):
        texto = Texto(api_key="txt_test")
        closed = []
        texto.session.close = lambda: closed.append(True)
        with texto as entered:
            assert entered is texto
        assert closed == [True]

    def test_does_not_close_caller_session(self):
        session = requests.Session()
        closed = []
        session.close = lambda: closed.append(True)
        with Texto(api_key="txt_test", session=session):
            pass
        assert closed == []

    def test_closes_when_body_raises(self):
        texto = Texto(api_key="txt_test")
        closed = []
        texto.session.close = lambda: closed.append(True)
        with pytest.raises(RuntimeError):
            with texto:
                raise RuntimeError("boom")
        assert closed == [True]


class TestRequestArguments:
    @responses.activate
    def test_rejects_empty_method(self):
        with pytest.raises(ValueError, match="method"):
            Texto(api_key="txt_test").request("", "/balance")

    @responses.activate
    def test_rejects_non_string_method(self):
        with pytest.raises(ValueError, match="method"):
            Texto(api_key="txt_test").request(123, "/balance")

    @responses.activate
    def test_rejects_path_without_leading_slash(self):
        with pytest.raises(ValueError, match="path"):
            Texto(api_key="txt_test").request("GET", "balance")

    @responses.activate
    def test_accepts_lowercase_method(self):
        responses.add(responses.GET, f"{BASE}/balance", json={"credits": 10})
        assert Texto(api_key="txt_test").request("get", "/balance") == {"credits": 10}
        assert responses.calls[0].request.method == "GET"


class TestPathEscaping:
    @responses.activate
    def test_message_id_slash_is_encoded(self):
        responses.add(responses.GET, f"{BASE}/message/a%2Fb", json={"message_id": "a/b"})
        assert Texto(api_key="txt_test").get_message("a/b") == {"message_id": "a/b"}
        assert responses.calls[0].request.url == f"{BASE}/message/a%2Fb"

    @responses.activate
    def test_message_id_query_is_encoded(self):
        responses.add(responses.GET, f"{BASE}/message/x%3Flimit%3D500", json={"ok": True})
        Texto(api_key="txt_test").get_message("x?limit=500")
        url = responses.calls[0].request.url
        assert url == f"{BASE}/message/x%3Flimit%3D500"

    @responses.activate
    def test_account_id_is_encoded_on_nested_paths(self):
        responses.add(responses.GET, f"{BASE}/account/acc%2F1/balance", json={"credits": 7})
        assert Texto(api_key="txt_test").account_balance("acc/1") == 7

    @responses.activate
    def test_remove_user_and_revoke_key_encode_ids(self):
        responses.add(responses.DELETE, f"{BASE}/account/a%2Fb/users/m%2F1", json={"ok": True})
        responses.add(responses.DELETE, f"{BASE}/account/a%2Fb/key/k%3F1", json={"ok": True})
        texto = Texto(api_key="txt_test")
        texto.remove_user("a/b", "m/1")
        texto.revoke_key("a/b", "k?1")
        assert [call.request.url for call in responses.calls] == [
            f"{BASE}/account/a%2Fb/users/m%2F1",
            f"{BASE}/account/a%2Fb/key/k%3F1",
        ]

    @responses.activate
    def test_numeric_ids_are_accepted(self):
        responses.add(responses.GET, f"{BASE}/message/42", json={"message_id": "42"})
        assert Texto(api_key="txt_test").get_message(42) == {"message_id": "42"}

    @pytest.mark.parametrize("value", [None, "", "   ", True, 1.5, ["a"]])
    def test_rejects_invalid_ids(self, value):
        with pytest.raises(ValueError, match="message_id"):
            Texto(api_key="txt_test").get_message(value)


class TestSendValidation:
    @pytest.mark.parametrize(
        "kwargs, name",
        [
            ({"to": "", "message": "hi"}, "to"),
            ({"to": "   ", "message": "hi"}, "to"),
            ({"to": 61400000000, "message": "hi"}, "to"),
            ({"to": "0400000000", "message": ""}, "message"),
            ({"to": "0400000000", "message": "  "}, "message"),
            ({"to": "0400000000", "message": None}, "message"),
            ({"to": "0400000000", "message": 42}, "message"),
        ],
    )
    @responses.activate
    def test_rejects_bad_arguments_before_sending(self, kwargs, name):
        with pytest.raises(ValueError, match=name):
            Texto(api_key="txt_test").send(**kwargs)
        assert len(responses.calls) == 0


class TestSendBatchValidation:
    @pytest.mark.parametrize("recipients", ["0400000000", b"0400000000", {"phone": "0400000000"}, None, 42])
    def test_rejects_non_list_recipients(self, recipients):
        with pytest.raises(ValueError, match="recipients"):
            Texto(api_key="txt_test").send_batch(message="hi", recipients=recipients)

    def test_rejects_empty_recipients(self):
        with pytest.raises(ValueError, match="at least one"):
            Texto(api_key="txt_test").send_batch(message="hi", recipients=[])

    def test_rejects_more_than_max_recipients(self):
        with pytest.raises(ValueError, match="1000"):
            Texto(api_key="txt_test").send_batch(message="hi", recipients=["0400"] * 1001)

    @pytest.mark.parametrize(
        "recipient",
        [
            {},
            {"phone": ""},
            {"phone": "  "},
            {"phone": 61400000000},
            {"merge_data": {"name": "Sam"}},
            None,
            42,
        ],
    )
    def test_rejects_invalid_recipient_objects(self, recipient):
        with pytest.raises(ValueError, match="recipients\\[1\\]"):
            Texto(api_key="txt_test").send_batch(message="hi", recipients=["0400000000", recipient])

    @responses.activate
    def test_accepts_phone_strings_and_dicts(self):
        responses.add(responses.POST, f"{BASE}/send-batch", json={"ok": True})
        recipients = ["0400000001", {"phone": "0400000002", "merge_data": {"name": "Alex"}}]
        assert Texto(api_key="txt_test").send_batch(message="Hi {name}", recipients=tuple(recipients)) == {"ok": True}
        body = json.loads(responses.calls[0].request.body)
        assert body["recipients"] == recipients

    @responses.activate
    def test_rejects_empty_message_before_sending(self):
        with pytest.raises(ValueError, match="message"):
            Texto(api_key="txt_test").send_batch(message="", recipients=["0400000000"])
        assert len(responses.calls) == 0
