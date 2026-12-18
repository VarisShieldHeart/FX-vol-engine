from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pandas as pd
import pytest

from fx_vol_engine.config import get_db_conn_str
from fx_vol_engine.data.repository import FXRepository

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "sql" / "schema.sql"


@pytest.fixture(scope="session")
def _session_repo() -> FXRepository:
    """Ensure dbo.raw_fx_ohlc exists in fx_vol_test once per test session."""
    repo = FXRepository(get_db_conn_str(test=True))
    repo.init_schema(SCHEMA_PATH)
    return repo


@pytest.fixture
def repo(_session_repo: FXRepository) -> Iterator[FXRepository]:
    """Provide a clean, empty fx_vol_test table for every test."""
    _session_repo.truncate_for_tests(confirm_test_db=True)
    yield _session_repo
    _session_repo.truncate_for_tests(confirm_test_db=True)


@pytest.fixture
def make_ohlc_df() -> Callable[..., pd.DataFrame]:
    """Factory fixture returning valid consecutive 1-hour OHLC DataFrames."""

    def _make(
        n_bars: int = 5,
        symbol: str = "EURUSD",
        start_open_ts: int = 1704067200,  # 2024-01-01 00:00:00 UTC
        base_price: float = 1.1000,
    ) -> pd.DataFrame:
        rows = []
        for i in range(n_bars):
            open_ts = start_open_ts + i * 3600
            close_ts = open_ts + 3600
            open_px = round(base_price + i * 0.0001, 5)
            close_px = round(open_px + 0.0002, 5)
            high_px = round(max(open_px, close_px) + 0.0010, 5)
            low_px = round(min(open_px, close_px) - 0.0010, 5)
            rows.append(
                {
                    "symbol": symbol,
                    "open_ts_utc": open_ts,
                    "close_ts_utc": close_ts,
                    "open": open_px,
                    "high": high_px,
                    "low": low_px,
                    "close": close_px,
                }
            )
        return pd.DataFrame(rows)

    return _make