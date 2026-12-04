"""IHE MHD ITI-65 "Provide Document Bundle" (LACBundleTransactionMHD).

Transaction contents (closed slicing of the RACSEL profile):
  * entry:SubmissionSet  – LACList            (POST List)
  * entry:DocumentRefs   – LACDocReference    (POST DocumentReference)
  * entry:FhirDocuments  – LACBundleIPS       (POST Bundle)
  * entry:Patient        – LACPatient         (conditional create)
"""

from __future__ import annotations

import copy
import uuid

from .. import constants as K
from .ips import new_id, now_iso, urn


def uuid_oid() -> str:
    """Globally unique OID from a UUID (ITU-T X.667: 2.25.<uuid as integer>)."""
    return f"urn:oid:2.25.{uuid.uuid4().int}"


def _first(bundle: dict, rtype: str) -> tuple[str, dict] | tuple[None, None]:
    for e in bundle.get("entry", []):
        if e.get("resource", {}).get("resourceType") == rtype:
            return e.get("fullUrl"), e["resource"]
    return None, None


def _resolve(bundle: dict, reference: str | None) -> dict | None:
    for e in bundle.get("entry", []):
        if reference and e.get("fullUrl") == reference:
            return e.get("resource")
    return None


def _logical_ref(resource: dict | None) -> dict | None:
    """Reference by identifier/display, for resources not carried in the transaction."""
    if not resource:
        return None
    out: dict = {}
    if resource.get("identifier"):
        ident = resource["identifier"][0]
        out["identifier"] = {k: ident[k] for k in ("system", "value") if k in ident}
    name = resource.get("name")
    if isinstance(name, str):
        out["display"] = name
    elif isinstance(name, list) and name:
        n = name[0]
        out["display"] = n.get("text") or " ".join([*n.get("given", []), n.get("family", "")]).strip()
    return out or None


def build_iti65(ips_document: dict, *, source_id: str, format_code: str, format_display: str | None = None) -> dict:
    """Wrap an IPS document Bundle into an ITI-65 transaction."""
    _, composition = _first(ips_document, "Composition")
    _, doc_patient = _first(ips_document, "Patient")
    if composition is None or doc_patient is None:
        raise ValueError("IPS document must contain a Composition and a Patient")

    timestamp = now_iso()
    patient_url = urn(new_id())
    docref_id, list_id = new_id(), new_id()
    docref_url, list_url = urn(docref_id), urn(list_id)
    document_url = urn(ips_document.get("id") or new_id())

    # --- Patient (conditional create on the passport identifier) ------------
    tx_patient = copy.deepcopy(doc_patient)
    tx_patient.pop("id", None)
    tx_patient["meta"] = {"profile": [K.PROFILE_PATIENT]}
    official = next(i for i in tx_patient["identifier"] if i.get("use") == "official")
    patient_entry = {
        "fullUrl": patient_url,
        "resource": tx_patient,
        "request": {
            "method": "POST",
            "url": "Patient",
            "ifNoneExist": f"identifier={official['system']}|{official['value']}",
        },
    }

    custodian = _logical_ref(_resolve(ips_document, composition.get("custodian", {}).get("reference")))
    patient_name = _logical_ref(doc_patient) or {}

    # --- DocumentReference ---------------------------------------------------
    docref: dict = {
        "resourceType": "DocumentReference",
        "meta": {"profile": [K.PROFILE_DOCREF, K.PROFILE_MHD_MIN_DOCREF]},
        "masterIdentifier": {"system": K.RFC3986, "value": uuid_oid()},
        "identifier": [{"use": "official", "system": K.RFC3986, "value": docref_url}],
        "status": "current",
        "type": copy.deepcopy(composition["type"]),
        "subject": {"reference": patient_url},
        "date": timestamp,
        "description": composition.get("title"),
        "securityLabel": [
            {"coding": [{"system": K.V3_CONFIDENTIALITY, "code": composition.get("confidentiality", "N")}]}
        ],
        "content": [
            {
                "attachment": {
                    "contentType": "application/fhir+json",
                    "language": ips_document.get("language") or composition.get("language"),
                    "url": document_url,
                    "title": f"{composition.get('title', 'IPS')} - {patient_name.get('display', '')}".strip(" -"),
                    "creation": composition.get("date"),
                },
                "format": {"system": K.CS_IHE_FORMATCODE, "code": format_code, "display": format_display},
            }
        ],
    }
    if custodian:
        docref["custodian"] = custodian
    docref["content"][0]["attachment"] = {k: v for k, v in docref["content"][0]["attachment"].items() if v}
    docref["content"][0]["format"] = {k: v for k, v in docref["content"][0]["format"].items() if v}

    # --- SubmissionSet (List) ------------------------------------------------
    submission_set = {
        "resourceType": "List",
        "meta": {"profile": [K.PROFILE_LIST, K.PROFILE_MHD_MIN_SUBMISSIONSET]},
        "extension": [{"url": K.EXT_SOURCE_ID, "valueIdentifier": {"value": source_id}}],
        "identifier": [
            {"use": "usual", "system": K.RFC3986, "value": uuid_oid()},
            {"use": "official", "system": K.RFC3986, "value": list_url},
        ],
        "status": "current",
        "mode": "working",
        "title": f"Submission Set - {patient_name.get('display', '')}".strip(" -"),
        "code": {"coding": [{"system": K.CS_MHD_LIST_TYPES, "code": "submissionset"}]},
        "subject": {"reference": patient_url},
        "date": timestamp,
        "entry": [{"item": {"reference": docref_url}}],
    }

    return {
        "resourceType": "Bundle",
        "meta": {"profile": [K.PROFILE_BUNDLE_MHD]},
        "type": "transaction",
        "timestamp": timestamp,
        "entry": [
            {"fullUrl": list_url, "resource": submission_set, "request": {"method": "POST", "url": "List"}},
            {"fullUrl": docref_url, "resource": docref, "request": {"method": "POST", "url": "DocumentReference"}},
            {"fullUrl": document_url, "resource": ips_document, "request": {"method": "POST", "url": "Bundle"}},
            patient_entry,
        ],
    }
