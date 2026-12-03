from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import EmailStr, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

DEVELOPMENT_DATABASE = "postgresql+psycopg://pp_user:pp_dev_password@localhost:5432/pp_associates"


def https_origin(value: str) -> bool:
    try:
        url = urlsplit(value)
        return (
            value == f"https://{url.netloc}" and bool(url.hostname)
            and url.username is None and not any(char.isspace() for char in value)
            and (url.port is None or url.port > 0)
        )
    except ValueError:
        return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    app_name: str = "P & P Associates"
    environment: Literal["development", "test", "production"] = "development"
    database_url: str = Field(default=DEVELOPMENT_DATABASE, repr=False)
    app_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    jwt_secret: SecretStr | None = None
    session_minutes: int = Field(default=60, ge=1, le=480)
    invoice_template_path: str | None = None

    api_requests_per_window: int = Field(default=3000, ge=1)
    api_expensive_per_window: int = Field(default=60, ge=1)
    reset_public_url: str | None = None
    smtp_host: str | None = None
    smtp_port: int = Field(default=465, ge=1, le=65535)
    smtp_from: EmailStr | None = None
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None

    ocr_engine: Literal["auto", "tesseract", "windows"] = "auto"
    tesseract_cmd: str | None = None
    ocr_language: str = "eng"
    ocr_timeout_seconds: int = Field(default=35, ge=5, le=90)

    @model_validator(mode="after")
    def check_configuration(self):
        if self.environment == "production":
            if (not self.jwt_secret or len(self.jwt_secret.get_secret_value().encode()) < 32
                or not self.app_origins or any(not https_origin(origin) for origin in self.app_origins)):
                raise ValueError("Production requires JWT_SECRET and HTTPS APP_ORIGINS")
            try:
                database = make_url(self.database_url)
            except Exception:
                raise ValueError("Configure a valid PostgreSQL DATABASE_URL for production") from None
            if database.get_backend_name() != "postgresql" or not database.database or database.password == "pp_dev_password":
                raise ValueError("Production requires a dedicated PostgreSQL DATABASE_URL")
        if self.reset_public_url:
            origin = self.reset_public_url.rstrip("/")
            parsed = urlsplit(origin)
            local = self.environment != "production" and parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            if origin not in self.app_origins or (parsed.scheme != "https" and not local) or not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username:
                raise ValueError("RESET_PUBLIC_URL must be a configured HTTPS origin or a local development origin")
            self.reset_public_url = origin
        if self.smtp_host and (not self.smtp_from or not self.reset_public_url or bool(self.smtp_username) != bool(self.smtp_password)):
            raise ValueError("SMTP requires SMTP_FROM, RESET_PUBLIC_URL and a complete credential pair when authentication is used")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
