"""
gckit.cli
===========
Command-line entry point tying the whole pipeline together: read
outstanding invoices/credits from Sage, consolidate into one payment
per customer per charge date, preview, confirm, submit to GoCardless,
log, and notify customers -- see README.md for full usage.

    python -m gckit                    Preview + interactive confirm
    python -m gckit --unattended       No prompts (scheduled runs only)
    python -m gckit --customer ABC001  Restrict to one customer (testing)
"""

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path

from sagekit import connect_or_exit

from .collection_log import read_already_submitted, read_retry_invoices, write_collection_log
from .config import gc_credentials_from_env, load_settings
from .consolidate import consolidate_payments, merge_small_payments
from .emailer import notify_customers, send_failed_payments_alert, send_summary_email
from .gc_client import fetch_already_requested, make_client, send_payments
from .mandate_map import load_mandate_map
from .sage_source import read_sage_odbc
from .workdays import fetch_bank_holidays


def setup_logging(logs_dir: Path) -> logging.Logger:
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"

    logger = logging.getLogger("gckit")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    fmt = logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(ch)
    return logger


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Consolidate Sage 50 invoices into GoCardless direct debit payments")
    parser.add_argument("--unattended", action="store_true",
                         help="No prompts: read Sage credentials from SAGE_UID/SAGE_PWD env vars, "
                              "process all customers, auto-confirm submission. For scheduled runs "
                              "only -- test thoroughly with a normal run first.")
    parser.add_argument("--customer", type=str, metavar="ACCOUNT_REF",
                         help="Restrict this run to one customer (for a controlled first live test)")
    parser.add_argument("--config", type=Path, default=None, help="Path to settings.yaml (optional)")
    return parser.parse_args()


def preview_payments(payments, logger):
    if not payments:
        logger.info("No payments to collect.")
        return
    logger.info("=" * 70)
    logger.info("PAYMENT PREVIEW")
    logger.info("=" * 70)
    total = 0.0
    for i, p in enumerate(payments, 1):
        logger.info(f"Payment {i}: {p.customer_ref} ({p.customer_name})")
        for inv in p.invoices:
            logger.info(f"    Invoice {inv.doc_number:>10}   due {inv.due_date.strftime('%d/%m/%Y')}   £{inv.amount:>10,.2f}")
        for cr in p.credits:
            logger.info(f"    Credit  {cr.doc_number:>10}                    -£{cr.amount:>9,.2f}")
        logger.info(f"    Net to collect: £{p.net_amount:>10,.2f}   Charge date: {p.charge_date.strftime('%d/%m/%Y')}")
        total += p.net_amount
    logger.info("=" * 70)
    logger.info(f"TOTAL: {len(payments)} payment(s), £{total:,.2f} to collect")
    logger.info("=" * 70)


def main():
    args = build_arg_parser()
    settings = load_settings(args.config)
    paths, collection_cfg, email_cfg = settings["paths"], settings["collection"], settings["email"]

    logger = setup_logging(Path(paths["logs_dir"]))
    logger.info(f"gckit -- run date {date.today().strftime('%d %B %Y')}")
    if args.unattended:
        logger.info("MODE: UNATTENDED (no prompts)")

    try:
        gc_token, gc_environment = gc_credentials_from_env()
    except RuntimeError as e:
        logger.error(str(e))
        sys.exit(1)
    logger.info(f"GoCardless environment: {gc_environment.upper()}")

    # -- Sage: connect via sagekit (env vars / prompt fallback -- never
    #    stored in this codebase, see sagekit's README) --
    conn = connect_or_exit()
    cursor = conn.cursor()
    try:
        invoices, credits = read_sage_odbc(cursor)
    finally:
        conn.close()
    logger.info(f"Loaded {len(invoices)} outstanding invoice(s) and {len(credits)} credit note(s) from Sage")

    if not invoices:
        logger.info("Nothing to do.")
        return

    mandates = load_mandate_map(Path(paths["mandate_map_csv"]))
    if not mandates:
        logger.error("No mandate mappings loaded -- cannot continue.")
        sys.exit(1)

    if args.customer:
        code = args.customer.strip().upper()
        invoices = [i for i in invoices if i.customer_ref.upper() == code]
        credits = [c for c in credits if c.customer_ref.upper() == code]
        logger.info(f"Restricted to customer '{code}': {len(invoices)} invoice(s)")

    already_submitted, already_applied_credits = read_already_submitted(Path(paths["collection_log"]))
    if already_applied_credits:
        credits = [c for c in credits if c.doc_number not in already_applied_credits]

    gc_client = make_client(gc_token, gc_environment)
    mandate_by_id = {m.mandate_id: ref for ref, m in mandates.items()}
    already_requested, failed_details = fetch_already_requested(gc_client, mandate_by_id)
    already_submitted = already_submitted | already_requested

    retry_invoices = read_retry_invoices(Path(paths["retry_file"]))
    if retry_invoices:
        already_submitted -= retry_invoices

    bank_holidays = fetch_bank_holidays(collection_cfg["bank_holiday_region"])

    payments = consolidate_payments(
        invoices, credits, mandates,
        min_charge_lead_days=collection_cfg["min_charge_lead_days"],
        bank_holidays=bank_holidays,
        already_submitted=already_submitted,
    )
    payments = merge_small_payments(payments, collection_cfg["min_payment_amount"])

    preview_payments(payments, logger)
    if not payments:
        return

    if args.unattended:
        choice = "yes"
        logger.info("Submit these payments to GoCardless? auto-confirmed [unattended]")
    else:
        choice = input("\nSubmit these payments to GoCardless? (yes/no) [no]: ").strip().lower()
    if choice not in ("yes", "y"):
        logger.info("Preview only -- no payments sent, no emails created.")
        return

    if gc_environment == "live":
        if args.unattended:
            confirm = "YES"
            logger.info("Live-environment safety confirmation: auto-confirmed [unattended]")
        else:
            confirm = input("\n!! You are about to send REAL payment requests. Type YES to continue: ")
        if confirm.strip().upper() != "YES":
            logger.info("Aborted.")
            return

    results = send_payments(gc_client, payments)
    write_collection_log(results, Path(paths["collection_log"]))

    sent_count = sum(1 for r in results if r["status"] == "sent")
    logger.info(f"Done: {sent_count} sent, {len(results) - sent_count} failed")

    if sent_count == 0:
        logger.info("All payments failed -- skipping emails.")
        return

    sender_mailbox = email_cfg.get("sender_mailbox")
    if sender_mailbox:
        if email_cfg.get("summary_to"):
            send_summary_email(payments, sender_mailbox, email_cfg["summary_to"])

        if gc_environment == "live":
            accepted_refs = {(r["customer_ref"], tuple(r["invoice_numbers"])) for r in results if r["status"] == "sent"}
            accepted_payments = [p for p in payments if (p.customer_ref, tuple(p.invoice_numbers)) in accepted_refs]
            notify_customers(accepted_payments, sender_mailbox, email_cfg["company_name"],
                              send_live=True, default_to=email_cfg.get("default_to"), logger=logger)
        else:
            notify_customers(payments, sender_mailbox, email_cfg["company_name"],
                              send_live=False, default_to=email_cfg.get("default_to"), logger=logger)

        if email_cfg.get("failed_to") and failed_details:
            outstanding = {inv.doc_number: inv for inv in invoices}
            relevant_failed = [d for d in failed_details if d["invoice_number"] in outstanding]
            send_failed_payments_alert(relevant_failed, sender_mailbox, email_cfg["failed_to"])


if __name__ == "__main__":
    main()
