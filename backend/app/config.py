from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables (or a local .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str = "redis://localhost:6379/0"
    # Signs the short-lived agent access tokens. Generate with: openssl rand -hex 32
    secret_key: SecretStr = Field(min_length=32)

    # Public address of the website. Used in emails, pairing links and the origin check.
    web_url: str = "http://localhost:3000"
    # Extra websites allowed to call the API from a browser, as a JSON list.
    extra_origins: list[str] = []
    # Shared with the website when it runs somewhere else (Vercel) and passes requests on.
    # Its requests all come from a few addresses, so it also tells us who the visitor is.
    proxy_secret: SecretStr = SecretStr("")
    cookie_secure: bool = True

    s3_endpoint_url: str | None = None
    # Address that browsers and agents use, when it differs from the one the API uses.
    s3_public_endpoint_url: str | None = None
    s3_region: str = "us-east-1"
    s3_bucket: str = "cloud-printing"
    s3_access_key: SecretStr
    s3_secret_key: SecretStr

    # Emails are written to the log when no SMTP host is set.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    mail_from: str = "Cloud Printing <no-reply@localhost>"

    session_days: int = 30
    agent_token_minutes: int = 15
    pairing_minutes: int = 10
    upload_link_minutes: int = 15
    download_link_minutes: int = 5

    max_upload_mb: int = 50
    max_pages: int = 500
    max_active_jobs_per_user: int = 50

    # Files never outlive this, and unprinted jobs expire at the same moment.
    keep_files_hours: int = 24
    claim_lease_seconds: int = 120
    printing_timeout_seconds: int = 900
    max_claim_attempts: int = 5
    agent_offline_after_seconds: int = 150
    sweep_seconds: float = 15

    @property
    def allowed_origins(self) -> list[str]:
        return [o.rstrip("/") for o in [self.web_url, *self.extra_origins]]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
