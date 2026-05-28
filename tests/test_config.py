from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from invoice_monitor.config import (
    Settings,
    compute_backfill_start,
    normalize_backfill_period,
)


def _set_all_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVMON_APP_ENV", "dev")
    monkeypatch.setenv("INVMON_WORKER_NAME", "test-worker")
    monkeypatch.setenv(
        "INVMON_SQLSERVER_CONNECTION_STRING",
        "DRIVER={ODBC Driver 18 for SQL Server};SERVER=host;DATABASE=db;UID=u;PWD=p;",
    )
    monkeypatch.setenv("INVMON_GRAPH_TENANT_ID", "tenant-id")
    monkeypatch.setenv("INVMON_GRAPH_CLIENT_ID", "client-id")
    monkeypatch.setenv("INVMON_GRAPH_CLIENT_SECRET", "secret")
    monkeypatch.setenv("INVMON_GRAPH_SHARED_MAILBOX", "invoices@test.com")
    monkeypatch.setenv("INVMON_SCAN_OVERLAP_MINUTES", "10")
    monkeypatch.setenv("INVMON_INITIAL_BACKFILL_PERIOD", "today")
    monkeypatch.setenv("INVMON_APP_TIMEZONE", "America/New_York")
    monkeypatch.setenv("INVMON_OVERDUE_THRESHOLD_HOURS", "24")
    monkeypatch.setenv("INVMON_INTERNAL_DOMAINS", "company.com,subsidiary.com")
    monkeypatch.setenv("INVMON_LOCAL_LLM_ENDPOINT", "http://localhost:11434/api/chat")
    monkeypatch.setenv("INVMON_LOCAL_LLM_MODEL", "qwen2.5:7b")


