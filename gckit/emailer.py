"""
gckit.emailer
===============
Notifies customers about a direct debit collection via Microsoft
Graph, using graphkit for auth and the raw HTTP call. Two modes:

    draft mode  -- creates a draft in the sender mailbox for a human to
                   check and send (the default -- use for sandbox/test runs)
    send mode   -- sends straight to the customer, with a copy kept in
                   Sent Items (use only for payments GoCardless actually
                   accepted on a live run -- never email a customer
                   about a payment that failed to submit)

Also builds the internal summary email (what was collected this run)
and the failed-payments alert (invoices with a previous failed
GoCardless payment that were excluded and need manual review).
"""

from datetime import date
from typing import List, Optional

from graphkit import get_token, GraphClient

from .models import ConsolidatedPayment

_token_cache = {}


def _client() -> GraphClient:
    if not _token_cache.get("token"):
        _token_cache["token"] = get_token()
    return GraphClient(_token_cache["token"])


def build_payment_email_subject(payment: ConsolidatedPayment) -> str:
    return f"Direct Debit Collection -- {payment.customer_ref} -- {payment.charge_date.strftime('%d/%m/%Y')}"


def build_payment_email_body(payment: ConsolidatedPayment, company_name: str) -> str:
    lines = [f"Dear {payment.customer_name or payment.customer_ref},", ""]
    lines.append(
        f"We will be collecting a direct debit payment of "
        f"GBP {payment.net_amount:,.2f} on {payment.charge_date.strftime('%d %B %Y')}."
    )
    lines.append("")

    inv_count, cr_count = len(payment.invoices), len(payment.credits)
    lines.append("This payment is for the following invoice:" if inv_count == 1 else "This payment covers the following invoices:")
    lines.append("")
    for inv in payment.invoices:
        original = inv.original_amount or inv.amount
        extra = f"  (invoice total GBP {original:,.2f})" if abs(original - inv.amount) > 0.01 else ""
        lines.append(f"  Invoice {inv.doc_number:>10}   due {inv.due_date.strftime('%d/%m/%Y')}   GBP {inv.amount:>10,.2f}{extra}")

    if payment.credits:
        lines.append("")
        lines.append("Less credit note applied:" if cr_count == 1 else "Less credit notes applied:")
        lines.append("")
        for cr in payment.credits:
            lines.append(f"  Credit  {cr.doc_number:>10}                       -GBP {cr.amount:>9,.2f}")

    if inv_count > 1 or cr_count > 0:
        lines += ["", f"{'':>24}Net amount:       GBP {payment.net_amount:>10,.2f}"]

    lines += [
        "", "If you have any queries regarding this payment, please do not hesitate to contact us.",
        "", "Kind regards,", "Accounts Receivable", company_name,
    ]
    return "\n".join(lines)


def notify_customers(
    payments: List[ConsolidatedPayment],
    sender_mailbox: str,
    company_name: str,
    send_live: bool = False,
    default_to: Optional[str] = None,
    logger=None,
) -> int:
    """
    Create a draft (send_live=False) or send directly (send_live=True)
    one notification email per payment. Returns the count sent/drafted
    successfully.
    """
    log = (lambda msg: print(msg)) if logger is None else logger.info

    graph = _client()
    ok_count = 0

    for p in payments:
        to_address = p.customer_email or default_to
        if not to_address:
            log(f"  SKIPPED: {p.customer_ref} -- no email address")
            continue

        message = {
            "subject": build_payment_email_subject(p),
            "body": {"contentType": "Text", "content": build_payment_email_body(p, company_name)},
            "toRecipients": [{"emailAddress": {"address": to_address}}],
            "from": {"emailAddress": {"address": sender_mailbox}},
        }
        if p.customer_cc_email:
            message["ccRecipients"] = [{"emailAddress": {"address": p.customer_cc_email}}]

        if send_live:
            response = graph.post(f"/users/{sender_mailbox}/sendMail", {"message": message, "saveToSentItems": True})
            ok, verb = response.status_code == 202, "SENT"
        else:
            response = graph.post(f"/users/{sender_mailbox}/messages", message)
            ok, verb = response.status_code == 201, "DRAFT"

        if ok:
            log(f"  {verb}: {p.customer_ref} -> {to_address}")
            ok_count += 1
        else:
            log(f"  FAILED: {p.customer_ref} -- {GraphClient.error_message(response)}")

    return ok_count


