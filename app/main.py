"""HTTP API for the RACSEL IPS-LAC system.

Endpoints
---------
POST /ips/$generate                 IPSRequest  -> LACBundleIPS (document)
POST /ips/$validate                 Bundle       -> OperationOutcome (document or ITI-65 transaction)
POST /mhd/$build-iti65              IPSRequest | document Bundle -> LACBundleTransactionMHD
POST /mhd/iti-65                    IPSRequest | document | transaction -> transaction-response
GET  /mhd/DocumentReference         ITI-67 Find Document References (patient.identifier=system|value)
GET  /mhd/{type}/{id}               ITI-68 Retrieve Document (Bundle) / read
GET  /ips?patient.identifier=..     Latest IPS for a patient (ITI-67 + ITI-68)
"""

from __future__ import annotations

from typing import Any

from fastapi import Body, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .config import get_settings
from .fhir.gateway import FhirServerError
from .schemas import IPSRequest
from .service import IPSService, ValidationFailed
from .validation.validator import has_errors, operation_outcome, validate_any

FHIR_JSON = "application/fhir+json"

app = FastAPI(
    title="IPS-LAC (RACSEL) Patient Summary Service",
    version="0.1.0",
    description="Genera, valida y publica Resúmenes de Paciente conforme a la guía RACSEL https://ig.racsel.org/",
)


def get_service() -> IPSService:
    if not hasattr(app.state, "service"):
        app.state.service = IPSService.from_settings(get_settings())
    return app.state.service


def fhir(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=FHIR_JSON)


def _outcome(msg: str, code: str = "invalid") -> dict:
    return {"resourceType": "OperationOutcome", "issue": [{"severity": "error", "code": code, "diagnostics": msg}]}


@app.exception_handler(ValidationFailed)
async def _validation_failed(_: Request, exc: ValidationFailed) -> JSONResponse:
    return fhir(exc.outcome, 422)


@app.exception_handler(FhirServerError)
async def _fhir_error(_: Request, exc: FhirServerError) -> JSONResponse:
    return fhir(exc.outcome, 502 if exc.status_code >= 500 else exc.status_code)


@app.exception_handler(RequestValidationError)
async def _request_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    issues = [
        {
            "severity": "error",
            "code": "invalid",
            "diagnostics": e["msg"],
            "expression": [".".join(str(p) for p in e["loc"] if p != "body")],
        }
        for e in exc.errors()
    ]
    return fhir({"resourceType": "OperationOutcome", "issue": issues}, 422)


def _parse_input(payload: dict[str, Any]) -> tuple[str, dict]:
    """Classify a body as IPSRequest, document Bundle or transaction Bundle."""
    if payload.get("resourceType") == "Bundle":
        return ("transaction" if payload.get("type") == "transaction" else "document"), payload
    return "request", payload


def _as_request(payload: dict) -> IPSRequest:
    try:
        return IPSRequest.model_validate(payload)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc


# --------------------------------------------------------------------------
@app.get("/health")
def health() -> dict:
    s = get_settings()
    return {"status": "ok", "fhir_server": s.fhir_server_url or "in-memory"}


@app.post("/ips/$generate", tags=["IPS"], summary="Generar documento IPS (LACBundleIPS)")
def generate(req: IPSRequest) -> JSONResponse:
    return fhir(get_service().generate(req))


@app.post("/ips/$validate", tags=["IPS"], summary="Validar Bundle IPS o transacción ITI-65")
def validate(bundle: dict[str, Any] = Body(...)) -> JSONResponse:
    issues = validate_any(bundle)
    return fhir(operation_outcome(issues), 422 if has_errors(issues) else 200)


@app.post("/mhd/$build-iti65", tags=["MHD"], summary="Construir transacción ITI-65 sin enviarla")
def build_iti65(payload: dict[str, Any] = Body(...)) -> JSONResponse:
    svc = get_service()
    kind, body = _parse_input(payload)
    if kind == "transaction":
        return fhir(_outcome("Body is already a transaction"), 400)
    document = svc.generate(_as_request(body)) if kind == "request" else body
    return fhir(svc.build_transaction(document))


@app.post("/mhd/iti-65", tags=["MHD"], summary="ITI-65 Provide Document Bundle (publicar IPS)")
def iti65(payload: dict[str, Any] = Body(...)) -> JSONResponse:
    svc = get_service()
    kind, body = _parse_input(payload)
    if kind == "request":
        tx = svc.build_transaction(svc.generate(_as_request(body)))
    elif kind == "document":
        tx = svc.build_transaction(body)
    else:
        tx = body
    return fhir(svc.submit_transaction(tx))


@app.get("/mhd/DocumentReference", tags=["MHD"], summary="ITI-67 Find Document References")
def iti67(
    patient_identifier: str = Query(..., alias="patient.identifier", description="system|value"),
    status: str | None = Query("current"),
) -> JSONResponse:
    return fhir(get_service().find_document_references(patient_identifier, status))


@app.get("/mhd/{resource_type}/{rid}", tags=["MHD"], summary="ITI-68 Retrieve Document / read")
def iti68(resource_type: str, rid: str) -> JSONResponse:
    if resource_type not in ("Bundle", "DocumentReference", "List", "Patient"):
        return fhir(_outcome(f"Unsupported resource type {resource_type}", "not-supported"), 400)
    res = get_service().gateway.read(resource_type, rid)
    return fhir(res) if res else fhir(_outcome(f"{resource_type}/{rid} not found", "not-found"), 404)


@app.get("/ips", tags=["IPS"], summary="Último IPS de un paciente")
def latest_ips(patient_identifier: str = Query(..., alias="patient.identifier", description="system|value")) -> JSONResponse:
    doc = get_service().latest_ips(patient_identifier)
    return fhir(doc) if doc else fhir(_outcome("No IPS found for patient", "not-found"), 404)
