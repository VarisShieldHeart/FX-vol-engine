IF OBJECT_ID(N'dbo.raw_fx_ohlc', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.raw_fx_ohlc (
        symbol        VARCHAR(16) COLLATE Latin1_General_100_BIN2 NOT NULL,
        open_ts_utc   BIGINT NOT NULL,
        close_ts_utc  BIGINT NOT NULL,
        [open]        FLOAT  NOT NULL,
        [high]        FLOAT  NOT NULL,
        [low]         FLOAT  NOT NULL,
        [close]       FLOAT  NOT NULL,

        CONSTRAINT PK_raw_fx_ohlc
            PRIMARY KEY CLUSTERED (symbol ASC, close_ts_utc ASC),

        CONSTRAINT CK_raw_fx_ohlc_symbol
            CHECK (
                LEN(TRIM(symbol)) > 0
                AND symbol = UPPER(symbol)
                AND symbol NOT LIKE ' %'
                AND symbol NOT LIKE '% '
            ),

        CONSTRAINT CK_raw_fx_ohlc_timestamps
            CHECK (open_ts_utc > 0 AND close_ts_utc = open_ts_utc + 3600),

        CONSTRAINT CK_raw_fx_ohlc_prices_positive
            CHECK ([open] > 0 AND [high] > 0 AND [low] > 0 AND [close] > 0),

        CONSTRAINT CK_raw_fx_ohlc_high_bounds
            CHECK ([high] >= [open] AND [high] >= [close] AND [high] >= [low]),

        CONSTRAINT CK_raw_fx_ohlc_low_bounds
            CHECK ([low] <= [open] AND [low] <= [close])
    );
END;