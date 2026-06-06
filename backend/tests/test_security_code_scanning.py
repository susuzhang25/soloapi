import hashlib

from django.http import QueryDict
from gateway.services.api_keys import api_key_digest, api_key_digest_candidates, legacy_api_key_digest

from apps.payment.views import _cashier_qr_payload, _html_response, _json_for_script


class DummyRequest:
    GET = QueryDict("", mutable=True)


def test_api_key_digest_uses_secret_key(settings):
    settings.SECRET_KEY = "secret-one"
    first = api_key_digest("sk-test-token")
    settings.SECRET_KEY = "secret-two"
    second = api_key_digest("sk-test-token")

    assert first != second
    assert first != hashlib.sha256(b"sk-test-token", usedforsecurity=False).hexdigest()


def test_api_key_digest_candidates_include_legacy_hash(settings):
    settings.SECRET_KEY = "secret-one"
    raw = "sk-test-token"

    assert api_key_digest_candidates(raw) == [api_key_digest(raw), legacy_api_key_digest(raw)]


def test_checkout_qr_payload_uses_data_url_not_html_fragment(monkeypatch):
    monkeypatch.setattr(
        "apps.payment.views.PaymentService.build_public_url",
        lambda request, path: f"https://example.test{path}",
    )
    payload = _cashier_qr_payload(DummyRequest(), payway="alipay")

    assert payload["qr_data_url"].startswith("data:image/svg+xml;base64,")
    assert "qr_svg" not in payload


def test_json_for_script_escapes_script_end_tag():
    assert "</script>" not in _json_for_script({"value": "</script><script>alert(1)</script>"})


def test_html_response_escapes_plain_content():
    response = _html_response("<script>alert(1)</script>")

    assert response.content.decode() == "&lt;script&gt;alert(1)&lt;/script&gt;"
