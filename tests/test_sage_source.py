from datetime import datetime

from conftest import FakeCursor

from gckit.sage_source import read_sage_odbc

_AUDIT_HEADER_COLUMNS = [
    "ACCOUNT_REF", "TYPE", "INV_REF", "DATE", "DUE_DATE", "OUTSTANDING",
    "GROSS_AMOUNT", "DELETED_FLAG", "TRAN_NUMBER",
]
_SALES_LEDGER_COLUMNS = [
    "ACCOUNT_REF", "NAME", "E_MAIL", "PAYMENT_DUE_DAYS", "PAYMENT_DUE_FROM_CODE",
]

_DISCOVERY_ENTRIES = [
    ("FROM AUDIT_HEADER WHERE 1=0", _AUDIT_HEADER_COLUMNS, []),
    ("FROM SALES_LEDGER WHERE 1=0", _SALES_LEDGER_COLUMNS, []),
    ("SELECT DISTINCT", [], [(0,)]),  # numeric DELETED_FLAG -> "0"
]


def test_read_sage_odbc_splits_invoices_and_credits():
    cursor = FakeCursor(
        _DISCOVERY_ENTRIES
        + [
            (
                "INNER JOIN",
                ["ACCOUNT_REF", "TYPE", "INV_REF", "TXN_DATE", "DUE_DATE", "OS_AMOUNT", "AMOUNT",
                 "CUSTOMER_NAME", "EMAIL", "PAYMENT_DUE_DAYS", "PAYMENT_DUE_FROM_CODE"],
                [
                    ("ABC001", "SI", 1001, datetime(2026, 5, 1), datetime(2026, 5, 8), 100.0, 100.0,
                     "ABC Distributors", "accounts@example.com", 30, None),
                    ("ABC001", "SC", 302, datetime(2026, 5, 2), None, -30.0, -30.0,
                     "ABC Distributors", "accounts@example.com", 30, None),
                ],
            )
        ]
    )

    invoices, credits = read_sage_odbc(cursor)

    assert len(invoices) == 1
    assert invoices[0].customer_ref == "ABC001"
    assert invoices[0].doc_number == "1001"
    assert invoices[0].amount == 100.0

    assert len(credits) == 1
    assert credits[0].doc_number == "302"
    assert credits[0].amount == 30.0


def test_read_sage_odbc_monthly_payment_terms_flagged():
    cursor = FakeCursor(
        _DISCOVERY_ENTRIES
        + [
            (
                "INNER JOIN",
                ["ACCOUNT_REF", "TYPE", "INV_REF", "TXN_DATE", "DUE_DATE", "OS_AMOUNT", "AMOUNT",
                 "CUSTOMER_NAME", "EMAIL", "PAYMENT_DUE_DAYS", "PAYMENT_DUE_FROM_CODE"],
                [
                    ("DEF002", "SI", 2001, datetime(2026, 5, 1), datetime(2026, 5, 8), 200.0, 200.0,
                     "Def Hospitality", "finance@example.com", 30, 2),
                ],
            )
        ]
    )

    invoices, _ = read_sage_odbc(cursor)

    assert invoices[0].frequency == "monthly"
    assert invoices[0].defer_to_month is True


def test_read_sage_odbc_no_outstanding_transactions_returns_empty():
    cursor = FakeCursor(
        _DISCOVERY_ENTRIES + [("INNER JOIN", ["ACCOUNT_REF", "TYPE", "INV_REF", "TXN_DATE", "DUE_DATE",
                                               "OS_AMOUNT", "AMOUNT", "CUSTOMER_NAME", "EMAIL",
                                               "PAYMENT_DUE_DAYS", "PAYMENT_DUE_FROM_CODE"], [])]
    )
    invoices, credits = read_sage_odbc(cursor)
    assert invoices == []
    assert credits == []
