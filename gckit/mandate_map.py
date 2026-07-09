"""
gckit.mandate_map
====================
Loads the mapping from Sage (or any ledger) account reference to
GoCardless mandate ID. This is the one piece of manual setup gckit
can't discover automatically -- GoCardless has no idea what your Sage
account codes are -- so it lives in a small CSV you maintain.

See examples/build_mandate_map.py for a helper that builds this file
automatically from a Sage export of mandate references plus a
GoCardless API lookup, if your mandate references were set up to match.
"""

import csv
from pathlib import Path
from typing import Dict

from .models import Mandate


def load_mandate_map(csv_path: Path) -> Dict[str, Mandate]:
    """
    Load a mandate map CSV with columns: Account Ref, Mandate ID,
    Customer Name, Email (optional), CC Email (optional).

    Returns a dict keyed on Account Ref. Raises FileNotFoundError if
    csv_path doesn't exist.
    """
    csv_path = Path(csv_path)
    if not csv_path.exists():
        raise FileNotFoundError(
            f"Mandate map not found: {csv_path}\n"
            "Create a CSV with columns: Account Ref, Mandate ID, Customer Name "
            "-- see examples/sample_mandate_map.csv, or build one automatically "
            "with examples/build_mandate_map.py."
        )

    mandates: Dict[str, Mandate] = {}
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            account_ref = row.get("Account Ref", "").strip()
            if not account_ref:
                continue
            mandates[account_ref] = Mandate(
                account_ref=account_ref,
                mandate_id=row.get("Mandate ID", "").strip(),
                customer_name=row.get("Customer Name", "").strip(),
                email=row.get("Email", "").strip(),
                cc_email=row.get("CC Email", "").strip(),
            )
    return mandates
