import pandas as pd

from airbreda.ingestion.ingest_air import filter_no2_readings, flag_quality_issues


def test_filter_no2_readings_handles_null_value():
    df = pd.DataFrame({
        "component": ["NO2", "NO2", "PM10"],
        "value": [18.4, None, 22.1],
        "timestamp": ["2024-01-15T08:00:00Z", "2024-01-15T09:00:00Z", "2024-01-15T08:00:00Z"],
    })
    result = filter_no2_readings(df)
    assert len(result) == 2
    assert result["value"].isnull().sum() == 1  # null NO2 rows are kept, not silently dropped


def _hourly(values, start="2024-01-15T00:00:00Z"):
    ts = pd.date_range(start, periods=len(values), freq="h", tz="UTC")
    return pd.DataFrame({"component": "NO2", "value": values, "timestamp": ts})


def test_value_unchanged_three_hours_is_flagged_stale():
    result = flag_quality_issues(_hourly([10.0, 12.0, 12.0, 12.0, 12.0, 9.0]))
    assert result["flag_reason"].fillna("ok").tolist() == ["ok", "ok", "ok", "stale", "stale", "ok"]


def test_two_equal_values_are_not_stale():
    result = flag_quality_issues(_hourly([10.0, 12.0, 12.0, 9.0]))
    assert not result["is_flagged"].any()


def test_null_value_is_flagged_and_kept():
    result = flag_quality_issues(_hourly([10.0, None, 11.0]))
    assert len(result) == 3
    assert result.loc[1, "flag_reason"] == "null"


def test_missing_hour_becomes_explicit_flagged_null_row():
    df = _hourly([10.0, 11.0, 12.0]).drop(index=1)
    result = flag_quality_issues(df)
    assert len(result) == 3
    assert result.loc[1, "flag_reason"] == "missing"
    assert pd.isna(result.loc[1, "value"])
