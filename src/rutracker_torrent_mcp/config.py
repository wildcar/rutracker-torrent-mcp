"""Runtime configuration."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    rutracker_login: str | None = None
    rutracker_password: str | None = None
    rutracker_cookies_path: Path = Field(Path(".cache/cookies.json"))
    rutracker_proxy_url: str | None = None
    rutracker_base_url: str = "https://rutracker.org"
    rutracker_backend: Literal["curl", "playwright", "firefox"] = "curl"
    rutracker_peer_metadata: bool = False
    rutracker_index_urls: list[str] = Field(default_factory=list, max_length=4)
    # Asked only when the indexes above find nothing, one spaced request at a time.
    rutracker_fallback_index_url: str | None = None

    @field_validator("rutracker_fallback_index_url")
    @classmethod
    def fallback_index_url(cls, value: str | None) -> str | None:
        return cls.index_urls([value])[0] if value else None

    @field_validator("rutracker_index_urls")
    @classmethod
    def index_urls(cls, value: list[str]) -> list[str]:
        for base in value:
            url = HttpUrl(base)
            if url.scheme != "https" or url.username or url.password or url.query or url.fragment:
                raise ValueError("Expected HTTPS index base URL without credentials or query")
        return [base.rstrip("/") for base in value]

    rutracker_shared_search_path: Path | None = None
    rutracker_firefox_profile: Path = Path(".cache/firefox-profile")
    rutracker_browser_cdp_url: str = "http://127.0.0.1:9222"
    rutracker_browser_connect_timeout_seconds: float = 10.0
    rutracker_browser_connect_attempts: int = 3
    rutracker_browser_connect_backoff_seconds: float = 2.0
    # Set the profile to let the MCP launch Chromium itself and stop it when idle;
    # leave it unset to only attach to an externally managed browser over CDP.
    rutracker_browser_profile: Path | None = None
    rutracker_browser_executable_path: str | None = None
    rutracker_browser_proxy_url: str | None = None
    rutracker_browser_idle_timeout_seconds: float = 300.0
    rutracker_browser_manual_login_grace_seconds: float = 1800.0

    mcp_auth_token: str | None = None
    cache_path: Path = Field(Path(".cache/rutracker.sqlite"))
    cache_ttl_search_seconds: int = 3600
    cache_ttl_torrent_seconds: int = 86_400


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
