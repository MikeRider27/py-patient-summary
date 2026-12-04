"""Use cases: generate / validate / publish (ITI-65) / retrieve (ITI-67 + ITI-68) IPS documents."""

from __future__ import annotations

from dataclasses import dataclass

from .builders.ips import build_ips_document
from .builders.mhd import build_iti65
from .config import Settings
from .fhir.gateway import FhirGateway, FhirServerError, HttpFhirGateway, InMemoryFhirGateway
from .schemas import IPSRequest
from .validation.validator import Issue, has_errors, operation_outcome, validate_iti65, validate_ips_document


class ValidationFailed(Exception):
    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("validation failed")
        self.outcome = operation_outcome(issues)


@dataclass
class IPSService:
    settings: Settings
    gateway: FhirGateway

    @classmethod
    def from_settings(cls, settings: Settings) -> "IPSService":
        if settings.fhir_server_url:
            headers = {"Authorization": f"Bearer {settings.fhir_server_token}"} if settings.fhir_server_token else None
            gateway: FhirGateway = HttpFhirGateway(settings.fhir_server_url, settings.fhir_server_timeout, headers)
        else:
            gateway = InMemoryFhirGateway()
        return cls(settings, gateway)

    # -- build -----------------------------------------------------------------
    def generate(self, req: IPSRequest) -> dict:
        doc = build_ips_document(req)
        issues = validate_ips_document(doc)
        if has_errors(issues):
            raise ValidationFailed(issues)
        return doc

    def build_transaction(self, document: dict) -> dict:
        issues = validate_ips_document(document)
        if has_errors(issues):
            raise ValidationFailed(issues)
        tx = build_iti65(
            document,
            source_id=self.settings.source_id,
            format_code=self.settings.format_code,
            format_display=self.settings.format_display,
        )
        issues = validate_iti65(tx)
        if has_errors(issues):
            raise ValidationFailed(issues)
        return tx

    # -- ITI-65 ------------------------------------------------------------------
    def submit_transaction(self, tx: dict) -> dict:
        issues = validate_iti65(tx)
        if has_errors(issues):
            raise ValidationFailed(issues)
        return self.gateway.transaction(tx)

    def publish(self, req: IPSRequest) -> tuple[dict, dict]:
        tx = self.build_transaction(self.generate(req))
        return tx, self.gateway.transaction(tx)

    # -- ITI-67 / ITI-68 ---------------------------------------------------------
    def find_document_references(self, patient_identifier: str, status: str | None = "current") -> dict:
        params = {"patient.identifier": patient_identifier, "_sort": "-date"}
        if status:
            params["status"] = status
        return self.gateway.search("DocumentReference", params)

    def latest_ips(self, patient_identifier: str) -> dict | None:
        found = self.find_document_references(patient_identifier)
        for entry in found.get("entry", []):
            docref = entry["resource"]
            for content in docref.get("content", []):
                url = content.get("attachment", {}).get("url")
                if url:
                    doc = self.gateway.read_url(url)
                    if doc:
                        return doc
        return None


__all__ = ["IPSService", "ValidationFailed", "FhirServerError"]
