from __future__ import annotations

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="IPS_", env_file=".env", extra="ignore")

    # FHIR server (empty = built-in in-memory server). e.g. http://hapi:8080/fhir
    fhir_server_url: str | None = None
    fhir_server_timeout: float = 30.0
    fhir_server_token: str | None = None  # optional Bearer token

    # MHD Document Source identity (List extension ihe-sourceId)
    source_id: str = "urn:oid:1.2.3.4"
    # DocumentReference.content.format (IHE formatcode). The RACSEL examples use this value.
    format_code: str = "urn:ihe:iti:xds-sd:text:2008"
    format_display: str | None = None

    @field_validator("fhir_server_url", "fhir_server_token", mode="before")
    @classmethod
    def _empty_is_none(cls, v: str | None) -> str | None:
        return v or None


@lru_cache
def get_settings() -> Settings:
    return Settings()
