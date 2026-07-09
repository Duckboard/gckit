"""
gckit.gc_client
==================
Thin wrapper around the official gocardless_pro client for the two
things gckit needs: checking what's already been requested (so a
re-run never double-charges), and submitting consolidated payments
with an idempotency key.

Requires: pip install gocardless_pro
"""

import re
from typing import Dict, List, Set, Tuple

from .models import ConsolidatedPayment


def make_client(access_token: str, environment: str = "sandbox"):
    """environment: "sandbox" or "live". Sandbox uses fake money -- always
    test there first."""
    import gocardless_pro
    return gocardless_pro.Client(access_token=access_token, environment=environment)


def extract_invoice_numbers(payment) -> Set[str]:
    """
    Pull invoice numbers back out of a GoCardless payment's metadata
    (or, failing that, its description) -- used to work out which
    invoices already have a payment request against them.
    """
    numbers: Set[str] = set()
    if payment.metadata:
        invoices_str = payment.metadata.get("invoices", "")
        if invoices_str:
            for num in invoices_str.split("|")[0].split(","):
                num = num.strip()
                if num:
                    numbers.add(num)
    desc = payment.description or ""
    if desc:
        numbers.update(re.findall(r"(?:invoice|inv)\s*(\d+)", desc, re.IGNORECASE))
        if desc.strip().isdigit():
            numbers.add(desc.strip())
    return numbers


def fetch_already_requested(client, mandate_by_id: Dict[str, str]) -> Tuple[Set[str], List[dict]]:
    """
    Query GoCardless for every payment that isn't safely "not yet
    requested" (pending, submitted, confirmed, paid out, cancelled,
    awaiting customer approval, denied, charged back, or failed) and
    return the set of invoice numbers already covered.

    mandate_by_id: {mandate_id: customer_ref} -- used to attribute
    failed payments back to a customer ref for reporting.

    Returns (already_requested_invoice_numbers, failed_payment_details).
    Failed payments are included in the exclusion set too (gckit does
    not auto-retry a failed payment -- see gckit.collection_log's
    retry file for the deliberate override).
    """
    excluded: Set[str] = set()
    failed_details: List[dict] = []

    exclude_statuses = [
        "pending_submission", "submitted", "confirmed", "paid_out",
        "cancelled", "pending_customer_approval", "customer_approval_denied",
        "charged_back",
    ]
    for status in exclude_statuses:
        try:
            for payment in client.payments.all(params={"status": status}):
                excluded.update(extract_invoice_numbers(payment))
        except Exception:
            pass

    try:
        for payment in client.payments.all(params={"status": "failed"}):
            inv_nums = extract_invoice_numbers(payment)
            excluded.update(inv_nums)
            customer_ref = mandate_by_id.get(payment.links.mandate, "Unknown")
            for inv_num in inv_nums:
                failed_details.append({
                    "invoice_number": inv_num,
                    "customer_ref": customer_ref,
                    "amount_pence": payment.amount,
                    "charge_date": payment.charge_date or "",
                    "gc_id": payment.id,
                    "description": payment.description or "",
                })
    except Exception:
        pass

    return excluded, failed_details


def send_payments(client, payments: List[ConsolidatedPayment]) -> List[dict]:
    """
    Submit each ConsolidatedPayment to GoCardless as a single payment
    request, with the pre-computed idempotency key so a retried/re-run
    submission can never create a duplicate charge.

    Returns a list of dicts (one per payment) with a "status" key:
    "sent", "duplicate_blocked", "failed_validation", "failed_api", or
    "failed_other", plus all the ConsolidatedPayment fields -- ready to
    pass straight to gckit.collection_log.write_collection_log().
    """
    import gocardless_pro

    results = []
    for p in payments:
        base = {
            "customer_ref": p.customer_ref, "net_amount": p.net_amount,
            "invoice_total": p.invoice_total, "credit_total": p.credit_total,
            "invoice_numbers": p.invoice_numbers, "credit_numbers": p.credit_numbers,
            "charge_date": p.charge_date,
        }
        try:
            gc_payment = client.payments.create(
                params={
                    "amount": int(round(p.net_amount * 100)),
                    "currency": "GBP",
                    "charge_date": p.charge_date.strftime("%Y-%m-%d"),
                    "description": p.description[:255],
                    "metadata": {
                        "customer_ref": p.customer_ref,
                        "invoices": (",".join(p.invoice_numbers) + f"|total={p.invoice_total}")[:500],
                        "credits": (",".join(p.credit_numbers) + f"|total={p.credit_total}")[:500] if p.credit_numbers else str(p.credit_total),
                    },
                    "links": {"mandate": p.mandate_id},
                },
                headers={"Idempotency-Key": p.idempotency_key},
            )
            results.append({"status": "sent", "gc_payment_id": gc_payment.id, **base})

        except gocardless_pro.errors.InvalidStateError as e:
            results.append({"status": "duplicate_blocked", "error": str(e), **base})
        except gocardless_pro.errors.ValidationFailedError as e:
            results.append({"status": "failed_validation", "error": e.message, **base})
        except gocardless_pro.errors.InvalidApiUsageError as e:
            results.append({"status": "failed_api", "error": e.message, **base})
        except Exception as e:
            results.append({"status": "failed_other", "error": str(e), **base})

    return results
