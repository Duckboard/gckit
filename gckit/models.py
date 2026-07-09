"""
gckit.models
=============
Plain data containers used throughout gckit. Nothing here talks to
Sage, GoCardless, or Graph -- these are just the shapes that ledger
data gets put into before consolidation, regardless of where it came
from (Sage ODBC, a CSV export, anything else).
"""

from dataclasses import dataclass, field
from datetime import date as date_type
from typing import List, Optional


@dataclass
class Invoice:
    """One outstanding sales invoice."""

    customer_ref: str
    doc_number: str
    date: date_type
    due_date: date_type
    amount: float  # outstanding amount, positive
    original_amount: float = 0.0  # full invoice amount, for "paid X of Y" wording
    email: str = ""
    frequency: str = "weekly"  # "weekly" | "monthly" -- which charge-date rule applies
    defer_to_month: bool = False  # True if this customer's terms mean "collect once a month"


@dataclass
class Credit:
    """One outstanding credit note (or unallocated payment on account)."""

    customer_ref: str
    doc_number: str
    date: date_type
    amount: float  # positive


@dataclass
class Mandate:
    """A customer's GoCardless mandate, mapped from a Sage account reference."""

    account_ref: str
    mandate_id: str
    customer_name: str = ""
    email: str = ""
    cc_email: str = ""


@dataclass
class ConsolidatedPayment:
    """
    One payment ready to submit to GoCardless: one or more invoices,
    minus any credits netted off, collected on a single charge date.
    """

    customer_ref: str
    customer_name: str
    customer_email: str
    customer_cc_email: str
    mandate_id: str
    charge_date: date_type
    invoice_total: float
    credit_total: float
    net_amount: float
    idempotency_key: str
    invoices: List[Invoice] = field(default_factory=list)
    credits: List[Credit] = field(default_factory=list)
    description: str = ""

    @property
    def invoice_numbers(self) -> List[str]:
        return [inv.doc_number for inv in self.invoices]

    @property
    def credit_numbers(self) -> List[str]:
        return [cr.doc_number for cr in self.credits]
