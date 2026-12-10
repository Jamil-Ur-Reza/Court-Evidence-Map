"""Database connection helpers."""

import os

import psycopg
from dotenv import load_dotenv

DEFAULT_DATABASE_URL = "postgresql://sem:sem@localhost:5432/sem"


def database_url() -> str:
    load_dotenv()
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def connect() -> psycopg.Connection:
    return psycopg.connect(database_url(), autocommit=True)
