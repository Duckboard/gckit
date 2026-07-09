"""
build_mandate_map.py -- one-time (plus occasional maintenance) helper
that builds mandate_map.csv automatically, by matching a Sage export
of customer mandate references against GoCardless's own mandate list.

This only works if your Sage "Direct Debit Mandate Ref" field was set
to the same value as the mandate reference you gave GoCardless when
the mandate was created. If you didn't set that up, build
mandate_map.csv by hand instead -- see sample_mandate_map.csv for the
format, and GoCardless's dashboard (Customers -> mandate -> Mandate ID,
starts with "MD") for the IDs.

Requires:
    - customermandates.xlsx exported from Sage, with columns "A/C" and
      "Direct Debit Mandate Ref"
    - Your GoCardless access token in the GC_ACCESS_TOKEN environment
      variable (or a .env file loaded with python-dotenv)
    - pip install gocardless_pro pandas openpyxl

Run with:  python build_mandate_map.py
"""

import os
import sys

try:
    import pandas as pd
except ImportError:
    print("ERROR: pandas not installed. Run: pip install pandas openpyxl")
    sys.exit(1)

from gckit.config import gc_credentials_from_env
from gckit.gc_client import make_client

SAGE_MANDATES_FILE = "customermandates.xlsx"
OUTPUT_FILE = "mandate_map.csv"


def main():
    token, environment = gc_credentials_from_env()
    print(f"Environment: {environment.upper()}")

    print(f"\nReading {SAGE_MANDATES_FILE}...")
    df = pd.read_excel(SAGE_MANDATES_FILE)
    sage_refs = {
        str(row["Direct Debit Mandate Ref"]).strip(): str(row["A/C"]).strip()
        for _, row in df.iterrows()
    }
    print(f"  Found {len(sage_refs)} customer(s) with a mandate reference")

    client = make_client(token, environment)

    print("\nFetching customers and mandates from GoCardless...")
    customers = {
        c.id: {"name": c.company_name or f"{c.given_name} {c.family_name}".strip(), "email": c.email or ""}
        for c in client.customers.all()
    }
    gc_mandates = {
        m.reference: {"mandate_id": m.id, "customer_id": m.links.customer}
        for m in client.mandates.all(params={"status": "active"})
    }
    print(f"  {len(gc_mandates)} active mandate(s) in GoCardless")

    matched, unmatched_sage = [], []
    for mandate_ref, account_ref in sage_refs.items():
        gc = gc_mandates.get(mandate_ref)
        if gc:
            customer = customers.get(gc["customer_id"], {})
            matched.append({
                "Account Ref": account_ref, "Mandate ID": gc["mandate_id"],
                "Customer Name": customer.get("name", ""), "Email": customer.get("email", ""),
            })
        else:
            unmatched_sage.append((account_ref, mandate_ref))

    print(f"\nMatched: {len(matched)}   Unmatched (in Sage, not GoCardless): {len(unmatched_sage)}")
    for account_ref, mandate_ref in unmatched_sage:
        print(f"  {account_ref:>12}  ref: {mandate_ref}")

    if matched:
        pd.DataFrame(matched).sort_values("Account Ref").to_csv(OUTPUT_FILE, index=False)
        print(f"\nWrote {OUTPUT_FILE} ({len(matched)} customer(s))")
    else:
        print("\nNo matches found -- check GC_ACCESS_TOKEN is for the environment you expect.")


if __name__ == "__main__":
    main()
