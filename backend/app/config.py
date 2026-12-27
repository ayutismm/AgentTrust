"""Application configuration, shared fixture loading, and safe redaction helpers."""

from __future__ import annotations

import json
import os
import re
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
SHARED_FIXTURES_DIR = PROJECT_ROOT / "shared" / "fixtures"


def default_key_dir() -> Path:
    """Resolve a restricted user-local directory outside the repository."""
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return base / "AgentTrust" / "keys"
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / "agenttrust" / "keys"


class Settings(BaseSettings):
    """Runtime settings loaded from backend/.env and environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_mode: Literal["mock", "live"] = "mock"
    database_url: str = "sqlite:///./var/agenttrust.db"
    agent_key_dir: str = ""
    llm_provider: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    llm_timeout_seconds: int = Field(default=20, ge=1, le=120)
    max_model_calls: int = Field(default=6, ge=1, le=20)
    allowed_origins: str = "http://127.0.0.1:8000,http://localhost:5173,http://127.0.0.1:5173"
    enable_lab: bool = True
    log_level: str = "INFO"
    mock_delay_ms: int = Field(default=0, ge=0, le=30000)
    operator_access_code: str = ""
    session_ttl_seconds: int = Field(default=14400, ge=60, le=86400)
    max_request_bytes: int = Field(default=262144, ge=4096, le=2097152)

    @field_validator("allowed_origins")
    @classmethod
    def validate_origins(cls, value: str) -> str:
        origins = [item.strip().rstrip("/") for item in value.split(",") if item.strip()]
        if not origins:
            raise ValueError("ALLOWED_ORIGINS must contain at least one explicit local origin.")
        for origin in origins:
            if "*" in origin:
                raise ValueError("Wildcard origins are forbidden in ALLOWED_ORIGINS.")
            if not (origin.startswith("http://") or origin.startswith("https://")):
                raise ValueError(f"Invalid origin scheme: {origin}")
        return ",".join(origins)

    @property
    def allowed_origins_list(self) -> list[str]:
        return [item.strip().rstrip("/") for item in self.allowed_origins.split(",") if item.strip()]

    @property
    def resolved_key_dir(self) -> Path:
        if self.agent_key_dir.strip():
            return Path(self.agent_key_dir).expanduser().resolve()
        return default_key_dir().resolve()

    @property
    def resolved_database_url(self) -> str:
        if self.database_url.startswith("sqlite:///./"):
            rel = self.database_url[len("sqlite:///./") :]
            target = (BACKEND_DIR / rel).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{target.as_posix()}"
        if self.database_url.startswith("sqlite:///") and not self.database_url.startswith("sqlite:///:memory:"):
            path_str = self.database_url[len("sqlite:///") :]
            target = Path(path_str)
            if not target.is_absolute():
                target = (BACKEND_DIR / target).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{target.as_posix()}"
        return self.database_url

    @property
    def live_available(self) -> bool:
        return bool(self.llm_provider.strip() and self.llm_model.strip() and self.llm_api_key.strip())

    def resolve_operator_code(self) -> str:
        if self.operator_access_code.strip():
            return self.operator_access_code.strip()
        return secrets.token_urlsafe(12)

    def secret_sentinels(self, extra: list[str] | None = None) -> list[str]:
        values: list[str] = []
        if self.llm_api_key and len(self.llm_api_key) >= 4:
            values.append(self.llm_api_key)
        if self.operator_access_code and len(self.operator_access_code) >= 4:
            values.append(self.operator_access_code)
        if extra:
            for item in extra:
                if item and len(item) >= 4:
                    values.append(item)
        return values


_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL,
)
_SENSITIVE_KEYS = {
    "private_key",
    "secret",
    "password",
    "api_key",
    "llm_api_key",
    "authorization",
    "cookie",
    "set-cookie",
    "csrf_token",
    "session_token",
    "operator_access_code",
    "access_code",
    "token",
}


def redact_text(text: str, secrets_to_mask: list[str] | None = None) -> str:
    """Strip private keys and known secret values from arbitrary text."""
    cleaned = _PRIVATE_KEY_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    if secrets_to_mask:
        for secret in secrets_to_mask:
            if secret and len(secret) >= 4 and secret in cleaned:
                cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned


def redact_obj(obj: Any, secrets_to_mask: list[str] | None = None) -> Any:
    """Recursively redact sensitive dictionary keys and secret substrings."""
    if isinstance(obj, str):
        return redact_text(obj, secrets_to_mask)
    if isinstance(obj, dict):
        result: dict[str, Any] = {}
        for k, v in obj.items():
            if isinstance(k, str) and k.lower() in _SENSITIVE_KEYS:
                result[k] = "[REDACTED]"
            else:
                result[k] = redact_obj(v, secrets_to_mask)
        return result
    if isinstance(obj, list):
        return [redact_obj(item, secrets_to_mask) for item in obj]
    return obj


@lru_cache(maxsize=1)
def load_contracts() -> dict[str, Any]:
    path = SHARED_FIXTURES_DIR / "contracts.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_datasets() -> dict[str, Any]:
    path = SHARED_FIXTURES_DIR / "datasets.json"
    return json.loads(path.read_text(encoding="utf-8"))


def get_dataset(dataset_id: str) -> dict[str, Any] | None:
    datasets = load_datasets()["datasets"]
    return datasets.get(dataset_id)


def get_role_template(role: str) -> dict[str, Any] | None:
    templates = load_contracts()["role_templates"]
    return templates.get(role)


def get_policy_version() -> str:
    return str(load_contracts()["policy_version"])
