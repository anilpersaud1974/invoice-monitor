from __future__ import annotations

import zoneinfo
from datetime import datetime, timedelta, timezone

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings

from .filtering import parse_internal_domains

VALID_BACKFILL_PERIODS = {
    "today",
    "yesterday",
    "this_week",
    "last_week",
    "this_month",
    "last_month",
    "this_year",
}


def normalize_backfill_period(raw: str) -> str:
    normalized = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if normalized not in VALID_BACKFILL_PERIODS:
        return "today"
    return normalized


def compute_backfill_start(
    period: str, timezone_name: str, utc_now: datetime
) -> datetime:
    tz = zoneinfo.ZoneInfo(timezone_name)
    local = utc_now.astimezone(tz)

    period_norm = normalize_backfill_period(period)
    start: datetime

    if period_norm == "today":
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period_norm == "yesterday":
        start = (local - timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    elif period_norm == "this_week":
        start = (local - timedelta(days=local.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    elif period_norm == "last_week":
        start = (local - timedelta(days=local.weekday() + 7)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    elif period_norm == "this_month":
        start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period_norm == "last_month":
        first_of_this = local.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        start = (first_of_this - timedelta(days=1)).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
    elif period_norm == "this_year":
        start = local.replace(
            month=1, day=1, hour=0, minute=0, second=0, microsecond=0
        )
    else:
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)

    return start.astimezone(timezone.utc)


class Settings(BaseSettings):
    model_config = {"env_prefix": "INVMON_"}

    app_env: str
    worker_name: str
    sqlserver_connection_string: str = Field(repr=False)
    graph_tenant_id: str
    graph_client_id: str
    graph_client_secret: str = Field(repr=False)
    graph_shared_mailbox: str
    scan_overlap_minutes: int = Field(gt=0)
    initial_backfill_period: str = "today"
    app_timezone: str = "UTC"
    overdue_threshold_hours: int = Field(gt=0)
    internal_domains: str
    local_llm_endpoint: str
    local_llm_model: str
    local_llm_timeout_seconds: int = Field(default=120, gt=0)
    pdf_max_pages: int = Field(default=3, gt=0)
    pdf_max_chars: int = Field(default=12000, ge=0)
    invoice_confidence_threshold: int = Field(default=70, ge=0, le=100)
    debug_extract_dir: str | None = None
    log_file: str | None = None
    log_level: str = "INFO"

    @field_validator("initial_backfill_period")
    @classmethod
    def _normalize_backfill_period(cls, v: str) -> str:
        return normalize_backfill_period(v)

    @field_validator("app_timezone")
    @classmethod
    def _validate_timezone(cls, v: str) -> str:
        try:
            zoneinfo.ZoneInfo(v)
        except (zoneinfo.ZoneInfoNotFoundError, TypeError):
            raise ValueError(
                f"INVMON_APP_TIMEZONE '{v}' is not a valid IANA timezone"
            )
        return v

    @field_validator("internal_domains")
    @classmethod
    def _internal_domains_not_empty(cls, v: str) -> str:
        if not parse_internal_domains(v):
            raise ValueError(
                "INVMON_INTERNAL_DOMAINS must contain at least one domain"
            )
        return v

    @property
    def parsed_internal_domains(self) -> list[str]:
        return parse_internal_domains(self.internal_domains)

    def get_initial_backfill_start(self, utc_now: datetime) -> datetime:
        return compute_backfill_start(
            self.initial_backfill_period, self.app_timezone, utc_now
        )
