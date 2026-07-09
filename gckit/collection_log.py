"""
gckit.collection_log
=======================
Tracks what's already been submitted to GoCardless, across runs, so a
re-run (scheduled weekly, or re-run after a crash) never double-charges
a customer for an invoice it already requested payment for. Also
supports a manual retry list for invoices you deliberately want to
push through again (e.g. after fixing a mandate issue).
"""

import csv
import os
from datetime import datetime
from pathlib import Path
from typing import List, Set, Tuple

from .models import ConsolidatedPayment


def read_already_submitted(log_path: Path) -> Tuple[Set[str], Set[str]]:
    """
    Return (invoice_numbers, credit_numbers) that appear in a previous
    "sent" row of the collection log. Returns two empty sets if the log
    doesn't exist yet (first run).
    """
    already_invoices: Set[str] = set()
    already_credits: Set[str] = set()
    log_path = Path(log_path)
    if not log_path.exists():
        return already_invoices, already_credits

    with open(log_path, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("status") != "sent":
                continue
            already_invoices.update(n.strip() for n in row.get("invoice_numbers", "").split(",") if n.strip())
            already_credits.update(n.strip() for n in row.get("credit_numbers", "").split(",") if n.strip())

    return already_invoices, already_credits


def read_retry_invoices(retry_path: Path) -> Set[str]:
    """
    Read a plain-text file of invoice numbers to allow through even if
    a previous GoCardless payment for them failed (normally excluded --
    see gckit.gc_client.fetch_already_requested). One number per line;
    lines starting with # are ignored.
    """
    retry_path = Path(retry_path)
    if not retry_path.exists():
        return set()
    with open(retry_path, "r", encoding="utf-8-sig") as f:
        return {line.strip() for line in f if line.strip() and not line.strip().startswith("#")}


def write_collection_log(results: List[dict], log_path: Path) -> None:
    """
    Append one row per submitted payment to the collection log CSV.

    results: list of dicts with at least "status", "customer_ref",
    "net_amount", "invoice_total", "credit_total"; a ConsolidatedPayment
    merged with a "status"/"gc_payment_id"/"charge_date" from
    gckit.gc_client.send_payments().
    """
    log_path = Path(log_path)
    file_exists = log_path.exists()
    if str(log_path.parent) not in ("", "."):
        os.makedirs(log_path.parent, exist_ok=True)

    fieldnames = [
        "timestamp", "status", "gc_payment_id", "charge_date",
        "customer_ref", "net_amount", "invoice_total", "credit_total",
        "invoice_numbers", "credit_numbers",
    ]
    with open(log_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        for r in results:
            writer.writerow({
                "timestamp": datetime.now().isoformat(),
                "status": r.get("status", ""),
                "gc_payment_id": r.get("gc_payment_id", ""),
                "charge_date": r.get("charge_date", ""),
                "customer_ref": r.get("customer_ref", ""),
                "net_amount": r.get("net_amount", ""),
                "invoice_total": r.get("invoice_total", ""),
                "credit_total": r.get("credit_total", ""),
                "invoice_numbers": ",".join(r.get("invoice_numbers", [])),
                "credit_numbers": ",".join(r.get("credit_numbers", [])),
            })
