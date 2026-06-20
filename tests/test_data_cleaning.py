from app.services.data_cleaning import (
    clean_rows,
    normalise_amount,
    normalise_category,
    normalise_currency,
    normalise_date,
    normalise_status,
)


def test_normalise_date_dd_mm_yyyy():
    assert normalise_date("04-09-2024") == "2024-09-04"


def test_normalise_date_yyyy_mm_dd_slash():
    assert normalise_date("2024/02/05") == "2024-02-05"


def test_normalise_amount_strips_dollar():
    assert normalise_amount("$11325.79") == 11325.79


def test_normalise_amount_plain_number():
    assert normalise_amount("6874.1") == 6874.1


def test_normalise_currency_lowercase():
    assert normalise_currency("inr") == "INR"


def test_normalise_status_lowercase():
    assert normalise_status("failed") == "FAILED"


def test_normalise_category_blank_becomes_uncategorised():
    assert normalise_category("") == "Uncategorised"
    assert normalise_category(None) == "Uncategorised"
    assert normalise_category("Food") == "Food"


def test_clean_rows_removes_exact_duplicates():
    raw_rows = [
        {
            "txn_id": "TXN1009", "date": "11-03-2024", "merchant": "MakeMyTrip",
            "amount": "7428.06", "currency": "USD", "status": "success",
            "category": "Travel", "account_id": "ACC004", "notes": "SUSPICIOUS",
        },
        {
            "txn_id": "TXN1009", "date": "11-03-2024", "merchant": "MakeMyTrip",
            "amount": "7428.06", "currency": "USD", "status": "success",
            "category": "Travel", "account_id": "ACC004", "notes": "SUSPICIOUS",
        },
    ]
    report = clean_rows(raw_rows)
    assert len(report.rows) == 1
    assert report.duplicate_rows_removed == 1


def test_clean_rows_marks_missing_category_for_llm():
    raw_rows = [
        {
            "txn_id": "TXN1000", "date": "23-11-2024", "merchant": "Amazon",
            "amount": "423.91", "currency": "INR", "status": "failed",
            "category": "", "account_id": "ACC004", "notes": "",
        }
    ]
    report = clean_rows(raw_rows)
    assert report.rows[0].category == "Uncategorised"
    assert report.rows[0].needs_llm_category is True


def test_clean_rows_skips_unparseable_rows_without_crashing():
    raw_rows = [
        {
            "txn_id": "BAD1", "date": "not-a-date", "merchant": "X",
            "amount": "10", "currency": "INR", "status": "success",
            "category": "Food", "account_id": "ACC001", "notes": "",
        },
        {
            "txn_id": "GOOD1", "date": "01-01-2024", "merchant": "X",
            "amount": "10", "currency": "INR", "status": "success",
            "category": "Food", "account_id": "ACC001", "notes": "",
        },
    ]
    report = clean_rows(raw_rows)
    assert len(report.rows) == 1
    assert len(report.rows_with_parse_issues) == 1
