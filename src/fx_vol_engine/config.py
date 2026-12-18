import os
from dotenv import load_dotenv

load_dotenv()


def get_db_conn_str(test: bool = False) -> str:
    key = "MSSQL_TEST_CONN_STR" if test else "MSSQL_CONN_STR"
    value = os.getenv(key)
    if not value:
        raise ValueError(f"{key} is not set. Check your root .env file.")
    return value