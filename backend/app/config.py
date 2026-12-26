import re
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    app_api_key: str | None = None
    income_webhook_secret: str | None = None
    income_webhook_secrets: dict[str, str] = Field(default_factory=dict)
    encryption_key: str | None = None
    tavily_api_key: str | None = None
    github_oauth_client_id: str | None = None
    github_oauth_client_secret: str | None = None
    github_oauth_redirect_uri: str | None = None
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: str | None = None
    google_oauth_redirect_uri: str | None = None
    public_app_url: str = "http://localhost:8080"
    database_url: str = "sqlite+aiosqlite:///./ecosystem.db"
    ollama_base_url: str = "http://localhost:11434"
    ollama_request_timeout_seconds: int = Field(default=300, ge=1, le=1800)
    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    sandbox_enabled: bool = False
    sandbox_jobs_path: str = "/sandbox_jobs"
    sandbox_timeout_seconds: int = 35
    browser_enabled: bool = False
    browser_jobs_path: str = "/browser_jobs"
    browser_timeout_seconds: int = Field(default=25, ge=5, le=25)
    media_editor_enabled: bool = False
    media_editor_jobs_path: str = "/media_jobs"
    media_editor_timeout_seconds: int = Field(default=240, ge=30, le=360)

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("app_env")
    @classmethod
    def normalize_environment(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"development", "production"}:
            raise ValueError("APP_ENV must be either 'development' or 'production'.")
        return normalized

    @field_validator("app_api_key", "encryption_key", "tavily_api_key", "github_oauth_client_id", "github_oauth_client_secret", "github_oauth_redirect_uri", "google_oauth_client_id", "google_oauth_client_secret", "google_oauth_redirect_uri")
    @classmethod
    def empty_secrets_are_unset(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return value.strip()

    @field_validator("income_webhook_secret")
    @classmethod
    def validate_income_webhook_secret(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if len(cleaned) < 32:
            raise ValueError("INCOME_WEBHOOK_SECRET must contain at least 32 characters.")
        return cleaned

    @field_validator("income_webhook_secrets")
    @classmethod
    def validate_income_webhook_secrets(cls, value: dict[str, str]) -> dict[str, str]:
        if not isinstance(value, dict):
            raise ValueError("INCOME_WEBHOOK_SECRETS must be a JSON object keyed by provider slug.")
        validated: dict[str, str] = {}
        for provider, secret in value.items():
            provider_key = str(provider).strip()
            if not re.fullmatch(r"[a-z][a-z0-9_-]{1,49}", provider_key):
                raise ValueError("INCOME_WEBHOOK_SECRETS contains an invalid provider slug.")
            if not isinstance(secret, str) or len(secret.strip()) < 32:
                raise ValueError("Each INCOME_WEBHOOK_SECRETS value must contain at least 32 characters.")
            if provider_key in validated:
                raise ValueError("INCOME_WEBHOOK_SECRETS contains duplicate provider slugs.")
            validated[provider_key] = secret.strip()
        return validated

    def income_webhook_secret_for(self, provider: str) -> str | None:
        """Prefer an explicit per-provider secret; use the legacy shared secret only without a map."""
        if self.income_webhook_secrets:
            return self.income_webhook_secrets.get(provider)
        return self.income_webhook_secret

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]

    def validate_production(self) -> None:
        if self.encryption_key:
            try:
                Fernet(self.encryption_key.encode("utf-8"))
            except (TypeError, ValueError) as exc:
                raise RuntimeError(
                    "ENCRYPTION_KEY is invalid. Generate a key with Fernet.generate_key()."
                ) from exc

        if self.app_env == "production":
            if not self.app_api_key or len(self.app_api_key) < 32:
                raise RuntimeError("Production requires APP_API_KEY with at least 32 characters.")
            if not self.encryption_key:
                raise RuntimeError("Production requires ENCRYPTION_KEY. Generate one with Fernet.")
            oauth_values = (self.github_oauth_client_id, self.github_oauth_client_secret, self.github_oauth_redirect_uri)
            if any(oauth_values) and not all(oauth_values):
                raise RuntimeError("Configure GITHUB_OAUTH_CLIENT_ID, GITHUB_OAUTH_CLIENT_SECRET, and GITHUB_OAUTH_REDIRECT_URI together.")
            if all(oauth_values):
                callback = urlsplit(self.github_oauth_redirect_uri or "")
                app_url = urlsplit(self.public_app_url)
                if callback.scheme != "https" or not callback.hostname or callback.query or callback.fragment:
                    raise RuntimeError("The production GitHub OAuth callback must be an HTTPS URL without query strings or fragments.")
                if app_url.scheme != "https" or not app_url.hostname or app_url.query or app_url.fragment:
                    raise RuntimeError("PUBLIC_APP_URL must be an HTTPS origin in production.")
            google_oauth_values = (
                self.google_oauth_client_id,
                self.google_oauth_client_secret,
                self.google_oauth_redirect_uri,
            )
            if any(google_oauth_values) and not all(google_oauth_values):
                raise RuntimeError(
                    "Configure GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET, "
                    "and GOOGLE_OAUTH_REDIRECT_URI together."
                )
            if all(google_oauth_values):
                callback = urlsplit(self.google_oauth_redirect_uri or "")
                app_url = urlsplit(self.public_app_url)
                if callback.scheme != "https" or not callback.hostname or callback.query or callback.fragment:
                    raise RuntimeError(
                        "The production Google OAuth callback must be an HTTPS URL without query strings or fragments."
                    )
                if app_url.scheme != "https" or not app_url.hostname or app_url.query or app_url.fragment:
                    raise RuntimeError("PUBLIC_APP_URL must be an HTTPS origin in production.")
            if "*" in self.allowed_origins:
                raise RuntimeError("Production CORS_ORIGINS must list explicit origins, not '*'.")
            for origin in self.allowed_origins:
                parsed = urlsplit(origin)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                    raise RuntimeError(f"Invalid CORS origin: {origin}")

settings = Settings()
