"""
run_collector.py -- calls gckit's CLI entry point directly, the same
thing `python -m gckit` does. Copy this if you want to customise the
run (extra logging, a different scheduler, filtering) rather than
using the CLI flags.

Before running, set up:
    GC_ACCESS_TOKEN / GC_ENVIRONMENT           (GoCardless)
    SAGE_DSN / SAGE_UID / SAGE_PWD               (see sagekit's README)
    GRAPH_TENANT_ID / GRAPH_CLIENT_ID / GRAPH_CLIENT_SECRET  (see graphkit's README)
    settings.yaml + mandate_map.csv               (copy from this examples/ folder)
"""

import sys

from gckit.cli import main

if __name__ == "__main__":
    sys.exit(main())
