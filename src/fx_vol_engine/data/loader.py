from __future__ import annotations

from pathlib import Path

import pandas as pd

from fx_vol_engine.config import RAW_DATA_DIR, get_db_conn_str
from fx_vol_engine.data.repository import FXRepository, REQUIRED_COLUMNS

RAW_CSV_FILES: dict[str, Path] = {
    "EURUSD": RAW_DATA_DIR / "EURUSD-60minute.csv",
    "GBPUSD": RAW_DATA_DIR / "GBPUSD-60minute.csv",
    "USDJPY": RAW_DATA_DIR / "USDJPY-60minute.csv",
}


def load_forexcom_csv(
    csv_path: str | Path,
    symbol: str,
    source_tz: str = "Asia/Tehran",
    drop_last_bar: bool = False,
) -> pd.DataFrame:
    """Parse a headerless FOREXCOM 1H CSV into a UTC-normalized OHLC DataFrame."""
    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        raise ValueError("symbol must be a non-empty string.")

    df = pd.read_csv(
        csv_path,
        sep=",",
        header=None,
        names=["date", "time", "open", "high", "low", "close"],
        usecols=[0, 1, 2, 3, 4, 5],
        dtype={
            "date": "string",
            "time": "string",
            "open": "float64",
            "high": "float64",
            "low": "float64",
            "close": "float64",
        },
    )

    if df.empty:
        return pd.DataFrame(columns=REQUIRED_COLUMNS)

    if df[["open", "high", "low", "close"]].isna().any().any():
        raise ValueError(f"NaN OHLC values found in {csv_path}")

    open_utc = (
        pd.to_datetime(df["date"] + " " + df["time"], format="%Y.%m.%d %H:%M")
        .dt.tz_localize(source_tz, ambiguous="infer")
        .dt.tz_convert("UTC")
    )

    df["symbol"] = clean_symbol
    df["open_ts_utc"] = open_utc.dt.as_unit("s").astype("int64")
    df["close_ts_utc"] = df["open_ts_utc"] + 3600

    if drop_last_bar:
        df = df.iloc[:-1].copy()

    if df["close_ts_utc"].duplicated().any():
        raise ValueError(f"Duplicate UTC timestamps found in {csv_path}")

    return df[REQUIRED_COLUMNS].reset_index(drop=True)


def ingest_csv(
    csv_path: str | Path,
    symbol: str,
    repo: FXRepository,
    source_tz: str = "Asia/Tehran",
    drop_last_bar: bool = False,
) -> int:
    """Load one broker CSV and idempotently upsert its bars into SQL Server."""
    df = load_forexcom_csv(
        csv_path=csv_path,
        symbol=symbol,
        source_tz=source_tz,
        drop_last_bar=drop_last_bar,
    )
    return repo.upsert_ohlc(df)


def ingest_all(
    repo: FXRepository | None = None,
    files: dict[str, Path] | None = None,
    source_tz: str = "Asia/Tehran",
    drop_last_bar: bool = True,
) -> dict[str, int]:
    """Ingest all configured FX pair CSVs into SQL Server."""
    target_repo = repo if repo is not None else FXRepository(get_db_conn_str())
    target_files = files if files is not None else RAW_CSV_FILES

    counts: dict[str, int] = {}
    for symbol, csv_path in target_files.items():
        upserted = ingest_csv(
            csv_path=csv_path,
            symbol=symbol,
            repo=target_repo,
            source_tz=source_tz,
            drop_last_bar=drop_last_bar,
        )
        counts[symbol] = upserted
        print(f"{symbol}: upserted {upserted:,} bars from {csv_path.name}")

    return counts


if __name__ == "__main__":
    dev_repo = FXRepository(get_db_conn_str())
    ingest_all(repo=dev_repo, drop_last_bar=True)
    print("\nDatabase coverage summary:")
    print(dev_repo.get_coverage_summary().to_string(index=False))