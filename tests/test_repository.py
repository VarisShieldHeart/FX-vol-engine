from __future__ import annotations

import mssql_python
import pandas as pd
import pytest

from fx_vol_engine.config import get_db_conn_str
from fx_vol_engine.data.repository import FXRepository

BASE_TS = 1704067200  # 2024-01-01 00:00:00 UTC


def test_upsert_ohlc_is_idempotent(repo, make_ohlc_df) -> None:
    initial = make_ohlc_df(n_bars=5, start_open_ts=BASE_TS, base_price=1.1000)
    assert repo.upsert_ohlc(initial) == 5

    # Overlap the last 2 bars with updated prices + append 1 brand-new bar
    overlap_and_new = make_ohlc_df(
        n_bars=3,
        start_open_ts=BASE_TS + 3 * 3600,
        base_price=1.2500,
    )
    assert repo.upsert_ohlc(overlap_and_new) == 3

    loaded = repo.load_point_in_time("EURUSD")
    assert len(loaded) == 6
    assert loaded.loc[0, "open"] == pytest.approx(1.1000)
    assert loaded.loc[3, "close"] == pytest.approx(overlap_and_new.loc[0, "close"])
    assert loaded.loc[4, "high"] == pytest.approx(overlap_and_new.loc[1, "high"])
    assert loaded.loc[5, "close"] == pytest.approx(overlap_and_new.loc[2, "close"])


def test_load_point_in_time_enforces_causality_and_windowing(repo, make_ohlc_df) -> None:
    eurusd = make_ohlc_df(n_bars=5, symbol="EURUSD", start_open_ts=BASE_TS)
    gbpusd = make_ohlc_df(n_bars=2, symbol="GBPUSD", start_open_ts=BASE_TS, base_price=1.2700)
    repo.upsert_ohlc(pd.concat([eurusd, gbpusd], ignore_index=True))

    cutoff = int(eurusd.loc[2, "close_ts_utc"])
    pit = repo.load_point_in_time("EURUSD", as_of_ts_utc=cutoff)

    assert len(pit) == 3
    assert (pit["symbol"] == "EURUSD").all()
    assert pit["close_ts_utc"].is_monotonic_increasing
    assert int(pit["close_ts_utc"].max()) == cutoff

    start = int(eurusd.loc[1, "close_ts_utc"])
    window = repo.load_point_in_time("EURUSD", start_ts_utc=start, as_of_ts_utc=cutoff)
    assert len(window) == 2
    assert window["close_ts_utc"].tolist() == [start, cutoff]


@pytest.mark.parametrize(
    ("column", "bad_value"),
    [
        ("symbol", "eurusd"),
        ("symbol", " EURUSD"),
        ("close_ts_utc", BASE_TS + 3600 + 1800),
        ("high", 1.0980),
        ("low", 1.1005),
        ("low", 0.0),
        ("open", -1.0),
    ],
    ids=[
        "lowercase_symbol",
        "leading_space_symbol",
        "wrong_bar_width",
        "high_below_low",
        "low_above_open",
        "zero_price",
        "negative_price",
    ],
)
def test_check_constraints_reject_invalid_rows_and_rollback(
    repo, make_ohlc_df, column: str, bad_value: object
) -> None:
    valid_row = make_ohlc_df(n_bars=1, start_open_ts=BASE_TS)
    bad_row = make_ohlc_df(n_bars=1, start_open_ts=BASE_TS + 3600)
    bad_row.loc[0, column] = bad_value

    mixed = pd.concat([valid_row, bad_row], ignore_index=True)

    with pytest.raises(mssql_python.IntegrityError):
        repo.upsert_ohlc(mixed)

    # Transaction must roll back completely so even valid_row is not persisted
    assert repo.get_coverage_summary().empty


def test_upsert_ohlc_handles_multiple_chunks(repo, make_ohlc_df) -> None:
    df = make_ohlc_df(n_bars=600, start_open_ts=BASE_TS)
    assert repo.upsert_ohlc(df, batch_size=250) == 600

    summary = repo.get_coverage_summary()
    assert len(summary) == 1
    assert int(summary.loc[0, "row_count"]) == 600
    assert int(summary.loc[0, "first_close_ts_utc"]) == int(df["close_ts_utc"].min())
    assert int(summary.loc[0, "last_close_ts_utc"]) == int(df["close_ts_utc"].max())


def test_truncate_guardrails(repo) -> None:
    dev_repo = FXRepository(get_db_conn_str(test=False))

    with pytest.raises(RuntimeError):
        dev_repo.truncate_for_tests(confirm_test_db=True)

    with pytest.raises(RuntimeError):
        repo.truncate_for_tests(confirm_test_db=False)