"""
gckit -- consolidate outstanding Sage 50 invoices into one GoCardless
direct debit payment per customer per collection date, net off credit
notes automatically, and notify customers via Microsoft Graph.

Built on top of two other Duckboard toolkits:
    sagekit  (https://github.com/Duckboard/sagekit)  -- Sage 50 ODBC connection
    graphkit (https://github.com/Duckboard/graphkit) -- Microsoft Graph auth + client

    from gckit import Invoice, Credit, Mandate, consolidate_payments

The core (models + consolidate + workdays) has no dependency on Sage,
GoCardless, or Graph -- it just needs Invoice/Credit/Mandate objects,
so it works with any ledger data source. sage_source, gc_client, and
emailer are the concrete integrations for Sage 50 / GoCardless / Graph.

See README.md for the end-to-end usage (CLI or as a library).
"""

from .collection_log import read_already_submitted, read_retry_invoices, write_collection_log
from .config import load_settings, gc_credentials_from_env
from .consolidate import build_description, consolidate_payments, merge_small_payments
from .mandate_map import load_mandate_map
from .models import ConsolidatedPayment, Credit, Invoice, Mandate
from .workdays import calculate_charge_date, fetch_bank_holidays, next_friday, next_working_day

__all__ = [
    "Invoice", "Credit", "Mandate", "ConsolidatedPayment",
    "consolidate_payments", "merge_small_payments", "build_description",
    "load_mandate_map",
    "read_already_submitted", "read_retry_invoices", "write_collection_log",
    "load_settings", "gc_credentials_from_env",
    "calculate_charge_date", "fetch_bank_holidays", "next_friday", "next_working_day",
]
__version__ = "0.1.0"
