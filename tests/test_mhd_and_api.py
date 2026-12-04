import pytest
from fastapi.testclient import TestClient

from app import constants as K
from app.builders.ips import build_ips_document
from app.config import Settings
from app.main import app
from app.service import IPSService
from app.fhir.gateway import InMemoryFhirGateway
from app.validation.validator import has_errors, validate_iti65

PASSPORT = "urn:oid:2.16.858|C1234567"


@pytest.fixture
def service() -> IPSService:
    return IPSService(Settings(), InMemoryFhirGateway())


@pytest.fixture
def client(service):
    app.state.service = service
    yield TestClient(app)
    del app.state.service


def test_iti65_transaction_structure(service, request_model):
    tx = service.build_transaction(build_ips_document(request_model))
    assert not has_errors(validate_iti65(tx))
    assert tx["type"] == "transaction"
    assert tx["meta"]["profile"] == [K.PROFILE_BUNDLE_MHD]
    kinds = [e["resource"]["resourceType"] for e in tx["entry"]]
    assert kinds == ["List", "DocumentReference", "Bundle", "Patient"]

    lst, docref, document, patient = (e for e in tx["entry"])
    assert lst["resource"]["code"]["coding"][0]["code"] == "submissionset"
    assert lst["resource"]["entry"][0]["item"]["reference"] == docref["fullUrl"]
    assert docref["resource"]["content"][0]["attachment"]["url"] == document["fullUrl"]
    assert docref["resource"]["subject"]["reference"] == patient["fullUrl"]
    assert docref["resource"]["masterIdentifier"]["value"].startswith("urn:oid:2.25.")
    assert patient["request"]["ifNoneExist"] == f"identifier={PASSPORT}"


def test_iti65_rejects_foreign_resources(service, request_model):
    tx = service.build_transaction(build_ips_document(request_model))
    tx["entry"].append({"fullUrl": "urn:uuid:x", "resource": {"resourceType": "Observation"},
                        "request": {"method": "POST", "url": "Observation"}})
    assert any("closed slicing" in i.diagnostics for i in validate_iti65(tx))


def test_api_generate_and_validate(client, payload):
    r = client.post("/ips/$generate", json=payload)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/fhir+json")
    doc = r.json()
    v = client.post("/ips/$validate", json=doc)
    assert v.status_code == 200, v.text
    assert v.json()["issue"][0]["severity"] == "information"


def test_api_validate_reports_errors(client, payload):
    doc = client.post("/ips/$generate", json=payload).json()
    doc["type"] = "collection"
    v = client.post("/ips/$validate", json=doc)
    assert v.status_code == 422
    assert v.json()["resourceType"] == "OperationOutcome"


def test_api_bad_request_returns_operation_outcome(client, payload):
    payload["patient"]["birth_date"] = "not-a-date"
    r = client.post("/ips/$generate", json=payload)
    assert r.status_code == 422
    assert r.json()["resourceType"] == "OperationOutcome"


def test_publish_then_find_and_retrieve(client, payload):
    r = client.post("/mhd/iti-65", json=payload)
    assert r.status_code == 200, r.text
    statuses = [e["response"]["status"] for e in r.json()["entry"]]
    assert statuses == ["201 Created"] * 4

    # second publication reuses the patient (conditional create)
    r2 = client.post("/mhd/iti-65", json=payload)
    assert r2.json()["entry"][3]["response"]["status"] == "200 OK"

    found = client.get("/mhd/DocumentReference", params={"patient.identifier": PASSPORT}).json()
    assert found["total"] == 2
    docref = found["entry"][0]["resource"]
    url = docref["content"][0]["attachment"]["url"]
    assert url.startswith("Bundle/")

    doc = client.get(f"/mhd/{url}").json()
    assert doc["type"] == "document"

    latest = client.get("/ips", params={"patient.identifier": PASSPORT})
    assert latest.status_code == 200
    assert latest.json()["entry"][0]["resource"]["resourceType"] == "Composition"


def test_latest_ips_not_found(client):
    r = client.get("/ips", params={"patient.identifier": "urn:oid:2.16.858|nope"})
    assert r.status_code == 404


def test_build_iti65_endpoint_from_document(client, payload):
    doc = client.post("/ips/$generate", json=payload).json()
    r = client.post("/mhd/$build-iti65", json=doc)
    assert r.status_code == 200
    assert r.json()["type"] == "transaction"