class TestConfig:
    def test_required_vars_all_present(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        config = Settings()
        assert config.app_env == "dev"
        assert config.worker_name == "test-worker"
        assert config.scan_overlap_minutes == 10
        assert config.initial_backfill_period == "today"
        assert config.app_timezone == "America/New_York"
        assert config.overdue_threshold_hours == 24
        assert config.log_level == "INFO"
        assert config.internal_domains == "company.com,subsidiary.com"
        assert config.local_llm_endpoint == "http://localhost:11434/api/chat"
        assert config.local_llm_model == "qwen2.5:7b"
        assert config.local_llm_timeout_seconds == 120
        assert config.pdf_max_pages == 3
        assert config.pdf_max_chars == 12000
        assert config.invoice_confidence_threshold == 70

    def test_log_level_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.delenv("INVMON_LOG_LEVEL", raising=False)
        config = Settings()
        assert config.log_level == "INFO"

    def test_custom_log_level(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.setenv("INVMON_LOG_LEVEL", "DEBUG")
        config = Settings()
        assert config.log_level == "DEBUG"

    def test_missing_required_var_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.delenv("INVMON_APP_ENV", raising=False)
        with pytest.raises(ValidationError):
            Settings()

    def test_missing_internal_domains_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.delenv("INVMON_INTERNAL_DOMAINS", raising=False)
        with pytest.raises(ValidationError):
            Settings()

    def test_missing_local_llm_endpoint_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.delenv("INVMON_LOCAL_LLM_ENDPOINT", raising=False)
        with pytest.raises(ValidationError):
            Settings()

    def test_missing_local_llm_model_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.delenv("INVMON_LOCAL_LLM_MODEL", raising=False)
        with pytest.raises(ValidationError):
            Settings()

    def test_int_coercion(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        config = Settings()
        assert isinstance(config.scan_overlap_minutes, int)

    def test_shared_mailbox(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        config = Settings()
        assert config.graph_shared_mailbox == "invoices@test.com"

    def test_parsed_internal_domains(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        config = Settings()
        assert config.parsed_internal_domains == ["company.com", "subsidiary.com"]

    def test_parsed_internal_domains_strips_whitespace(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.setenv(
            "INVMON_INTERNAL_DOMAINS", "  Company.COM , Subsidiary.COM  "
        )
        config = Settings()
        assert config.parsed_internal_domains == ["company.com", "subsidiary.com"]

    def test_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        config = Settings()
        assert config.local_llm_timeout_seconds == 120
        assert config.pdf_max_pages == 3
        assert config.pdf_max_chars == 12000
        assert config.invoice_confidence_threshold == 70
        assert config.log_file is None
        assert config.initial_backfill_period == "today"
        assert config.app_timezone == "America/New_York"

    def test_log_file_default_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        config = Settings()
        assert config.log_file is None

    def test_log_file_when_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.setenv("INVMON_LOG_FILE", "/var/log/test.log")
        config = Settings()
        assert config.log_file == "/var/log/test.log"

    def test_empty_internal_domains_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.setenv("INVMON_INTERNAL_DOMAINS", "")
        with pytest.raises(ValidationError, match="at least one domain"):
            Settings()

    def test_backfill_period_defaults_to_today(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        config = Settings()
        assert config.initial_backfill_period == "today"

    def test_invalid_backfill_period_falls_back_to_today(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.setenv("INVMON_INITIAL_BACKFILL_PERIOD", "invalid_value")
        config = Settings()
        assert config.initial_backfill_period == "today"

    def test_backfill_period_case_insensitive(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.setenv("INVMON_INITIAL_BACKFILL_PERIOD", "THIS_MONTH")
        config = Settings()
        assert config.initial_backfill_period == "this_month"

    def test_backfill_period_normalizes_spaces(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.setenv("INVMON_INITIAL_BACKFILL_PERIOD", "last week")
        config = Settings()
        assert config.initial_backfill_period == "last_week"

    def test_backfill_period_normalizes_hyphens(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.setenv("INVMON_INITIAL_BACKFILL_PERIOD", "last-week")
        config = Settings()
        assert config.initial_backfill_period == "last_week"

    def test_invalid_timezone_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set_all_env(monkeypatch)
        monkeypatch.setenv("INVMON_APP_TIMEZONE", "Not/A/Timezone")
        with pytest.raises(ValidationError):
            Settings()


class TestNormalizeBackfillPeriod:
    def test_passes_through_valid(self) -> None:
        assert normalize_backfill_period("today") == "today"
        assert normalize_backfill_period("yesterday") == "yesterday"
        assert normalize_backfill_period("this_week") == "this_week"
        assert normalize_backfill_period("last_week") == "last_week"
        assert normalize_backfill_period("this_month") == "this_month"
        assert normalize_backfill_period("last_month") == "last_month"
        assert normalize_backfill_period("this_year") == "this_year"

    def test_lowercases(self) -> None:
        assert normalize_backfill_period("TODAY") == "today"
        assert normalize_backfill_period("This_Week") == "this_week"

    def test_normalizes_spaces_to_underscore(self) -> None:
        assert normalize_backfill_period("last week") == "last_week"
        assert normalize_backfill_period("this month") == "this_month"

    def test_normalizes_hyphens_to_underscore(self) -> None:
        assert normalize_backfill_period("last-week") == "last_week"

    def test_invalid_falls_back_to_today(self) -> None:
        assert normalize_backfill_period("") == "today"
        assert normalize_backfill_period("bogus") == "today"
        assert normalize_backfill_period("  ") == "today"

    def test_strips_whitespace(self) -> None:
        assert normalize_backfill_period("  today  ") == "today"


class TestComputeBackfillStart:
    def test_today_utc(self) -> None:
        utc_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_backfill_start("today", "UTC", utc_now)
        assert result == datetime(2026, 5, 26, 0, 0, 0, tzinfo=timezone.utc)

    def test_today_non_utc(self) -> None:
        utc_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_backfill_start("today", "America/New_York", utc_now)
        expected = datetime(2026, 5, 26, 4, 0, 0, tzinfo=timezone.utc)
        assert result == expected

    def test_yesterday(self) -> None:
        utc_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_backfill_start("yesterday", "America/New_York", utc_now)
        expected = datetime(2026, 5, 25, 4, 0, 0, tzinfo=timezone.utc)
        assert result == expected

    def test_this_week(self) -> None:
        utc_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_backfill_start("this_week", "America/New_York", utc_now)
        expected = datetime(2026, 5, 25, 4, 0, 0, tzinfo=timezone.utc)
        assert result == expected

    def test_last_week(self) -> None:
        utc_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_backfill_start("last_week", "America/New_York", utc_now)
        expected = datetime(2026, 5, 18, 4, 0, 0, tzinfo=timezone.utc)
        assert result == expected

    def test_this_month(self) -> None:
        utc_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_backfill_start("this_month", "America/New_York", utc_now)
        expected = datetime(2026, 5, 1, 4, 0, 0, tzinfo=timezone.utc)
        assert result == expected

    def test_last_month(self) -> None:
        utc_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_backfill_start("last_month", "America/New_York", utc_now)
        expected = datetime(2026, 4, 1, 4, 0, 0, tzinfo=timezone.utc)
        assert result == expected

    def test_this_year(self) -> None:
        utc_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_backfill_start("this_year", "America/New_York", utc_now)
        expected = datetime(2026, 1, 1, 5, 0, 0, tzinfo=timezone.utc)
        assert result == expected

    def test_last_month_january(self) -> None:
        utc_now = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_backfill_start("last_month", "America/New_York", utc_now)
        expected = datetime(2025, 12, 1, 5, 0, 0, tzinfo=timezone.utc)
        assert result == expected

    def test_get_initial_backfill_start_method(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_all_env(monkeypatch)
        config = Settings()
        utc_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = config.get_initial_backfill_start(utc_now)
        expected = datetime(2026, 5, 26, 4, 0, 0, tzinfo=timezone.utc)
        assert result == expected
