import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"

load_dotenv(PROJECT_ROOT / ".env")


def get_db_conn_str(test: bool = False) -> str:
    key = "MSSQL_TEST_CONN_STR" if test else "MSSQL_CONN_STR"
    value = os.getenv(key)
    if not value:
        raise ValueError(f"{key} is not set. Check your root .env file.")
    return value