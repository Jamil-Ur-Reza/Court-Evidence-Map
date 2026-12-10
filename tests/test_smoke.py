"""Smoke test: Postgres is reachable and pgvector is available."""

from sem.db import connect


def test_postgres_pgvector():
    with connect() as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        row = conn.execute(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
        ).fetchone()
        assert row is not None
        print(f"pgvector version: {row[0]}")
        dist = conn.execute("SELECT '[1,2,3]'::vector <-> '[1,2,4]'::vector").fetchone()[0]
        assert dist == 1.0
