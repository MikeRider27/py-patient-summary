"""Builders for the individual FHIR R4 resources of the IPS-LAC document."""

from __future__ import annotations

from typing import Any

from .. import constants as K
from ..schemas import (
    AddressIn,
    AllergyIn,
    ConceptIn,
    ConditionIn,
    ContactIn,
    IdentifierIn,
    ImmunizationIn,
    MedicationIn,
    OrganizationIn,
    PatientIn,
    PractitionerIn,
    ProcedureIn,
)


def _prune(obj: Any) -> Any:
    """Drop None / empty values recursively (FHIR forbids empty elements)."""
    if isinstance(obj, dict):
        out = {k: _prune(v) for k, v in obj.items()}
        return {k: v for k, v in out.items() if v not in (None, "", [], {})}
    if isinstance(obj, list):
        out = [_prune(v) for v in obj]
        return [v for v in out if v not in (None, "", [], {})]
    return obj


def cc(concept: ConceptIn | None) -> dict | None:
    if concept is None:
        return None
    return _prune(
        {
            "coding": [{"system": c.system, "code": c.code, "display": c.display} for c in concept.coding],
            "text": concept.text,
        }
    )


def code1(system: str, code: str, display: str | None = None) -> dict:
    return _prune({"coding": [{"system": system, "code": code, "display": display}]})


def ref(full_url: str, display: str | None = None) -> dict:
    return _prune({"reference": full_url, "display": display})


def data_absent(code: str = "unknown") -> dict:
    return {"extension": [{"url": K.EXT_DATA_ABSENT_REASON, "valueCode": code}]}


def _telecom(contact: ContactIn | None, use: str | None = None) -> list[dict]:
    if not contact:
        return []
    out = []
    if contact.phone:
        out.append({"system": "phone", "value": contact.phone, "use": use})
    if contact.email:
        out.append({"system": "email", "value": contact.email, "use": use})
    return out


def _address(a: AddressIn) -> dict:
    return {
        "use": a.use,
        "text": a.text,
        "line": a.line,
        "city": a.city,
        "district": a.district,
        "state": a.state,
        "postalCode": a.postal_code,
        "country": a.country,
    }


def _identifier(i: IdentifierIn) -> dict:
    return {"system": i.system, "value": i.value}


def _with_dt(resource: dict, element: str, value: str | None, *, period_end: str | None = None) -> None:
    """Set <element>DateTime (or Period); if unknown use data-absent-reason (IPS pattern)."""
    if value and period_end:
        resource[f"{element}Period"] = {"start": value, "end": period_end}
    elif value:
        resource[f"{element}DateTime"] = value
    else:
        resource[f"_{element}DateTime"] = data_absent("unknown")


# --------------------------------------------------------------------------
# Actors
# --------------------------------------------------------------------------
def patient(p: PatientIn, rid: str) -> dict:
    identifiers = [
        {  # identifier:international — must be the first "official" one (lac-pat-2)
            "use": "official",
            "type": code1(K.V2_0203, "PPN", K.IDENTIFIER_TYPE_DISPLAY["PPN"]),
            "system": p.passport.system,
            "value": p.passport.value,
        }
    ]
    for n in p.national_ids:  # identifier:national
        identifiers.append(
            {
                "use": n.use,
                "type": code1(K.V2_0203, n.type, K.IDENTIFIER_TYPE_DISPLAY.get(n.type)),
                "system": n.system,
                "value": n.value,
            }
        )
    text = p.name_text or " ".join([*p.given, p.family or ""]).strip()
    return _prune(
        {
            "resourceType": "Patient",
            "id": rid,
            "meta": {"profile": [K.PROFILE_PATIENT]},
            "identifier": identifiers,
            "active": True,
            "name": [{"use": "official", "text": text, "family": p.family, "given": p.given}],
            "telecom": _telecom(p.contact),
            "gender": p.gender,
            "birthDate": p.birth_date.isoformat(),
            "address": [_address(a) for a in p.addresses],
            "communication": [{"language": code1("urn:ietf:bcp:47", p.language)}] if p.language else [],
        }
    )


def organization(o: OrganizationIn, rid: str) -> dict:
    return _prune(
        {
            "resourceType": "Organization",
            "id": rid,
            "meta": {"profile": [K.PROFILE_ORGANIZATION]},
            "identifier": [_identifier(i) for i in o.identifiers],
            "active": True,
            "type": [cc(o.type)] if o.type else [],
            "name": o.name,
            "telecom": _telecom(o.contact, "work"),
            "address": [_address(o.address)],
        }
    )


def practitioner(pr: PractitionerIn, rid: str) -> dict:
    return _prune(
        {
            "resourceType": "Practitioner",
            "id": rid,
            "meta": {"profile": [K.IPS_PROFILES["Practitioner"]]},
            "identifier": [_identifier(i) for i in pr.identifiers],
            "name": [{"family": pr.family, "given": pr.given}],
            "telecom": _telecom(pr.contact, "work"),
            "qualification": [{"code": cc(pr.qualification)}] if pr.qualification else [],
        }
    )


