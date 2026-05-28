from __future__ import annotations

import os
from pathlib import Path

import pyodbc


def run_migrations(conn: pyodbc.Connection, sql_dir: str | Path) -> None:
    cursor = conn.cursor()
    _ensure_schema_versions(cursor)
    conn.commit()

    applied = _get_applied(cursor)
    sql_files = sorted(f for f in os.listdir(sql_dir) if f.endswith(".sql"))

    for filename in sql_files:
        if filename in applied:
            continue
        path = os.path.join(sql_dir, filename)
        with open(path) as f:
            sql = f.read()
        cursor.execute(sql)
        cursor.execute(
            "INSERT INTO dbo.SchemaVersions (Version) VALUES (?)",
            filename,
        )
        conn.commit()


def _ensure_schema_versions(cursor: pyodbc.Cursor) -> None:
    cursor.execute(
        "IF NOT EXISTS ("
        "  SELECT * FROM sys.tables"
        "  WHERE name = 'SchemaVersions' AND schema_id = SCHEMA_ID('dbo')"
        ") "
        "CREATE TABLE dbo.SchemaVersions ("
        "    Version NVARCHAR(255) NOT NULL PRIMARY KEY,"
        "    AppliedAt DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()"
        ")"
    )


def _get_applied(cursor: pyodbc.Cursor) -> set[str]:
    cursor.execute("SELECT Version FROM dbo.SchemaVersions")
    return {row[0] for row in cursor.fetchall()}
