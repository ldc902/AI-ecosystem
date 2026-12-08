from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    app_api_key: str | None = None
    encryption_key: str | None = None
    tavily_api_key: str | None = None
    database_url: str = "sqlite+aiosqlite:///./ecosystem.db"
    ollama_base_url: str = "http://localhost:11434"
    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    sandbox_enabled: bool = False
    sandbox_jobs_path: str = "/sandbox_jobs"
    sandbox_timeout_seconds: int = 35

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("app_env")
    @classmethod
    def normalize_environment(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"development", "production"}:
            raise ValueError("APP_ENV must be either 'development' or 'production'.")
        return normalized

    @field_validator("app_api_key", "encryption_key", "tavily_api_key")
    @classmethod
    def empty_secrets_are_unset(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return value.strip()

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
            if "*" in self.allowed_origins:
                raise RuntimeError("Production CORS_ORIGINS must list explicit origins, not '*'.")
            for origin in self.allowed_origins:
                parsed = urlsplit(origin)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                    raise RuntimeError(f"Invalid CORS origin: {origin}")

settings = Settings()
