from __future__ import annotations

from pathlib import Path

import mssql_python
import pandas as pd

REQUIRED_COLUMNS = [
    "symbol",
    "open_ts_utc",
    "close_ts_utc",
    "open",
    "high",
    "low",
    "close",
]


class FXRepository:
    """SQL Server data access boundary enforcing point-in-time reads."""

    def __init__(self, connection_string: str) -> None:
        self.connection_string = connection_string

    def _connect(self) -> mssql_python.Connection:
        return mssql_python.connect(self.connection_string)

    def init_schema(self, schema_path: str | Path = "sql/schema.sql") -> None:
        ddl = Path(schema_path).read_text(encoding="utf-8")
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(ddl)
            conn.commit()

    def upsert_ohlc(self, df: pd.DataFrame, batch_size: int = 250) -> int:
        """Idempotently upsert OHLC rows in one atomic transaction.

        batch_size <= 250 keeps each multi-row INSERT under SQL Server's
        2,100-parameter limit (250 * 7 = 1,750 parameters).
        """
        if df.empty:
            return 0

        missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
        if missing:
            raise ValueError(f"Missing required columns: {missing}")

        if batch_size < 1 or batch_size > 290:
            raise ValueError("batch_size must be between 1 and 290 for 7-column rows.")

        clean = (
            df[REQUIRED_COLUMNS]
            .drop_duplicates(subset=["symbol", "close_ts_utc"], keep="last")
            .copy()
        )
        rows = [
            (
                str(r.symbol),
                int(r.open_ts_utc),
                int(r.close_ts_utc),
                float(r.open),
                float(r.high),
                float(r.low),
                float(r.close),
            )
            for r in clean.itertuples(index=False)
        ]

        create_stage_sql = """
        CREATE TABLE #raw_fx_ohlc_stage (
            symbol        VARCHAR(16) COLLATE Latin1_General_100_BIN2 NOT NULL,
            open_ts_utc   BIGINT NOT NULL,
            close_ts_utc  BIGINT NOT NULL,
            [open]        FLOAT  NOT NULL,
            [high]        FLOAT  NOT NULL,
            [low]         FLOAT  NOT NULL,
            [close]       FLOAT  NOT NULL
        );
        """

        merge_sql = """
        MERGE INTO dbo.raw_fx_ohlc WITH (HOLDLOCK) AS target
        USING #raw_fx_ohlc_stage AS source
           ON target.symbol = source.symbol
          AND target.close_ts_utc = source.close_ts_utc
        WHEN MATCHED THEN
            UPDATE SET
                target.open_ts_utc = source.open_ts_utc,
                target.[open]      = source.[open],
                target.[high]      = source.[high],
                target.[low]       = source.[low],
                target.[close]     = source.[close]
        WHEN NOT MATCHED THEN
            INSERT (symbol, open_ts_utc, close_ts_utc, [open], [high], [low], [close])
            VALUES (
                source.symbol, source.open_ts_utc, source.close_ts_utc,
                source.[open], source.[high], source.[low], source.[close]
            );
        """

        with self._connect() as conn:
            try:
                with conn.cursor() as cursor:
                    cursor.execute(create_stage_sql)

                    for i in range(0, len(rows), batch_size):
                        chunk = rows[i : i + batch_size]
                        placeholders = ", ".join(
                            ["(?, ?, ?, ?, ?, ?, ?)"] * len(chunk)
                        )
                        flat_params = [val for row in chunk for val in row]
                        insert_sql = (
                            "INSERT INTO #raw_fx_ohlc_stage "
                            "(symbol, open_ts_utc, close_ts_utc, [open], [high], [low], [close]) "
                            f"VALUES {placeholders};"
                        )
                        cursor.execute(insert_sql, tuple(flat_params))

                    cursor.execute(merge_sql)
                conn.commit()
            except Exception:
                conn.rollback()
                raise

        return len(rows)

    def load_point_in_time(
        self,
        symbol: str,
        as_of_ts_utc: int | None = None,
        start_ts_utc: int | None = None,
    ) -> pd.DataFrame:
        """Load strictly causal OHLC bars with cutoff enforced inside SQL."""
        conditions = ["symbol = ?"]
        params: list[object] = [symbol]

        if start_ts_utc is not None:
            conditions.append("close_ts_utc >= ?")
            params.append(int(start_ts_utc))

        if as_of_ts_utc is not None:
            conditions.append("close_ts_utc <= ?")
            params.append(int(as_of_ts_utc))

        query = f"""
        SELECT symbol, open_ts_utc, close_ts_utc, [open], [high], [low], [close]
        FROM dbo.raw_fx_ohlc
        WHERE {' AND '.join(conditions)}
        ORDER BY close_ts_utc ASC;
        """

        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(query, tuple(params))
                records = cursor.fetchall()
                columns = [col[0] for col in cursor.description]

        return pd.DataFrame([tuple(r) for r in records], columns=columns)

    def get_coverage_summary(self) -> pd.DataFrame:
        query = """
        SELECT
            symbol,
            COUNT(*)          AS row_count,
            MIN(close_ts_utc) AS first_close_ts_utc,
            MAX(close_ts_utc) AS last_close_ts_utc
        FROM dbo.raw_fx_ohlc
        GROUP BY symbol
        ORDER BY symbol ASC;
        """
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(query)
                records = cursor.fetchall()
                columns = [col[0] for col in cursor.description]

        return pd.DataFrame([tuple(r) for r in records], columns=columns)

    def truncate_for_tests(self, confirm_test_db: bool = False) -> None:
        """Fast table reset strictly for fx_vol_test fixtures."""
        if not confirm_test_db or "_test" not in self.connection_string.lower():
            raise RuntimeError("Refusing to truncate a non-test database.")
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("TRUNCATE TABLE dbo.raw_fx_ohlc;")
            conn.commit()