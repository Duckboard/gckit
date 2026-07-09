"""
gckit.consolidate
====================
The core of gckit: turn a pile of outstanding invoices and credit
notes into the smallest possible number of GoCardless payments -- one
per customer per charge date, with credits netted off automatically.

This is what directly answers "GoCardless bulk payments for multiple
invoices" (Sage 50's Direct Debit Manager submits one payment per
invoice, so a customer with 15 invoices in a week gets 15 separate
bank debits and 15 sets of bank charges). Pure Python, no dependency
on Sage, GoCardless, or email -- feed it Invoice/Credit/Mandate
objects from wherever your data comes from.
"""

import calendar
import hashlib
from collections import defaultdict, OrderedDict
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Set

from .models import ConsolidatedPayment, Credit, Invoice, Mandate
from .workdays import calculate_charge_date, next_working_day


def _idempotency_key(customer_ref: str, invoice_numbers: List[str]) -> str:
    """
    A stable key for GoCardless's Idempotency-Key header: the same
    customer + the same set of invoice numbers always produces the same
    key, so accidentally submitting the same payment twice (a retried
    request, a re-run after a crash) gets blocked by GoCardless instead
    of double-charging the customer.
    """
    key_source = f"{customer_ref}|{'|'.join(sorted(invoice_numbers))}"
    return hashlib.sha256(key_source.encode()).hexdigest()[:128]


def build_description(invoice_numbers: List[str], credit_numbers: List[str], max_shown: int = 5) -> str:
    inv_list = ", ".join(invoice_numbers[:max_shown])
    if len(invoice_numbers) > max_shown:
        inv_list += f" (+{len(invoice_numbers) - max_shown} more)"
    desc = f"Invoices: {inv_list}"
    if credit_numbers:
        cr_list = ", ".join(credit_numbers[:3])
        desc += f" less credits: {cr_list}"
    return desc


def consolidate_payments(
    invoices: Iterable[Invoice],
    credits: Iterable[Credit],
    mandates: Dict[str, Mandate],
    min_charge_lead_days: int = 3,
    bank_holidays: Optional[Set[date]] = None,
    already_submitted: Optional[Set[str]] = None,
    today: Optional[date] = None,
) -> List[ConsolidatedPayment]:
    """
    Group invoices by (customer, charge date), net off available credits
    against each group, and return one ConsolidatedPayment per group
    with a net amount greater than zero.

    already_submitted: invoice doc_numbers to skip (already sent in a
    previous run -- see gckit.collection_log for tracking these).
    today: injectable for testing; defaults to date.today().

    Invoices for a customer with no entry in `mandates` are skipped
    (nothing to charge them against) -- check the return value's
    coverage against your invoice list if you need to know who was
    skipped this way.
    """
    already_submitted = already_submitted or set()
    bank_holidays = bank_holidays or set()
    today = today or date.today()

    min_charge_date = next_working_day(today + timedelta(days=min_charge_lead_days), bank_holidays)

    last_day_of_month = date(
        today.year, today.month,
        calendar.monthrange(today.year, today.month)[1],
    )

    invoices_by_customer_charge = defaultdict(list)
    for inv in invoices:
        if inv.doc_number in already_submitted:
            continue
        if inv.defer_to_month and inv.due_date > last_day_of_month:
            continue  # picked up in a future month's run instead
        charge = calculate_charge_date(inv.due_date, min_charge_date, bank_holidays, inv.frequency)
        invoices_by_customer_charge[(inv.customer_ref, charge)].append(inv)

    credits_by_customer = defaultdict(list)
    for cr in credits:
        credits_by_customer[cr.customer_ref].append(cr)

    customer_refs = sorted({ref for ref, _ in invoices_by_customer_charge})
    payments: List[ConsolidatedPayment] = []

    for customer_ref in customer_refs:
        mandate = mandates.get(customer_ref)
        if mandate is None:
            continue  # no GoCardless mandate mapped for this customer -- can't charge them

        groups = sorted(
            [(charge_date, invs) for (ref, charge_date), invs in invoices_by_customer_charge.items() if ref == customer_ref],
            key=lambda x: x[0],
        )
        remaining_credits = list(credits_by_customer.get(customer_ref, []))

        for charge_date, group_invoices in groups:
            invoice_total = sum(inv.amount for inv in group_invoices)

            credits_applied: List[Credit] = []
            credit_applied_total = 0.0
            while remaining_credits and credit_applied_total < invoice_total:
                cr = remaining_credits[0]
                needed = invoice_total - credit_applied_total
                if cr.amount <= needed:
                    credits_applied.append(cr)
                    credit_applied_total += cr.amount
                    remaining_credits.pop(0)
                else:
                    credits_applied.append(Credit(cr.customer_ref, cr.doc_number, cr.date, round(needed, 2)))
                    credit_applied_total += needed
                    cr.amount = round(cr.amount - needed, 2)

            net_amount = round(invoice_total - credit_applied_total, 2)
            if net_amount <= 0:
                continue  # fully covered by credits, or credits exceed invoices -- nothing to collect

            invoice_numbers = [inv.doc_number for inv in group_invoices]
            credit_numbers = [cr.doc_number for cr in credits_applied]

            payments.append(
                ConsolidatedPayment(
                    customer_ref=customer_ref,
                    customer_name=mandate.customer_name,
                    customer_email=group_invoices[0].email or mandate.email,
                    customer_cc_email=mandate.cc_email,
                    mandate_id=mandate.mandate_id,
                    charge_date=charge_date,
                    invoice_total=round(invoice_total, 2),
                    credit_total=round(credit_applied_total, 2),
                    net_amount=net_amount,
                    idempotency_key=_idempotency_key(customer_ref, invoice_numbers),
                    invoices=group_invoices,
                    credits=credits_applied,
                    description=build_description(invoice_numbers, credit_numbers),
                )
            )

    payments.sort(key=lambda p: (p.charge_date, p.customer_ref))
    return payments


def merge_small_payments(payments: List[ConsolidatedPayment], min_amount: float = 5.00) -> List[ConsolidatedPayment]:
    """
    GoCardless (and most payment processors) don't like very small
    direct debits, and they're not worth the bank charges either. Any
    payment under min_amount gets folded into that customer's *next*
    scheduled payment; if there isn't one, it's dropped from this run
    (it'll be picked up again once it's no longer the smallest/last
    item, e.g. once a bigger invoice joins it next week).
    """
    if min_amount <= 0:
        return payments

    by_customer: "OrderedDict[str, List[ConsolidatedPayment]]" = OrderedDict()
    for p in payments:
        by_customer.setdefault(p.customer_ref, []).append(p)

    result: List[ConsolidatedPayment] = []
    for customer_ref, customer_payments in by_customer.items():
        i = len(customer_payments) - 1
        while i >= 0:
            p = customer_payments[i]
            if p.net_amount < min_amount:
                if i + 1 < len(customer_payments):
                    target = customer_payments[i + 1]
                    target.invoices.extend(p.invoices)
                    target.credits.extend(p.credits)
                    target.invoice_total = round(target.invoice_total + p.invoice_total, 2)
                    target.credit_total = round(target.credit_total + p.credit_total, 2)
                    target.net_amount = round(target.net_amount + p.net_amount, 2)
                    target.description = build_description(target.invoice_numbers, target.credit_numbers)
                    target.idempotency_key = _idempotency_key(customer_ref, target.invoice_numbers)
                customer_payments.pop(i)
            i -= 1
        result.extend(customer_payments)

    result.sort(key=lambda p: (p.charge_date, p.customer_ref))
    return result