# --------------------------------------------------------------------------
# Clinical
# --------------------------------------------------------------------------
def condition(c: ConditionIn, rid: str, patient_url: str, *, category: str = "problem-list-item") -> dict:
    r: dict[str, Any] = {
        "resourceType": "Condition",
        "id": rid,
        "meta": {"profile": [K.IPS_PROFILES["Condition"]]},
        "clinicalStatus": code1(K.CS_CONDITION_CLINICAL, c.clinical_status),
        "verificationStatus": code1(K.CS_CONDITION_VER, c.verification_status) if c.verification_status else None,
        "category": [code1("http://terminology.hl7.org/CodeSystem/condition-category", category)],
        "severity": cc(c.severity),
        "code": cc(c.code),
        "subject": ref(patient_url),
        "onsetDateTime": c.onset,
        "abatementDateTime": c.abatement,
        "recordedDate": c.recorded_date,
        "note": [{"text": c.note}] if c.note else [],
    }
    return _prune(r)


def no_known_condition(rid: str, patient_url: str) -> dict:
    return {
        "resourceType": "Condition",
        "id": rid,
        "meta": {"profile": [K.IPS_PROFILES["Condition"]]},
        "code": code1(K.CS_ABSENT_UNKNOWN, "no-known-problems", "No known problems"),
        "subject": ref(patient_url),
    }


def allergy(a: AllergyIn, rid: str, patient_url: str) -> dict:
    return _prune(
        {
            "resourceType": "AllergyIntolerance",
            "id": rid,
            "meta": {"profile": [K.IPS_PROFILES["AllergyIntolerance"]]},
            "clinicalStatus": code1(K.CS_ALLERGY_CLINICAL, a.clinical_status),
            "verificationStatus": code1(K.CS_ALLERGY_VER, a.verification_status) if a.verification_status else None,
            "type": a.type,
            "category": a.category,
            "criticality": a.criticality,
            "code": cc(a.code),
            "patient": ref(patient_url),
            "onsetDateTime": a.onset,
            "note": [{"text": a.note}] if a.note else [],
            "reaction": [
                {
                    "manifestation": [cc(m) for m in rx.manifestations],
                    "severity": rx.severity,
                    "description": rx.description,
                }
                for rx in a.reactions
            ],
        }
    )


def no_known_allergy(rid: str, patient_url: str) -> dict:
    return {
        "resourceType": "AllergyIntolerance",
        "id": rid,
        "meta": {"profile": [K.IPS_PROFILES["AllergyIntolerance"]]},
        "clinicalStatus": code1(K.CS_ALLERGY_CLINICAL, "active"),
        "code": code1(K.CS_ABSENT_UNKNOWN, "no-known-allergies", "No known allergies"),
        "patient": ref(patient_url),
    }


def medication_statement(m: MedicationIn, rid: str, patient_url: str) -> dict:
    dosage: dict[str, Any] = {"text": m.dosage_text, "route": cc(m.route)}
    if m.dose_value is not None:
        q: dict[str, Any] = {"value": m.dose_value, "unit": m.dose_unit}
        if m.dose_unit:
            q.update(system=K.UCUM, code=m.dose_unit)
        dosage["doseAndRate"] = [{"doseQuantity": q}]
    r: dict[str, Any] = {
        "resourceType": "MedicationStatement",
        "id": rid,
        "meta": {"profile": [K.IPS_PROFILES["MedicationStatement"]]},
        "status": m.status,
        "medicationCodeableConcept": cc(m.medication),
        "subject": ref(patient_url),
        "dosage": [dosage],
        "note": [{"text": m.note}] if m.note else [],
    }
    if m.effective_start and m.effective_end:
        r["effectivePeriod"] = {"start": m.effective_start, "end": m.effective_end}
    elif m.effective_start:
        r["effectivePeriod"] = {"start": m.effective_start}
    else:
        r["_effectiveDateTime"] = data_absent("unknown")
    return _prune(r)


def no_known_medication(rid: str, patient_url: str) -> dict:
    return {
        "resourceType": "MedicationStatement",
        "id": rid,
        "meta": {"profile": [K.IPS_PROFILES["MedicationStatement"]]},
        "status": "active",
        "medicationCodeableConcept": code1(K.CS_ABSENT_UNKNOWN, "no-known-medications", "No known medications"),
        "subject": ref(patient_url),
        "_effectiveDateTime": data_absent("not-applicable"),
    }


def immunization(i: ImmunizationIn, rid: str, patient_url: str) -> dict:
    r: dict[str, Any] = {
        "resourceType": "Immunization",
        "id": rid,
        "meta": {"profile": [K.IPS_PROFILES["Immunization"]]},
        "status": i.status,
        "vaccineCode": cc(i.vaccine),
        "patient": ref(patient_url),
        "lotNumber": i.lot_number,
        "note": [{"text": i.note}] if i.note else [],
    }
    _with_dt(r, "occurrence", i.occurrence)
    if i.dose_number is not None:
        r["protocolApplied"] = [
            {
                "series": i.series,
                "targetDisease": [cc(t) for t in i.target_diseases],
                "doseNumberPositiveInt": i.dose_number,
            }
        ]
    return _prune(r)


def procedure(p: ProcedureIn, rid: str, patient_url: str) -> dict:
    r: dict[str, Any] = {
        "resourceType": "Procedure",
        "id": rid,
        "meta": {"profile": [K.IPS_PROFILES["Procedure"]]},
        "status": p.status,
        "code": cc(p.code),
        "subject": ref(patient_url),
        "note": [{"text": p.note}] if p.note else [],
    }
    _with_dt(r, "performed", p.performed)
    return _prune(r)
