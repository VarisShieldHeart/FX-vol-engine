from __future__ import annotations

from pathlib import Path

import pytest

from fx_vol_engine.data.loader import ingest_all, ingest_csv, load_forexcom_csv
from fx_vol_engine.data.repository import REQUIRED_COLUMNS


def _write_csv(path: Path, lines: list[str]) -> Path:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_load_forexcom_csv_normalizes_schema_and_utc(tmp_path: Path) -> None:
    # Asia/Tehran is UTC+03:30 in Jan 2024 -> 03:30 local == 00:00 UTC
    csv_file = _write_csv(
        tmp_path / "eurusd.csv",
        [
            "2024.01.02,03:30,1.1000,1.1020,1.0990,1.1010,0",
            "2024.01.02,04:30,1.1010,1.1030,1.1005,1.1025,0",
            "2024.01.02,05:30,1.1025,1.1040,1.1015,1.1030,0",
        ],
    )

    df = load_forexcom_csv(csv_file, symbol=" eurusd ")

    assert list(df.columns) == REQUIRED_COLUMNS
    assert len(df) == 3
    assert (df["symbol"] == "EURUSD").all()
    assert df["open_ts_utc"].tolist() == [1704153600, 1704157200, 1704160800]
    assert df["close_ts_utc"].tolist() == [1704157200, 1704160800, 1704164400]
    assert df["close"].tolist() == pytest.approx([1.1010, 1.1025, 1.1030])


def test_load_forexcom_csv_disambiguates_tehran_dst_fallback(tmp_path: Path) -> None:
    # 2022.09.21 23:30 occurred twice in Asia/Tehran (+04:30 then +03:30)
    csv_file = _write_csv(
        tmp_path / "usdjpy_dst.csv",
        [
            "2022.09.21,22:30,144.241,144.702,143.402,143.497,0",
            "2022.09.21,23:30,143.497,144.056,143.452,143.866,0",
            "2022.09.21,23:30,143.866,144.095,143.866,144.081,0",
            "2022.09.22,00:30,144.081,144.098,143.990,144.077,0",
        ],
    )

    df = load_forexcom_csv(csv_file, symbol="USDJPY")

    assert len(df) == 4
    assert df["open_ts_utc"].tolist() == [
        1663783200,  # 2022-09-21 18:00 UTC (+04:30)
        1663786800,  # 2022-09-21 19:00 UTC (+04:30)
        1663790400,  # 2022-09-21 20:00 UTC (+03:30)
        1663794000,  # 2022-09-21 21:00 UTC (+03:30)
    ]
    assert (df["close_ts_utc"] - df["open_ts_utc"] == 3600).all()
    assert df.loc[1, "close"] == pytest.approx(143.866)
    assert df.loc[2, "close"] == pytest.approx(144.081)


def test_load_forexcom_csv_drop_last_bar_toggle(tmp_path: Path) -> None:
    csv_file = _write_csv(
        tmp_path / "tail.csv",
        [
            "2024.01.02,03:30,1.1000,1.1020,1.0990,1.1010,0",
            "2024.01.02,04:30,1.1010,1.1030,1.1005,1.1025,0",
            "2024.01.02,05:30,1.1025,1.1040,1.1015,1.1030,0",
        ],
    )

    full_df = load_forexcom_csv(csv_file, symbol="EURUSD", drop_last_bar=False)
    trimmed_df = load_forexcom_csv(csv_file, symbol="EURUSD", drop_last_bar=True)

    assert len(full_df) == 3
    assert len(trimmed_df) == 2
    assert int(trimmed_df["open_ts_utc"].iloc[-1]) == 1704157200


def test_load_forexcom_csv_rejects_duplicate_utc_timestamp(tmp_path: Path) -> None:
    csv_file = _write_csv(
        tmp_path / "dup.csv",
        [
            "2024.01.02,03:30,1.1000,1.1020,1.0990,1.1010,0",
            "2024.01.02,03:30,1.1010,1.1030,1.1005,1.1025,0",
        ],
    )

    with pytest.raises(ValueError, match="Duplicate UTC timestamps"):
        load_forexcom_csv(csv_file, symbol="EURUSD")


def test_load_forexcom_csv_rejects_nan_ohlc(tmp_path: Path) -> None:
    csv_file = _write_csv(
        tmp_path / "nan.csv",
        [
            "2024.01.02,03:30,1.1000,,1.0990,1.1010,0",
        ],
    )

    with pytest.raises(ValueError, match="NaN OHLC"):
        load_forexcom_csv(csv_file, symbol="EURUSD")


def test_load_forexcom_csv_rejects_blank_symbol(tmp_path: Path) -> None:
    csv_file = _write_csv(
        tmp_path / "blank_sym.csv",
        ["2024.01.02,03:30,1.1000,1.1020,1.0990,1.1010,0"],
    )

    with pytest.raises(ValueError, match="non-empty"):
        load_forexcom_csv(csv_file, symbol="   ")


def test_ingest_csv_is_idempotent(repo, tmp_path: Path) -> None:
    csv_file = _write_csv(
        tmp_path / "gbpusd.csv",
        [
            "2024.01.02,03:30,1.2700,1.2720,1.2690,1.2710,0",
            "2024.01.02,04:30,1.2710,1.2730,1.2705,1.2725,0",
        ],
    )

    assert ingest_csv(csv_file, "GBPUSD", repo=repo) == 2
    assert ingest_csv(csv_file, "GBPUSD", repo=repo) == 2

    loaded = repo.load_point_in_time("GBPUSD")
    assert len(loaded) == 2
    assert loaded["close_ts_utc"].tolist() == [1704157200, 1704160800]


def test_ingest_all_loads_multiple_symbols_and_drops_tail_bar(
    repo, tmp_path: Path
) -> None:
    eur_file = _write_csv(
        tmp_path / "eur.csv",
        [
            "2024.01.02,03:30,1.1000,1.1020,1.0990,1.1010,0",
            "2024.01.02,04:30,1.1010,1.1030,1.1005,1.1025,0",
            "2024.01.02,05:30,1.1025,1.1040,1.1015,1.1030,0",
        ],
    )
    jpy_file = _write_csv(
        tmp_path / "jpy.csv",
        [
            "2024.01.02,03:30,141.000,141.200,140.900,141.100,0",
            "2024.01.02,04:30,141.100,141.300,141.050,141.250,0",
        ],
    )

    counts = ingest_all(
        repo=repo,
        files={"EURUSD": eur_file, "USDJPY": jpy_file},
        drop_last_bar=True,
    )

    assert counts == {"EURUSD": 2, "USDJPY": 1}
    summary = repo.get_coverage_summary().set_index("symbol")
    assert int(summary.loc["EURUSD", "row_count"]) == 2
    assert int(summary.loc["USDJPY", "row_count"]) == 1