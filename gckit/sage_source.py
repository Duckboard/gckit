"""
gckit.sage_source
====================
Reads outstanding sales invoices and credit notes out of Sage 50 via
sagekit -- column names are resolved live against your install rather
than hardcoded, since they vary a little between Sage 50 versions.

Requires the optional "sage" extra: pip install gckit[sage]

If you're not on Sage 50, write your own equivalent that returns
(List[Invoice], List[Credit]) from wherever your ledger data lives --
everything downstream in gckit (consolidate, gc_client, emailer)
doesn't know or care where the data came from.
"""

from datetime import date, datetime
from typing import List, Tuple

from sagekit import find_column, get_columns

from .models import Credit, Invoice

# Transaction type codes on the sales ledger side of AUDIT_HEADER.
# These letters are consistent across most Sage 50 installs, but
# custom transaction types can exist -- verify with
# sagekit.verify_transaction_types(cursor) if a query returns nothing.
TYPE_INVOICE = "SI"
TYPE_CREDIT = "SC"
TYPE_PAYMENT_ON_ACCOUNT = "SA"  # unusual, included for safety


def read_sage_odbc(
    cursor,
    si_type: str = TYPE_INVOICE,
    sc_type: str = TYPE_CREDIT,
    sa_type: str = TYPE_PAYMENT_ON_ACCOUNT,
) -> Tuple[List[Invoice], List[Credit]]:
    """
    Query Sage 50 for every outstanding sales invoice and credit note,
    joined to SALES_LEDGER for customer name/email/payment terms.

    cursor: a live cursor from sagekit.connect().cursor().
    """
    header_cols = get_columns(cursor, "AUDIT_HEADER")
    ledger_cols = get_columns(cursor, "SALES_LEDGER")

    col_date = find_column(cursor, "AUDIT_HEADER", "transaction_date")
    col_due = find_column(cursor, "AUDIT_HEADER", "due_date")
    col_os = find_column(cursor, "AUDIT_HEADER", "outstanding_amount")
    col_amt = find_column(cursor, "AUDIT_HEADER", "gross_amount")

    col_name = _try_find(cursor, "SALES_LEDGER", "customer_name")
    col_email = _try_find(cursor, "SALES_LEDGER", "email")
    col_paydays = _try_find(cursor, "SALES_LEDGER", "payment_due_days")
    col_payfrom = _try_find(cursor, "SALES_LEDGER", "payment_due_from")

    select_parts = [
        "h.ACCOUNT_REF", "h.TYPE", "h.INV_REF",
        f"h.{col_date} AS TXN_DATE", f"h.{col_due} AS DUE_DATE",
        f"h.{col_os} AS OS_AMOUNT", f"h.{col_amt} AS AMOUNT",
        f"s.{col_name} AS CUSTOMER_NAME" if col_name else "h.ACCOUNT_REF AS CUSTOMER_NAME",
        f"s.{col_email} AS EMAIL" if col_email else "'' AS EMAIL",
        f"s.{col_paydays} AS PAYMENT_DUE_DAYS" if col_paydays else "NULL AS PAYMENT_DUE_DAYS",
        f"s.{col_payfrom} AS PAYMENT_DUE_FROM_CODE" if col_payfrom else "NULL AS PAYMENT_DUE_FROM_CODE",
    ]

    type_list = ", ".join(_sql_type(t) for t in (si_type, sc_type, sa_type))

    not_deleted = None
    if "DELETED_FLAG" in header_cols or any(v in header_cols for v in ("DELETED", "RECORD_DELETED")):
        from sagekit import detect_deleted_flag
        not_deleted = detect_deleted_flag(cursor, "AUDIT_HEADER", sample_type=si_type)

    where_parts = [f"h.TYPE IN ({type_list})", f"h.{col_os} <> 0"]
    if not_deleted is not None:
        where_parts.append(f"h.DELETED_FLAG = {not_deleted}")

    sql = f"""
        SELECT {', '.join(select_parts)}
        FROM AUDIT_HEADER h
        INNER JOIN SALES_LEDGER s ON h.ACCOUNT_REF = s.ACCOUNT_REF
        WHERE {' AND '.join(where_parts)}
        ORDER BY h.ACCOUNT_REF, h.{col_due}
    """
    cursor.execute(sql)
    rows = cursor.fetchall()
    col_names = [c[0].upper() for c in cursor.description]

    invoices: List[Invoice] = []
    credits: List[Credit] = []

    for row in rows:
        r = dict(zip(col_names, row))
        txn_type = str(r.get("TYPE") or "").strip().upper()
        os_amount = float(r.get("OS_AMOUNT") or 0)
        orig_amount = float(r.get("AMOUNT") or 0)

        frequency, defer_to_month = "weekly", False
        pay_from = r.get("PAYMENT_DUE_FROM_CODE")
        if pay_from is not None:
            try:
                if int(pay_from) in (1, 2, 3, 4):
                    frequency, defer_to_month = "monthly", True
            except (ValueError, TypeError):
                pass

        txn_date = _to_date(r.get("TXN_DATE"))
        due_date = _to_date(r.get("DUE_DATE"))
        doc_number = _doc_number(r.get("INV_REF"))
        customer_ref = str(r.get("ACCOUNT_REF") or "").strip()
        email = str(r.get("EMAIL") or "").strip()

        if txn_type == si_type.upper() and os_amount > 0:
            invoices.append(Invoice(
                customer_ref=customer_ref, doc_number=doc_number,
                date=txn_date, due_date=due_date, amount=round(os_amount, 2),
                original_amount=abs(orig_amount), email=email,
                frequency=frequency, defer_to_month=defer_to_month,
            ))
        elif txn_type in (sc_type.upper(), sa_type.upper()) and os_amount < 0:
            credits.append(Credit(
                customer_ref=customer_ref, doc_number=doc_number,
                date=txn_date, amount=round(abs(os_amount), 2),
            ))

    return invoices, credits


def _try_find(cursor, table: str, concept: str):
    try:
        return find_column(cursor, table, concept)
    except LookupError:
        return None


def _sql_type(t: str) -> str:
    try:
        int(t)
        return str(t)
    except (ValueError, TypeError):
        return f"'{t}'"


def _to_date(value) -> date:
    if value is None:
        return date.today()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return date.today()


def _doc_number(inv_ref) -> str:
    if inv_ref is None:
        return ""
    try:
        return str(int(float(inv_ref)))
    except (ValueError, TypeError):
        return str(inv_ref).strip()
