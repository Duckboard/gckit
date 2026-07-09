"""
gckit.config
==============
Loads the small YAML settings file for everything that isn't a secret.
Credentials never belong here -- GoCardless (GC_ACCESS_TOKEN,
GC_ENVIRONMENT), Sage (SAGE_DSN/SAGE_UID/SAGE_PWD via sagekit), and
Graph (GRAPH_TENANT_ID/GRAPH_CLIENT_ID/GRAPH_CLIENT_SECRET via
graphkit) are all read from environment variables -- see .env.example.

    paths:
      mandate_map_csv: mandate_map.csv
      collection_log: collection_log.csv
      retry_file: retry_invoices.txt
      logs_dir: logs

    collection:
      min_charge_lead_days: 3
      min_payment_amount: 5.00
      bank_holiday_region: england-and-wales

    email:
      sender_mailbox: statements@yourdomain.com
      default_to: null
      summary_to: null
      failed_to: null
      company_name: Your Company Ltd
"""

import os
from pathlib import Path
from typing import Optional

import yaml

DEFAULTS = {
    "paths": {
        "mandate_map_csv": "mandate_map.csv",
        "collection_log": "collection_log.csv",
        "retry_file": "retry_invoices.txt",
        "logs_dir": "logs",
    },
    "collection": {
        "min_charge_lead_days": 3,
        "min_payment_amount": 5.00,
        "bank_holiday_region": "england-and-wales",
    },
    "email": {
        "sender_mailbox": "",
        "default_to": None,
        "summary_to": None,
        "failed_to": None,
        "company_name": "Your Company Ltd",
    },
}


def load_settings(config_path: Optional[Path] = None) -> dict:
    settings = {
        "paths": dict(DEFAULTS["paths"]),
        "collection": dict(DEFAULTS["collection"]),
        "email": dict(DEFAULTS["email"]),
    }

    if config_path is not None:
        config_path = Path(config_path)
        if config_path.exists():
            with open(config_path, "r") as f:
                loaded = yaml.safe_load(f) or {}
            for section in ("paths", "collection", "email"):
                settings[section].update(loaded.get(section, {}) or {})

    return settings


def gc_credentials_from_env():
    """
    (access_token, environment) from GC_ACCESS_TOKEN / GC_ENVIRONMENT.
    Raises RuntimeError with a clear message if the token is missing --
    there's no safe interactive prompt for an API token the way there
    is for a password, so this fails fast instead.
    """
    token = os.environ.get("GC_ACCESS_TOKEN")
    if not token:
        raise RuntimeError(
            "Missing required environment variable: GC_ACCESS_TOKEN\n"
            "Set it in your shell, or add it to a .env file (see .env.example) "
            "and load it with python-dotenv before running gckit."
        )
    environment = os.environ.get("GC_ENVIRONMENT", "sandbox")
    return token, environment
