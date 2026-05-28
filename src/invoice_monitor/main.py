from __future__ import annotations

import argparse
import logging
import sys
import traceback

import pyodbc
import requests
from pydantic import ValidationError

from .config import Settings
from .graph_client import GraphClient
from .logging_setup import configure_logging
from .migrations import run_migrations
from .worker_state import execute_cycle

logger = logging.getLogger(__name__)


def _load_config() -> Settings:
    try:
        return Settings()
    except ValidationError as e:
        msg = str(e)
        for sensitive in ("sqlserver_connection_string", "graph_client_secret"):
            msg = msg.replace(sensitive, f"{sensitive}=***")
        print(f"Configuration error:\n{msg}", file=sys.stderr)
        sys.exit(1)


def health_check() -> None:
    config = _load_config()
    configure_logging(config.log_level, config.log_file)
    logger.info("Health check starting for worker: %s", config.worker_name)

    try:
        logger.info("Checking SQL Server connectivity...")
        conn = pyodbc.connect(config.sqlserver_connection_string, timeout=10)
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.fetchone()
        conn.close()
        logger.info("SQL Server connectivity OK")
    except Exception as e:
        logger.error("SQL Server connectivity FAILED: %s", e)
        sys.exit(1)

    try:
        logger.info("Checking Microsoft Graph authentication...")
        graph_client = GraphClient(
            config.graph_tenant_id,
            config.graph_client_id,
            config.graph_client_secret,
        )
        if graph_client.verify_auth():
            logger.info("Microsoft Graph authentication OK")
        else:
            logger.error("Microsoft Graph authentication FAILED: verify_auth returned False")
            sys.exit(1)
    except Exception as e:
        logger.error("Microsoft Graph authentication FAILED: %s", e)
        sys.exit(1)

    try:
        endpoint = config.local_llm_endpoint.rstrip("/")
        logger.info("Checking local LLM endpoint at %s...", endpoint)
        resp = requests.get(f"{endpoint}/api/tags", timeout=10)
        resp.raise_for_status()
        logger.info("Local LLM endpoint OK")
    except Exception:
        logger.warning(
            "Local LLM endpoint not reachable — worker will still function "
            "using heuristic-only classification"
        )

    logger.info("Health check passed")
    sys.exit(0)


def main(argv: list[str] | None = None) -> None:
    if argv is not None:
        parser = argparse.ArgumentParser(description="Invoice Monitor Worker")
        parser.add_argument("--health-check", action="store_true", help="Run connectivity health check")
        args = parser.parse_args(argv)
        if args.health_check:
            health_check()
            return

    config = _load_config()
    configure_logging(config.log_level, config.log_file)
    logger.info("Starting invoice-monitor worker: %s", config.worker_name)

    conn: pyodbc.Connection | None = None
    try:
        logger.info("Connecting to SQL Server")
        conn = pyodbc.connect(config.sqlserver_connection_string)

        logger.info("Running SQL migrations")
        run_migrations(conn, "sql")

        logger.info("Authenticating to Microsoft Graph")
        graph_client = GraphClient(
            config.graph_tenant_id,
            config.graph_client_id,
            config.graph_client_secret,
        )
        graph_client.verify_auth()
        logger.info("Graph authentication verified")

        execute_cycle(config, conn, graph_client)

        logger.info("Worker completed successfully")
    except Exception:
        logger.exception("Worker failed")
        if conn is not None:
            try:
                cursor = conn.cursor()
                from .repository import mark_failed as _mark_failed

                _mark_failed(cursor, config.worker_name, traceback.format_exc())
                conn.commit()
            except Exception as inner:
                logger.error("Failed to record worker error state: %s", inner)
        sys.exit(1)
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    main(sys.argv[1:])
