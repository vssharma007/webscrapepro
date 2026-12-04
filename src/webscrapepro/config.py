"""Application configuration loaded from environment variables and .env files."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - fallback when dotenv is optional
    def load_dotenv(*_args, **_kwargs) -> bool:
        return False


def get_project_root() -> Path:
    """Return the root directory of the WebScrapePro repository."""
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class SMTPConfig:
    """SMTP configuration sourced strictly from environment variables."""

    host: str
    port: int
    use_tls: bool
    user: str
    password: str
    sender: str
    default_recipient: str
    dry_run: bool

    @property
    def is_configured(self) -> bool:
        """Return True when SMTP credentials are present for live delivery."""
        return bool(self.host and self.user and self.password)


@dataclass(frozen=True)
class Settings:
    """Central runtime settings for WebScrapePro."""

    db_url: str
    min_delay_seconds: float
    request_timeout: float
    max_retries: int
    log_level: str
    mock_sites_dir: Path
    reports_dir: Path
    smtp: SMTPConfig


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_settings(env_file: Path | None = None) -> Settings:
    """Load settings from environment variables (and optional .env file)."""
    root = get_project_root()
    dotenv_path = env_file or (root / ".env")
    if dotenv_path.exists():
        load_dotenv(dotenv_path=dotenv_path, override=False)

    default_db_path = (root / "data" / "webscrapepro.db").as_posix()
    db_url = os.getenv("WEBSCRAPEPRO_DB_URL", f"sqlite:///{default_db_path}")

    min_delay = max(1.0, float(os.getenv("WEBSCRAPEPRO_MIN_DELAY_SECONDS", "1.0")))
    timeout = float(os.getenv("WEBSCRAPEPRO_REQUEST_TIMEOUT", "10.0"))
    max_retries = max(1, int(os.getenv("WEBSCRAPEPRO_MAX_RETRIES", "3")))
    log_level = os.getenv("WEBSCRAPEPRO_LOG_LEVEL", "INFO").upper()

    mock_sites_dir = Path(os.getenv("WEBSCRAPEPRO_MOCK_SITES_DIR", str(root / "mock_sites")))
    reports_dir = Path(os.getenv("WEBSCRAPEPRO_REPORTS_DIR", str(root / "reports")))

    smtp_user = os.getenv("SMTP_USER", "")
    smtp_from = os.getenv("SMTP_FROM", "") or smtp_user or "alerts@webscrapepro.local"
    smtp_cfg = SMTPConfig(
        host=os.getenv("SMTP_HOST", "smtp.gmail.com"),
        port=int(os.getenv("SMTP_PORT", "587")),
        use_tls=_parse_bool(os.getenv("SMTP_USE_TLS"), default=True),
        user=smtp_user,
        password=os.getenv("SMTP_PASSWORD", ""),
        sender=smtp_from,
        default_recipient=os.getenv("ALERT_DEFAULT_RECIPIENT", ""),
        dry_run=_parse_bool(os.getenv("SMTP_DRY_RUN"), default=not bool(smtp_user)),
    )

    return Settings(
        db_url=db_url,
        min_delay_seconds=min_delay,
        request_timeout=timeout,
        max_retries=max_retries,
        log_level=log_level,
        mock_sites_dir=mock_sites_dir,
        reports_dir=reports_dir,
        smtp=smtp_cfg,
    )
