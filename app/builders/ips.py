"""Assemble a LACBundleIPS document (Bundle.type = document) from an IPSRequest."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Callable, Sequence

from .. import constants as K
from ..schemas import IPSRequest
from . import narrative as N
from . import resources as R


def new_id() -> str:
    return str(uuid.uuid4())


def urn(rid: str) -> str:
    return f"urn:uuid:{rid}"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class _Entries:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, resource: dict) -> str:
        url = urn(resource["id"])
        self.items.append({"fullUrl": url, "resource": resource})
        return url


def _section(key: str, entry_urls: Sequence[str], text: dict, empty_reason: str | None = None) -> dict:
    s = K.SECTIONS[key]
    section: dict = {
        "title": s.title,
        "code": {"coding": [{"system": K.LOINC, "code": s.code, "display": s.display}]},
        "text": text,
    }
    if entry_urls:
        section["entry"] = [{"reference": u} for u in entry_urls]
    elif empty_reason:
        section["emptyReason"] = {"coding": [{"system": K.CS_LIST_EMPTY_REASON, "code": empty_reason}]}
    return section


def _empty_section(key: str, reason: str = "unavailable") -> dict:
    msg = {
        "unavailable": "No hay información disponible.",
        "nilknown": "Sin datos conocidos.",
    }[reason]
    return _section(key, [], N.paragraph(msg), reason)


def build_ips_document(req: IPSRequest) -> dict:
    entries = _Entries()

    pat = R.patient(req.patient, new_id())
    patient_url = entries.add(pat)
    org_url = entries.add(R.organization(req.custodian, new_id()))
    author_url = entries.add(R.practitioner(req.author, new_id())) if req.author else org_url

    sections: list[dict] = []

    def clinical(
        key: str,
        items: list | None,
        build: Callable[[object, str, str], dict],
        headers: Sequence[str],
        row: Callable[[object], Sequence[str | None]],
        *,
        no_known: bool = False,
        no_known_build: Callable[[str, str], dict] | None = None,
        no_known_text: str = "",
    ) -> None:
        required = K.SECTIONS[key].required
        if no_known and no_known_build:
            url = entries.add(no_known_build(new_id(), patient_url))
            sections.append(_section(key, [url], N.paragraph(no_known_text)))
        elif items:
            urls = [entries.add(build(it, new_id(), patient_url)) for it in items]
            sections.append(_section(key, urls, N.table(headers, [row(it) for it in items])))
        elif required or items is not None:
            sections.append(_empty_section(key))

    clinical(
        "medications", req.medications, R.medication_statement,
        ["Medicamento", "Estado", "Dosis", "Desde"],
        lambda m: [N.concept_text(R.cc(m.medication)), m.status, m.dosage_text, m.effective_start],
        no_known=req.no_known_medications, no_known_build=R.no_known_medication,
        no_known_text="Sin medicación conocida.",
    )
    clinical(
        "allergies", req.allergies, R.allergy,
        ["Alergia / intolerancia", "Estado", "Criticidad", "Reacción"],
        lambda a: [
            N.concept_text(R.cc(a.code)), a.clinical_status, a.criticality,
            ", ".join(N.concept_text(R.cc(m)) for rx in a.reactions for m in rx.manifestations),
        ],
        no_known=req.no_known_allergies, no_known_build=R.no_known_allergy,
        no_known_text="Sin alergias conocidas.",
    )
    clinical(
        "problems", req.problems, R.condition,
        ["Problema", "Estado", "Inicio"],
        lambda c: [N.concept_text(R.cc(c.code)), c.clinical_status, c.onset],
        no_known=req.no_known_problems, no_known_build=R.no_known_condition,
        no_known_text="Sin problemas conocidos.",
    )
    clinical(
        "immunizations", req.immunizations, R.immunization,
        ["Vacuna", "Fecha", "Dosis", "Lote"],
        lambda i: [N.concept_text(R.cc(i.vaccine)), i.occurrence, i.dose_number, i.lot_number],
    )
    clinical(
        "procedures", req.procedures, R.procedure,
        ["Procedimiento", "Fecha", "Estado"],
        lambda p: [N.concept_text(R.cc(p.code)), p.performed, p.status],
    )
    clinical(
        "past_illnesses", req.past_illnesses,
        lambda c, rid, pu: R.condition(c, rid, pu, category="problem-list-item"),
        ["Enfermedad", "Estado", "Inicio", "Resolución"],
        lambda c: [N.concept_text(R.cc(c.code)), c.clinical_status, c.onset, c.abatement],
    )

    doc_date = (req.date.isoformat(timespec="seconds") if req.date else None) or now_iso()
    if req.date and req.date.tzinfo is None:
        doc_date = req.date.replace(tzinfo=timezone.utc).isoformat(timespec="seconds")

    composition_id = new_id()
    composition: dict = {
        "resourceType": "Composition",
        "id": composition_id,
        "meta": {"profile": [K.PROFILE_COMPOSITION_IPS]},
        "language": req.language,
        "identifier": {"system": K.RFC3986, "value": urn(new_id())},
        "status": req.status,
        "type": {"coding": [dict(K.DOC_TYPE_IPS)]},
        "subject": {"reference": patient_url},
        "date": doc_date,
        "author": [{"reference": author_url}],
        "title": req.title,
        "confidentiality": req.confidentiality,
        "custodian": {"reference": org_url},
        "section": sections,
    }
    if req.author:
        composition["attester"] = [{"mode": "professional", "time": doc_date, "party": {"reference": author_url}}]

    bundle_id = new_id()
    return {
        "resourceType": "Bundle",
        "id": bundle_id,
        "meta": {"profile": [K.PROFILE_BUNDLE_IPS]},
        "language": req.language,
        "identifier": {"system": K.RFC3986, "value": urn(bundle_id)},
        "type": "document",
        "timestamp": now_iso(),
        "entry": [{"fullUrl": urn(composition_id), "resource": composition}, *entries.items],
    }
