from datetime import date

import pytest

from gckit.emailer import (
    build_payment_email_body,
    notify_customers,
    send_failed_payments_alert,
    send_summary_email,
)
from gckit.models import ConsolidatedPayment, Invoice


class _FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code

    def json(self):
        return {}

    @property
    def text(self):
        return ""


class _FakeGraphClient:
    def __init__(self, status_code=201):
        self.status_code = status_code
        self.calls = []

    def post(self, path, body):
        self.calls.append((path, body))
        return _FakeResponse(self.status_code)

    @staticmethod
    def error_message(response):
        return "fake error"


@pytest.fixture
def fake_client(monkeypatch):
    import gckit.emailer as emailer_module

    client = _FakeGraphClient()
    monkeypatch.setattr(emailer_module, "_client", lambda: client)
    return client


def _sample_payment(email="customer@example.com", cc=""):
    inv = Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00)
    return ConsolidatedPayment(
        customer_ref="ABC001", customer_name="ABC Distributors", customer_email=email,
        customer_cc_email=cc, mandate_id="MD_ABC001", charge_date=date(2026, 5, 8),
        invoice_total=100.00, credit_total=0.00, net_amount=100.00,
        idempotency_key="abc123", invoices=[inv], credits=[], description="Invoices: 1001",
    )


def test_build_payment_email_body_includes_amount_and_customer():
    body = build_payment_email_body(_sample_payment(), "Test Co Ltd")
    assert "ABC Distributors" in body
    assert "100.00" in body
    assert "Test Co Ltd" in body


def test_notify_customers_draft_mode(fake_client):
    fake_client.status_code = 201
    count = notify_customers([_sample_payment()], "accounts@example.com", "Test Co Ltd", send_live=False)
    assert count == 1
    path, body = fake_client.calls[0]
    assert path == "/users/accounts@example.com/messages"
    assert body["toRecipients"][0]["emailAddress"]["address"] == "customer@example.com"


def test_notify_customers_live_send_mode(fake_client):
    fake_client.status_code = 202
    count = notify_customers([_sample_payment()], "accounts@example.com", "Test Co Ltd", send_live=True)
    assert count == 1
    path, body = fake_client.calls[0]
    assert path == "/users/accounts@example.com/sendMail"
    assert body["saveToSentItems"] is True


def test_notify_customers_skips_missing_email(fake_client):
    count = notify_customers([_sample_payment(email="")], "accounts@example.com", "Test Co Ltd")
    assert count == 0
    assert fake_client.calls == []


def test_notify_customers_uses_default_to_fallback(fake_client):
    fake_client.status_code = 201
    notify_customers([_sample_payment(email="")], "accounts@example.com", "Test Co Ltd", default_to="fallback@example.com")
    _, body = fake_client.calls[0]
    assert body["toRecipients"][0]["emailAddress"]["address"] == "fallback@example.com"


def test_notify_customers_includes_cc(fake_client):
    fake_client.status_code = 201
    notify_customers([_sample_payment(cc="cc@example.com")], "accounts@example.com", "Test Co Ltd")
    _, body = fake_client.calls[0]
    assert body["ccRecipients"][0]["emailAddress"]["address"] == "cc@example.com"


def test_send_summary_email_empty_payments_returns_false(fake_client):
    assert send_summary_email([], "accounts@example.com", "andrew@example.com") is False


def test_send_summary_email_success(fake_client):
    fake_client.status_code = 202
    assert send_summary_email([_sample_payment()], "accounts@example.com", "andrew@example.com") is True


def test_send_failed_payments_alert_empty_returns_false(fake_client):
    assert send_failed_payments_alert([], "accounts@example.com", "ar@example.com") is False


def test_send_failed_payments_alert_success(fake_client):
    fake_client.status_code = 202
    failed = [{"customer_ref": "ABC001", "invoice_number": "1001", "amount_pence": 10000,
               "charge_date": "2026-05-08", "gc_id": "PM1"}]
    assert send_failed_payments_alert(failed, "accounts@example.com", "ar@example.com") is True
