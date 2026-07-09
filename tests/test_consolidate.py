from datetime import date

from gckit.consolidate import build_description, consolidate_payments, merge_small_payments
from gckit.models import Credit, Invoice, Mandate


def _mandate(ref, name="Test Customer"):
    return Mandate(account_ref=ref, mandate_id=f"MD_{ref}", customer_name=name, email="accounts@example.com")


def test_multiple_invoices_same_week_become_one_payment():
    """The core pain point: a customer with several invoices due the same
    week gets ONE consolidated payment, not one per invoice."""
    invoices = [
        Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00),
        Invoice("ABC001", "1002", date(2026, 5, 3), date(2026, 5, 8), 50.00),
        Invoice("ABC001", "1003", date(2026, 5, 4), date(2026, 5, 8), 25.00),
    ]
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments(invoices, [], mandates, min_charge_lead_days=1, today=date(2026, 5, 1))

    assert len(payments) == 1
    assert payments[0].net_amount == 175.00
    assert sorted(payments[0].invoice_numbers) == ["1001", "1002", "1003"]


def test_credits_netted_off_automatically():
    invoices = [Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00)]
    credits = [Credit("ABC001", "CN-1", date(2026, 5, 2), 30.00)]
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments(invoices, credits, mandates, min_charge_lead_days=1, today=date(2026, 5, 1))

    assert len(payments) == 1
    assert payments[0].net_amount == 70.00
    assert payments[0].credit_numbers == ["CN-1"]


def test_credits_exactly_covering_invoice_produce_no_payment():
    invoices = [Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00)]
    credits = [Credit("ABC001", "CN-1", date(2026, 5, 2), 100.00)]
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments(invoices, credits, mandates, min_charge_lead_days=1, today=date(2026, 5, 1))

    assert payments == []


def test_credits_exceeding_invoices_produce_no_payment_and_no_negative():
    invoices = [Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 50.00)]
    credits = [Credit("ABC001", "CN-1", date(2026, 5, 2), 100.00)]
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments(invoices, credits, mandates, min_charge_lead_days=1, today=date(2026, 5, 1))

    assert payments == []


def test_partial_credit_split_across_two_invoices():
    invoices = [
        Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00),
        Invoice("ABC001", "1002", date(2026, 5, 1), date(2026, 5, 8), 50.00),
    ]
    credits = [Credit("ABC001", "CN-1", date(2026, 5, 2), 120.00)]
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments(invoices, credits, mandates, min_charge_lead_days=1, today=date(2026, 5, 1))

    assert len(payments) == 1
    assert payments[0].net_amount == 30.00  # 150 - 120
    assert payments[0].credit_total == 120.00


def test_customer_with_no_mandate_is_skipped():
    invoices = [Invoice("NOMANDATE", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00)]
    payments = consolidate_payments(invoices, [], {}, min_charge_lead_days=1, today=date(2026, 5, 1))
    assert payments == []


def test_already_submitted_invoice_excluded():
    invoices = [Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00)]
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments(
        invoices, [], mandates, min_charge_lead_days=1,
        already_submitted={"1001"}, today=date(2026, 5, 1),
    )
    assert payments == []


def test_monthly_frequency_defers_future_month_invoice():
    invoices = [Invoice(
        "ABC001", "1001", date(2026, 5, 1), date(2026, 6, 15), 100.00,
        frequency="monthly", defer_to_month=True,
    )]
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments(invoices, [], mandates, min_charge_lead_days=1, today=date(2026, 5, 1))
    assert payments == []  # due date is next month -- picked up in that month's run instead


def test_monthly_frequency_included_when_due_this_month():
    invoices = [Invoice(
        "ABC001", "1001", date(2026, 5, 1), date(2026, 5, 15), 100.00,
        frequency="monthly", defer_to_month=True,
    )]
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments(invoices, [], mandates, min_charge_lead_days=1, today=date(2026, 5, 1))
    assert len(payments) == 1


def test_different_customers_never_merged():
    invoices = [
        Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00),
        Invoice("DEF002", "2001", date(2026, 5, 1), date(2026, 5, 8), 200.00),
    ]
    mandates = {"ABC001": _mandate("ABC001"), "DEF002": _mandate("DEF002")}

    payments = consolidate_payments(invoices, [], mandates, min_charge_lead_days=1, today=date(2026, 5, 1))

    assert len(payments) == 2
    refs = {p.customer_ref for p in payments}
    assert refs == {"ABC001", "DEF002"}


def test_idempotency_key_stable_for_same_invoice_set():
    invoices = [Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 100.00)]
    mandates = {"ABC001": _mandate("ABC001")}

    p1 = consolidate_payments(invoices, [], mandates, min_charge_lead_days=1, today=date(2026, 5, 1))
    p2 = consolidate_payments(invoices, [], mandates, min_charge_lead_days=1, today=date(2026, 5, 1))

    assert p1[0].idempotency_key == p2[0].idempotency_key


def test_build_description_truncates_long_invoice_list():
    desc = build_description([str(n) for n in range(1, 8)], [])
    assert "(+2 more)" in desc


def test_merge_small_payments_folds_into_next():
    small = Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 1), 2.00)
    big = Invoice("ABC001", "1002", date(2026, 5, 1), date(2026, 5, 8), 50.00)
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments([small, big], [], mandates, min_charge_lead_days=1, today=date(2026, 5, 1))
    merged = merge_small_payments(payments, min_amount=5.00)

    assert len(merged) == 1
    assert merged[0].net_amount == 52.00
    assert sorted(merged[0].invoice_numbers) == ["1001", "1002"]


def test_merge_small_payments_drops_when_no_later_payment():
    small = Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 2.00)
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments([small], [], mandates, min_charge_lead_days=1, today=date(2026, 5, 1))
    merged = merge_small_payments(payments, min_amount=5.00)

    assert merged == []


def test_merge_small_payments_disabled_with_zero_min():
    small = Invoice("ABC001", "1001", date(2026, 5, 1), date(2026, 5, 8), 2.00)
    mandates = {"ABC001": _mandate("ABC001")}

    payments = consolidate_payments([small], [], mandates, min_charge_lead_days=1, today=date(2026, 5, 1))
    merged = merge_small_payments(payments, min_amount=0)

    assert len(merged) == 1