def send_summary_email(payments: List[ConsolidatedPayment], sender_mailbox: str, summary_to: str) -> bool:
    """Internal summary of everything collected this run -- sent (not drafted)."""
    if not payments:
        return False

    total = sum(p.net_amount for p in payments)
    lines = [
        "GoCardless Collection Summary -- LIVE RUN",
        f"Run date: {date.today().strftime('%d/%m/%Y')}",
        f"Total payments: {len(payments)}",
        f"Total to collect: GBP {total:,.2f}",
        "", "-" * 70,
    ]
    by_date = {}
    for p in payments:
        by_date.setdefault(p.charge_date.strftime("%A %d/%m/%Y"), []).append(p)
    for charge_date_str, date_payments in by_date.items():
        date_total = sum(p.net_amount for p in date_payments)
        lines += ["", f"Collection date: {charge_date_str} ({len(date_payments)} payment(s), GBP {date_total:,.2f})", ""]
        for p in date_payments:
            credit_info = f"  less {', '.join(p.credit_numbers)}" if p.credit_numbers else ""
            lines.append(f"  {p.customer_ref:<14} GBP {p.net_amount:>10,.2f}  Inv: {', '.join(p.invoice_numbers)}{credit_info}")

    subject = f"DD Collections LIVE RUN -- {date.today().strftime('%d/%m/%Y')} -- {len(payments)} payments, GBP {total:,.2f}"
    graph = _client()
    response = graph.post(f"/users/{sender_mailbox}/sendMail", {
        "message": {
            "subject": subject,
            "body": {"contentType": "Text", "content": "\n".join(lines)},
            "toRecipients": [{"emailAddress": {"address": summary_to}}],
            "from": {"emailAddress": {"address": sender_mailbox}},
        },
        "saveToSentItems": True,
    })
    return response.status_code == 202


def send_failed_payments_alert(failed_details: List[dict], sender_mailbox: str, alert_to: str) -> bool:
    """Alert AR staff about invoices with a previously-failed GoCardless
    payment that were excluded from this run (not auto-retried)."""
    if not failed_details:
        return False

    total = sum(d["amount_pence"] for d in failed_details) / 100
    run_date = date.today().strftime("%d/%m/%Y")
    lines = [
        f"Failed Direct Debit Payments -- {run_date}", "",
        f"The following {len(failed_details)} invoice(s) have previously failed direct debit collections in GoCardless.",
        "These invoices have NOT been re-submitted automatically.", "",
        "Please review and decide which should be retried. To retry, add the invoice",
        "numbers to your retry file (one per line) and run the collector again.",
        "", "-" * 70,
    ]
    by_customer = {}
    for d in failed_details:
        by_customer.setdefault(d["customer_ref"], []).append(d)
    for customer_ref in sorted(by_customer):
        lines.append(f"\n  {customer_ref}:")
        for item in sorted(by_customer[customer_ref], key=lambda x: x["invoice_number"]):
            lines.append(f"    Invoice {item['invoice_number']:>10}   GBP {item['amount_pence']/100:>10,.2f}   charged {item['charge_date']}   GC ref: {item['gc_id']}")
    lines += ["", "-" * 70, "", f"Total failed: {len(failed_details)} invoice(s), GBP {total:,.2f}"]

    subject = f"Failed DD Payments -- {run_date} -- {len(failed_details)} invoice(s), GBP {total:,.2f}"
    graph = _client()
    response = graph.post(f"/users/{sender_mailbox}/sendMail", {
        "message": {
            "subject": subject,
            "body": {"contentType": "Text", "content": "\n".join(lines)},
            "toRecipients": [{"emailAddress": {"address": alert_to}}],
            "from": {"emailAddress": {"address": sender_mailbox}},
        },
        "saveToSentItems": True,
    })
    return response.status_code == 202
