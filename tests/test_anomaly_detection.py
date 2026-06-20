from app.services.anomaly_detection import detect_anomalies
from app.services.data_cleaning import CleanedRow


def make_row(amount, currency="INR", merchant="Amazon", account_id="ACC001"):
    return CleanedRow(
        txn_id="T1", date="2024-01-01", merchant=merchant, amount=amount,
        currency=currency, status="SUCCESS", category="Shopping",
        account_id=account_id, notes=None,
    )


def test_statistical_outlier_flagged():
    rows = [
        make_row(100, account_id="ACC001"),
        make_row(110, account_id="ACC001"),
        make_row(105, account_id="ACC001"),
        make_row(1000, account_id="ACC001"),  # > 3x median of ~105
    ]
    results = detect_anomalies(rows)
    assert results[3].is_anomaly is True
    assert "exceeds 3x account median" in results[3].reasons[0]
    assert results[0].is_anomaly is False


def test_domestic_only_merchant_usd_flagged():
    rows = [
        make_row(100, currency="USD", merchant="Swiggy", account_id="ACC002"),
        make_row(100, currency="USD", merchant="Ola", account_id="ACC002"),
        make_row(100, currency="INR", merchant="Amazon", account_id="ACC002"),
    ]
    results = detect_anomalies(rows)
    assert results[0].is_anomaly is True
    assert "domestic-only merchant" in results[0].reasons[0]
    assert results[1].is_anomaly is True
    assert results[2].is_anomaly is False


def test_row_can_have_both_reasons():
    rows = [
        make_row(50, account_id="ACC003"),
        make_row(50, account_id="ACC003"),
        make_row(10000, currency="USD", merchant="IRCTC", account_id="ACC003"),
    ]
    results = detect_anomalies(rows)
    assert results[2].is_anomaly is True
    assert len(results[2].reasons) == 2
