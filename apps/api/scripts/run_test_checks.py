"""Run the API test suite and migration 002 data-preservation round trip.

This runner is intentionally locked to the disposable Compose test database.
It resets that database before checking migrations so repeated runs are safe.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from urllib.parse import urlsplit

import asyncpg

ORG_ID = "00000000-0000-0000-0000-000000000101"
PROJECT_ID = "00000000-0000-0000-0000-000000000102"
OLD_TRACE_ID = "00000000-0000-0000-0000-000000000103"
OLD_SPAN_ID = "00000000-0000-0000-0000-000000000104"
STOPPED_TRACE_ID = "00000000-0000-0000-0000-000000000105"
STOPPED_SPAN_ID = "00000000-0000-0000-0000-000000000106"


def run_alembic(action: str, revision: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", action, revision],
        check=True,
        env=os.environ.copy(),
    )


async def migration_002_round_trip() -> None:
    database_url = os.environ["DATABASE_URL"]
    parsed = urlsplit(database_url.replace("postgresql+asyncpg://", "postgresql://", 1))
    if parsed.hostname != "postgres-test" or parsed.path != "/agentlens_test":
        raise RuntimeError(
            "Refusing destructive migration checks outside the Compose agentlens_test database"
        )

    # This service has no volume and is dedicated to tests; reset it so the
    # command can be repeated without stale schema or fixture rows.
    run_alembic("downgrade", "base")
    run_alembic("upgrade", "001")

    connection = await asyncpg.connect(database_url.replace("+asyncpg", ""))
    try:
        await connection.execute(
            "INSERT INTO organizations (id, name, slug) VALUES ($1, $2, $3)",
            ORG_ID,
            "Migration fixture",
            "migration-fixture-002",
        )
        await connection.execute(
            "INSERT INTO projects (id, org_id, name, slug) VALUES ($1, $2, $3, $4)",
            PROJECT_ID,
            ORG_ID,
            "Migration fixture project",
            "migration-fixture-002",
        )
        await connection.execute(
            "INSERT INTO traces (id, project_id, name, status, started_at) "
            "VALUES ($1, $2, $3, 'error', now())",
            OLD_TRACE_ID,
            PROJECT_ID,
            "pre-existing trace",
        )
        await connection.execute(
            "INSERT INTO spans (id, trace_id, project_id, name, span_type, status, started_at) "
            "VALUES ($1, $2, $3, $4, 'tool', 'error', now())",
            OLD_SPAN_ID,
            OLD_TRACE_ID,
            PROJECT_ID,
            "pre-existing span",
        )

        run_alembic("upgrade", "002")
        old_rows = await connection.fetchrow(
            "SELECT t.status AS trace_status, s.status AS span_status "
            "FROM traces t JOIN spans s ON s.trace_id = t.id WHERE t.id = $1",
            OLD_TRACE_ID,
        )
        assert old_rows["trace_status"] == "error" and old_rows["span_status"] == "error", old_rows

        await connection.execute(
            "INSERT INTO traces (id, project_id, name, status, started_at) "
            "VALUES ($1, $2, $3, 'stopped', now())",
            STOPPED_TRACE_ID,
            PROJECT_ID,
            "stopped migration fixture",
        )
        await connection.execute(
            "INSERT INTO spans (id, trace_id, project_id, name, span_type, status, started_at) "
            "VALUES ($1, $2, $3, $4, 'tool', 'stopped', now())",
            STOPPED_SPAN_ID,
            STOPPED_TRACE_ID,
            PROJECT_ID,
            "stopped migration fixture span",
        )

        run_alembic("downgrade", "001")
        downgraded_rows = await connection.fetch(
            "SELECT id::text AS id, status FROM traces WHERE id = ANY($1::uuid[]) "
            "UNION ALL SELECT id::text AS id, status FROM spans WHERE id = ANY($2::uuid[])",
            [OLD_TRACE_ID, STOPPED_TRACE_ID],
            [OLD_SPAN_ID, STOPPED_SPAN_ID],
        )
        statuses = {row["id"]: row["status"] for row in downgraded_rows}
        assert statuses == {
            OLD_TRACE_ID: "error",
            STOPPED_TRACE_ID: "error",
            OLD_SPAN_ID: "error",
            STOPPED_SPAN_ID: "error",
        }, statuses

        run_alembic("upgrade", "002")
        upgraded_rows = await connection.fetchrow(
            "SELECT t.status AS trace_status, s.status AS span_status "
            "FROM traces t JOIN spans s ON s.trace_id = t.id WHERE t.id = $1",
            OLD_TRACE_ID,
        )
        assert (
            upgraded_rows["trace_status"] == "error"
            and upgraded_rows["span_status"] == "error"
        ), upgraded_rows
        await connection.execute(
            "UPDATE traces SET status = 'stopped' WHERE id = $1", STOPPED_TRACE_ID
        )
        await connection.execute(
            "UPDATE spans SET status = 'stopped' WHERE id = $1", STOPPED_SPAN_ID
        )
        print(
            "Migration 002 passed: upgrade preserved pre-existing trace/span; "
            "downgrade mapped stopped rows to error; second upgrade succeeded."
        )
    finally:
        await connection.execute("DELETE FROM spans WHERE id = ANY($1::uuid[])", [OLD_SPAN_ID, STOPPED_SPAN_ID])
        await connection.execute("DELETE FROM traces WHERE id = ANY($1::uuid[])", [OLD_TRACE_ID, STOPPED_TRACE_ID])
        await connection.execute("DELETE FROM projects WHERE id = $1", PROJECT_ID)
        await connection.execute("DELETE FROM organizations WHERE id = $1", ORG_ID)
        await connection.close()


def main() -> int:
    asyncio.run(migration_002_round_trip())
    return subprocess.run([sys.executable, "-m", "pytest", "tests", "-q"], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
