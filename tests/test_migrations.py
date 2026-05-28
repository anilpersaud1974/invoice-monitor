from __future__ import annotations

import os
import tempfile
from unittest.mock import MagicMock

import pyodbc
import pytest

from invoice_monitor.migrations import run_migrations


@pytest.fixture
def mock_conn() -> MagicMock:
    conn = MagicMock(spec=pyodbc.Connection)
    cursor = MagicMock(spec=pyodbc.Cursor)
    conn.cursor.return_value = cursor
    cursor.fetchall.return_value = []
    return conn


class TestRunMigrations:
    def test_runs_sql_files_in_order(self, mock_conn: MagicMock) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            for name in ["001_init.sql", "002_add_index.sql"]:
                path = os.path.join(tmpdir, name)
                with open(path, "w") as f:
                    f.write(f"-- {name}\n")

            run_migrations(mock_conn, tmpdir)

        calls = mock_conn.cursor().execute.call_args_list
        content_calls = [
            c for c in calls
            if c[0][0].startswith("--")
        ]
        assert len(content_calls) == 2
        assert "-- 001_init.sql" in content_calls[0][0][0]
        assert "-- 002_add_index.sql" in content_calls[1][0][0]

    def test_skips_already_applied(self, mock_conn: MagicMock) -> None:
        cursor = mock_conn.cursor()
        cursor.fetchall.return_value = [("001_init.sql",)]

        with tempfile.TemporaryDirectory() as tmpdir:
            for name in ["001_init.sql", "002_add_index.sql"]:
                path = os.path.join(tmpdir, name)
                with open(path, "w") as f:
                    f.write(f"-- {name}\n")

            run_migrations(mock_conn, tmpdir)

        insert_calls = [
            c for c in cursor.execute.call_args_list
            if "INSERT INTO dbo.SchemaVersions" in c[0][0]
        ]
        assert len(insert_calls) == 1
        assert insert_calls[0][0][1] == "002_add_index.sql"

    def test_no_sql_files_does_nothing(self, mock_conn: MagicMock) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            run_migrations(mock_conn, tmpdir)

        cursor = mock_conn.cursor()
        non_setup_calls = [
            c for c in cursor.execute.call_args_list
            if "SchemaVersions" not in c[0][0]
        ]
        assert len(non_setup_calls) == 0

    def test_creates_schema_versions_table(self, mock_conn: MagicMock) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            run_migrations(mock_conn, tmpdir)

        cursor = mock_conn.cursor()
        create_call = [
            c for c in cursor.execute.call_args_list
            if "CREATE TABLE dbo.SchemaVersions" in c[0][0]
        ]
        assert len(create_call) == 1

    def test_commits_after_each_migration(self, mock_conn: MagicMock) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "001_init.sql")
            with open(path, "w") as f:
                f.write("CREATE TABLE dbo.Test (Id INT);")

            run_migrations(mock_conn, tmpdir)

        assert mock_conn.commit.call_count >= 2
