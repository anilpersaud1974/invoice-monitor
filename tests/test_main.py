from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pyodbc
import pytest

from invoice_monitor.main import main


class TestMain:
    @patch("invoice_monitor.main.Settings")
    @patch("invoice_monitor.main.configure_logging")
    @patch("invoice_monitor.main.pyodbc.connect")
    @patch("invoice_monitor.main.run_migrations")
    @patch("invoice_monitor.main.GraphClient")
    @patch("invoice_monitor.main.execute_cycle")
    def test_happy_path(
        self,
        mock_cycle: MagicMock,
        mock_graph: MagicMock,
        mock_migrations: MagicMock,
        mock_connect: MagicMock,
        mock_logging: MagicMock,
        mock_settings: MagicMock,
    ) -> None:
        config = MagicMock()
        config.worker_name = "test"
        config.graph_tenant_id = "t"
        config.graph_client_id = "c"
        config.graph_client_secret = "s"
        config.log_level = "INFO"
        config.log_file = None
        config.sqlserver_connection_string = "conn"
        mock_settings.return_value = config

        graph_instance = MagicMock()
        mock_graph.return_value = graph_instance

        conn = MagicMock(spec=pyodbc.Connection)
        mock_connect.return_value = conn

        main()

        mock_logging.assert_called_once_with("INFO", None)
        mock_connect.assert_called_once_with("conn")
        mock_migrations.assert_called_once_with(conn, "sql")
        mock_graph.assert_called_once_with("t", "c", "s")
        graph_instance.verify_auth.assert_called_once()
        mock_cycle.assert_called_once_with(config, conn, graph_instance)
        conn.close.assert_called_once()

    @patch("invoice_monitor.main.Settings")
    @patch("invoice_monitor.main.configure_logging")
    @patch("invoice_monitor.main.pyodbc.connect")
    def test_connection_failure(
        self,
        mock_connect: MagicMock,
        mock_logging: MagicMock,
        mock_settings: MagicMock,
    ) -> None:
        config = MagicMock()
        config.sqlserver_connection_string = "bad"
        config.worker_name = "test"
        config.log_level = "INFO"
        config.log_file = None
        mock_settings.return_value = config
        mock_connect.side_effect = pyodbc.Error("connection failed")

        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1


class TestHealthCheck:
    @patch("invoice_monitor.main.Settings")
    @patch("invoice_monitor.main.configure_logging")
    @patch("invoice_monitor.main.pyodbc.connect")
    @patch("invoice_monitor.main.GraphClient")
    @patch("invoice_monitor.main.requests.get")
    def test_health_check_passes(
        self,
        mock_get: MagicMock,
        mock_graph: MagicMock,
        mock_connect: MagicMock,
        mock_logging: MagicMock,
        mock_settings: MagicMock,
    ) -> None:
        config = MagicMock()
        config.worker_name = "test"
        config.log_level = "INFO"
        config.log_file = None
        config.graph_tenant_id = "t"
        config.graph_client_id = "c"
        config.graph_client_secret = "s"
        config.local_llm_endpoint = "http://localhost:11434"
        mock_settings.return_value = config

        conn = MagicMock(spec=pyodbc.Connection)
        cursor = MagicMock()
        conn.cursor.return_value = cursor
        mock_connect.return_value = conn

        graph_instance = MagicMock()
        graph_instance.verify_auth.return_value = True
        mock_graph.return_value = graph_instance

        mock_get.return_value.status_code = 200

        with pytest.raises(SystemExit) as exc:
            main(["--health-check"])
        assert exc.value.code == 0

    @patch("invoice_monitor.main.Settings")
    @patch("invoice_monitor.main.configure_logging")
    @patch("invoice_monitor.main.pyodbc.connect")
    @patch("invoice_monitor.main.GraphClient")
    def test_health_check_db_failure(
        self,
        mock_graph: MagicMock,
        mock_connect: MagicMock,
        mock_logging: MagicMock,
        mock_settings: MagicMock,
    ) -> None:
        config = MagicMock()
        config.worker_name = "test"
        config.log_level = "INFO"
        config.log_file = None
        config.graph_tenant_id = "t"
        config.graph_client_id = "c"
        config.graph_client_secret = "s"
        config.local_llm_endpoint = "http://localhost:11434"
        mock_settings.return_value = config

        mock_connect.side_effect = pyodbc.Error("db down")

        with pytest.raises(SystemExit) as exc:
            main(["--health-check"])
        assert exc.value.code == 1

    @patch("invoice_monitor.main.Settings")
    @patch("invoice_monitor.main.configure_logging")
    @patch("invoice_monitor.main.pyodbc.connect")
    @patch("invoice_monitor.main.GraphClient")
    @patch("invoice_monitor.main.requests.get")
    def test_health_check_graph_failure(
        self,
        mock_get: MagicMock,
        mock_graph: MagicMock,
        mock_connect: MagicMock,
        mock_logging: MagicMock,
        mock_settings: MagicMock,
    ) -> None:
        config = MagicMock()
        config.worker_name = "test"
        config.log_level = "INFO"
        config.log_file = None
        config.graph_tenant_id = "t"
        config.graph_client_id = "c"
        config.graph_client_secret = "s"
        config.local_llm_endpoint = "http://localhost:11434"
        mock_settings.return_value = config

        conn = MagicMock(spec=pyodbc.Connection)
        cursor = MagicMock()
        conn.cursor.return_value = cursor
        mock_connect.return_value = conn

        graph_instance = MagicMock()
        graph_instance.verify_auth.return_value = False
        mock_graph.return_value = graph_instance

        with pytest.raises(SystemExit) as exc:
            main(["--health-check"])
        assert exc.value.code == 1

    @patch("invoice_monitor.main.Settings")
    @patch("invoice_monitor.main.configure_logging")
    @patch("invoice_monitor.main.pyodbc.connect")
    @patch("invoice_monitor.main.GraphClient")
    def test_health_check_does_not_update_worker_state(
        self,
        mock_graph: MagicMock,
        mock_connect: MagicMock,
        mock_logging: MagicMock,
        mock_settings: MagicMock,
    ) -> None:
        config = MagicMock()
        config.worker_name = "test"
        config.log_level = "INFO"
        config.log_file = None
        config.graph_tenant_id = "t"
        config.graph_client_id = "c"
        config.graph_client_secret = "s"
        config.local_llm_endpoint = "http://localhost:11434"
        mock_settings.return_value = config

        conn = MagicMock(spec=pyodbc.Connection)
        cursor = MagicMock()
        conn.cursor.return_value = cursor
        mock_connect.return_value = conn

        graph_instance = MagicMock()
        graph_instance.verify_auth.return_value = True
        mock_graph.return_value = graph_instance

        with pytest.raises(SystemExit):
            main(["--health-check"])

        assert cursor.execute.call_count == 1
        sql = cursor.execute.call_args[0][0]
        assert sql.strip().upper() == "SELECT 1"


