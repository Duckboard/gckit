from gckit.collection_log import read_already_submitted, read_retry_invoices, write_collection_log


def test_write_then_read_round_trip(tmp_path):
    log_path = tmp_path / "collection_log.csv"
    results = [{
        "status": "sent", "gc_payment_id": "PM123", "charge_date": "2026-05-08",
        "customer_ref": "ABC001", "net_amount": 70.00, "invoice_total": 100.00,
        "credit_total": 30.00, "invoice_numbers": ["1001"], "credit_numbers": ["CN-1"],
    }]
    write_collection_log(results, log_path)

    already_invoices, already_credits = read_already_submitted(log_path)
    assert already_invoices == {"1001"}
    assert already_credits == {"CN-1"}


def test_read_already_submitted_ignores_non_sent_rows(tmp_path):
    log_path = tmp_path / "collection_log.csv"
    write_collection_log([{
        "status": "failed_other", "customer_ref": "ABC001", "net_amount": 70.00,
        "invoice_total": 100.00, "credit_total": 30.00,
        "invoice_numbers": ["1001"], "credit_numbers": [],
    }], log_path)

    already_invoices, _ = read_already_submitted(log_path)
    assert already_invoices == set()


def test_read_already_submitted_missing_file(tmp_path):
    already_invoices, already_credits = read_already_submitted(tmp_path / "nope.csv")
    assert already_invoices == set()
    assert already_credits == set()


def test_append_does_not_duplicate_header(tmp_path):
    log_path = tmp_path / "collection_log.csv"
    row = {"status": "sent", "customer_ref": "ABC001", "net_amount": 10.00,
           "invoice_total": 10.00, "credit_total": 0.00,
           "invoice_numbers": ["1001"], "credit_numbers": []}
    write_collection_log([row], log_path)
    write_collection_log([row], log_path)

    lines = log_path.read_text(encoding="utf-8").strip().split("\n")
    assert lines[0].startswith("timestamp,")
    assert len(lines) == 3  # header + 2 data rows


def test_read_retry_invoices(tmp_path):
    retry_path = tmp_path / "retry_invoices.txt"
    retry_path.write_text("1001\n# a comment\n1002\n\n", encoding="utf-8")
    assert read_retry_invoices(retry_path) == {"1001", "1002"}


def test_read_retry_invoices_missing_file(tmp_path):
    assert read_retry_invoices(tmp_path / "nope.txt") == set()
