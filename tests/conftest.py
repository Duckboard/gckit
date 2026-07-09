"""
pytest fixtures shared across the gckit test suite.

Same pyodbc-stub approach as sagekit's and stmtkit's own test suites --
sage_source tests exercise a fake cursor, never a real Sage/ODBC driver.
gc_client tests exercise a fake gocardless_pro-shaped client, never a
real GoCardless account.
"""

import sys
import types

import pytest


def _install_pyodbc_stub_if_needed():
    try:
        import pyodbc  # noqa: F401
        return
    except ImportError:
        pass

    stub = types.ModuleType("pyodbc")

    class Error(Exception):
        pass

    def connect(*args, **kwargs):
        raise RuntimeError("pyodbc stub called directly -- tests should use FakeCursor.")

    stub.Error = Error
    stub.connect = connect
    sys.modules["pyodbc"] = stub


def _install_gocardless_stub_if_needed():
    try:
        import gocardless_pro  # noqa: F401
        return
    except ImportError:
        pass

    stub = types.ModuleType("gocardless_pro")
    errors_mod = types.ModuleType("gocardless_pro.errors")

    class InvalidStateError(Exception):
        pass

    class ValidationFailedError(Exception):
        def __init__(self, message="validation failed"):
            super().__init__(message)
            self.message = message

    class InvalidApiUsageError(Exception):
        def __init__(self, message="invalid api usage"):
            super().__init__(message)
            self.message = message

    errors_mod.InvalidStateError = InvalidStateError
    errors_mod.ValidationFailedError = ValidationFailedError
    errors_mod.InvalidApiUsageError = InvalidApiUsageError
    stub.errors = errors_mod

    class Client:
        def __init__(self, access_token=None, environment=None):
            raise RuntimeError("gocardless_pro stub called directly -- tests should use a fake client.")

    stub.Client = Client
    sys.modules["gocardless_pro"] = stub
    sys.modules["gocardless_pro.errors"] = errors_mod


_install_pyodbc_stub_if_needed()
_install_gocardless_stub_if_needed()


class FakeCursor:
    """Minimal pyodbc-cursor stand-in -- see stmtkit's/sagekit's test suites
    for the same pattern. query_results: list of (substring, description, rows)."""

    def __init__(self, query_results):
        self._query_results = query_results
        self.description = []
        self._last_rows = []

    def execute(self, sql, *params):
        upper = sql.upper()
        for key, description, rows in self._query_results:
            if key in upper:
                self.description = [(c,) for c in description]
                self._last_rows = rows
                return
        raise AssertionError(f"No fake result registered for query containing a known key.\nSQL was: {sql}")

    def fetchall(self):
        return self._last_rows

    def fetchone(self):
        return self._last_rows[0] if self._last_rows else None
