from datetime import date
from types import SimpleNamespace

import gocardless_pro

from gckit.gc_client import extract_invoice_numbers, fetch_already_requested, send_payments
from gckit.models import ConsolidatedPayment, Credit, Invoice


def _payment(metadata=None, description="", mandate="MD_ABC001", amount=1000, charge_date="2026-05-08", id_="PM1"):
    return SimpleNamespace(
        metadata=metadata or {}, description=description, amount=amount,
        charge_date=charge_date, id=id_, links=SimpleNamespace(mandate=mandate),
    )


def test_extract_invoice_numbers_from_metadata():
    p = _payment(metadata={"invoices": "1001,1002|total=150.00"})
    assert extract_invoice_numbers(p) == {"1001", "1002"}


def test_extract_invoice_numbers_from_description_fallback():
    p = _payment(description="Invoice 1234")
    assert extract_invoice_numbers(p) == {"1234"}


def test_extract_invoice_numbers_bare_digit_description():
    p = _payment(description="1234")
    assert extract_invoice_numbers(p) == {"1234"}


class _FakePaymentsResource:
    def __init__(self, by_status):
        self._by_status = by_status

    def all(self, params=None):
        status = (params or {}).get("status")
        return self._by_status.get(status, [])


class _FakeClient:
    def __init__(self, by_status):
        self.payments = _FakePaymentsResource(by_status)


def test_fetch_already_requested_excludes_active_and_failed():
    by_status = {
        "submitted": [_payment(metadata={"invoices": "1001|total=100"})],
        "failed": [_payment(metadata={"invoices": "1002|total=50"}, mandate="MD_ABC001")],
    }
    client = _FakeClient(by_status)

    excluded, failed_details = fetch_already_requested(client, {"MD_ABC001": "ABC001"})

    assert "1001" in excluded
    assert "1002" in excluded
    assert failed_details[0]["customer_ref"] == "ABC001"
    assert failed_details[0]["invoice_number"] == "1002"


def test_fetch_already_requested_empty_when_nothing_found():
    client = _FakeClient({})
    excluded, failed_details = fetch_already_requested(client, {})
    assert excluded == set()
    assert failed_details == []


class _FakePaymentsCreate:
    def __init__(self, behavior):
        self.behavior = behavior  # function(params, headers) -> payment or raises

    def create(self, params, headers):
        return self.behavior(params, headers)


class _FakeSendClient:
    def __init__(self, behavior):
        self.payments = _FakePaymentsCreate(behavior)


def _sample_payment():
    inv = Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00)
    return ConsolidatedPayment(
        customer_ref="ABC001", customer_name="ABC Distributors", customer_email="a@example.com",
        customer_cc_email="", mandate_id="MD_ABC001", charge_date=date(2026, 5, 8),
        invoice_total=100.00, credit_total=0.00, net_amount=100.00,
        idempotency_key="abc123", invoices=[inv], credits=[], description="Invoices: 1001",
    )


def test_send_payments_success():
    def behavior(params, headers):
        assert params["amount"] == 10000
        assert headers["Idempotency-Key"] == "abc123"
        return SimpleNamespace(id="PM999")

    client = _FakeSendClient(behavior)
    results = send_payments(client, [_sample_payment()])

    assert results[0]["status"] == "sent"
    assert results[0]["gc_payment_id"] == "PM999"


def test_send_payments_duplicate_blocked():
    def behavior(params, headers):
        raise gocardless_pro.errors.InvalidStateError({"message": "duplicate", "errors": []})

    client = _FakeSendClient(behavior)
    results = send_payments(client, [_sample_payment()])
    assert results[0]["status"] == "duplicate_blocked"


def test_send_payments_validation_failure():
    def behavior(params, headers):
        raise gocardless_pro.errors.ValidationFailedError({"message": "bad mandate", "errors": []})

    client = _FakeSendClient(behavior)
    results = send_payments(client, [_sample_payment()])
    assert results[0]["status"] == "failed_validation"
    assert results[0]["error"] == "bad mandate"
