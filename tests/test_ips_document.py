import copy

import pytest
from pydantic import ValidationError

from app import constants as K
from app.builders.ips import build_ips_document
from app.schemas import IPSRequest
from app.validation.validator import has_errors, validate_ips_document


def errors(issues):
    return [i for i in issues if i.severity in ("error", "fatal")]


def section(doc, code):
    comp = doc["entry"][0]["resource"]
    return next(s for s in comp["section"] if s["code"]["coding"][0]["code"] == code)


def test_full_document_is_valid(request_model):
    doc = build_ips_document(request_model)
    issues = validate_ips_document(doc)
    assert not errors(issues), issues
    assert not [i for i in issues if i.severity == "warning"], issues

    assert doc["type"] == "document"
    assert doc["meta"]["profile"] == [K.PROFILE_BUNDLE_IPS]
    comp = doc["entry"][0]["resource"]
    assert comp["resourceType"] == "Composition"
    assert comp["type"]["coding"][0]["code"] == "60591-5"
    codes = [s["code"]["coding"][0]["code"] for s in comp["section"]]
    assert codes == ["10160-0", "48765-2", "11450-4", "11369-6", "47519-4", "11348-0"]


def test_patient_identifiers_follow_lacpatient(request_model):
    doc = build_ips_document(request_model)
    patient = next(e["resource"] for e in doc["entry"] if e["resource"]["resourceType"] == "Patient")
    first = patient["identifier"][0]
    assert first["use"] == "official"
    assert first["type"]["coding"][0]["code"] == "PPN"
    assert first["system"] == "urn:oid:2.16.858"  # lac-pat-2
    assert patient["identifier"][1]["type"]["coding"][0]["code"] == "NI"


def test_minimal_request_gets_required_sections_with_empty_reason(payload):
    minimal = {k: payload[k] for k in ("patient", "custodian")}
    doc = build_ips_document(IPSRequest.model_validate(minimal))
    assert not has_errors(validate_ips_document(doc))
    comp = doc["entry"][0]["resource"]
    assert len(comp["section"]) == 3
    for s in comp["section"]:
        assert s["emptyReason"]["coding"][0]["code"] == "unavailable"
        assert "entry" not in s
    # author falls back to the custodian organization
    assert comp["author"][0]["reference"] == comp["custodian"]["reference"]


def test_no_known_flags_use_ips_absent_unknown_codes(payload):
    req = {k: payload[k] for k in ("patient", "custodian")}
    req.update(no_known_allergies=True, no_known_medications=True, no_known_problems=True)
    doc = build_ips_document(IPSRequest.model_validate(req))
    assert not has_errors(validate_ips_document(doc))
    sec = section(doc, "48765-2")
    target = next(e["resource"] for e in doc["entry"] if e["fullUrl"] == sec["entry"][0]["reference"])
    assert target["code"]["coding"][0] == {
        "system": K.CS_ABSENT_UNKNOWN, "code": "no-known-allergies", "display": "No known allergies"
    }


def test_no_known_flag_conflicts_with_items(payload):
    payload["no_known_allergies"] = True
    with pytest.raises(ValidationError):
        IPSRequest.model_validate(payload)


def test_passport_is_mandatory(payload):
    del payload["patient"]["passport"]
    with pytest.raises(ValidationError):
        IPSRequest.model_validate(payload)


def test_national_id_rejects_ppn(payload):
    payload["patient"]["national_ids"][0]["type"] = "PPN"
    with pytest.raises(ValidationError):
        IPSRequest.model_validate(payload)


def test_unknown_dates_use_data_absent_reason(payload):
    payload["procedures"][0].pop("performed")
    doc = build_ips_document(IPSRequest.model_validate(payload))
    proc = next(e["resource"] for e in doc["entry"] if e["resource"]["resourceType"] == "Procedure")
    assert proc["_performedDateTime"]["extension"][0]["valueCode"] == "unknown"
    assert not has_errors(validate_ips_document(doc))


# ---- validator catches violations ----------------------------------------------
@pytest.fixture
def doc(request_model):
    return build_ips_document(request_model)


def _patient(d):
    return next(e["resource"] for e in d["entry"] if e["resource"]["resourceType"] == "Patient")


def test_missing_required_section_detected(doc):
    comp = doc["entry"][0]["resource"]
    comp["section"] = [s for s in comp["section"] if s["code"]["coding"][0]["code"] != "48765-2"]
    msgs = [i.diagnostics for i in errors(validate_ips_document(doc))]
    assert any("48765-2" in m for m in msgs)


def test_lac_pat_2_detected(doc):
    _patient(doc)["identifier"][0]["system"] = "urn:oid.2.16.858"  # typo used in some IG examples
    msgs = [i.diagnostics for i in errors(validate_ips_document(doc))]
    assert any("lac-pat-2" in m for m in msgs)


def test_missing_passport_detected(doc):
    p = _patient(doc)
    p["identifier"] = [i for i in p["identifier"] if i["type"]["coding"][0]["code"] != "PPN"]
    msgs = [i.diagnostics for i in errors(validate_ips_document(doc))]
    assert any("international" in m for m in msgs)
    assert any("lac-pat-1" in m for m in msgs)


def test_composition_must_be_first(doc):
    doc["entry"].append(doc["entry"].pop(0))
    msgs = [i.diagnostics for i in errors(validate_ips_document(doc))]
    assert any("bdl-11" in m for m in msgs)


def test_second_composition_rejected(doc):
    extra = copy.deepcopy(doc["entry"][0])
    extra["fullUrl"] = "urn:uuid:00000000-0000-0000-0000-000000000001"
    doc["entry"].append(extra)
    msgs = [i.diagnostics for i in errors(validate_ips_document(doc))]
    assert any("bdl-ips-1" in m for m in msgs)


def test_dangling_reference_detected(doc):
    comp = doc["entry"][0]["resource"]
    comp["section"][0]["entry"][0]["reference"] = "urn:uuid:does-not-exist"
    assert has_errors(validate_ips_document(doc))


def test_wrong_resource_in_section_detected(doc):
    comp = doc["entry"][0]["resource"]
    meds = comp["section"][0]
    allergies = comp["section"][1]
    meds["entry"].append(allergies["entry"][0])
    msgs = [i.diagnostics for i in errors(validate_ips_document(doc))]
    assert any("cannot contain AllergyIntolerance" in m for m in msgs)


def test_organization_country_required(doc):
    org = next(e["resource"] for e in doc["entry"] if e["resource"]["resourceType"] == "Organization")
    org["address"][0]["country"] = "Uruguay"
    msgs = [i.diagnostics for i in errors(validate_ips_document(doc))]
    assert any("ISO 3166" in m for m in msgs)


def test_section_with_entries_and_empty_reason(doc):
    s = doc["entry"][0]["resource"]["section"][0]
    s["emptyReason"] = {"coding": [{"system": K.CS_LIST_EMPTY_REASON, "code": "unavailable"}]}
    msgs = [i.diagnostics for i in errors(validate_ips_document(doc))]
    assert any("cmp-1" in m for m in msgs)
