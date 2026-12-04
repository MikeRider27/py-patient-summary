"""Business-rule validator for the RACSEL IPS-LAC guide.

Implements the constraints of LACBundleIPS, LACCompositionIPS, LACPatient,
LACOrganization, the IPS clinical profiles used by the guide and the
LACBundleTransactionMHD (ITI-65) transaction. It is a fast, dependency-free
gate; for full StructureDefinition conformance run the official HL7
validator with package racsel.org#0.2.1 (see README).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .. import constants as K


@dataclass
class Issue:
    severity: str  # fatal | error | warning | information
    code: str  # FHIR IssueType (required, value, invariant, structure, ...)
    diagnostics: str
    expression: str | None = None

    def to_fhir(self) -> dict:
        out: dict[str, Any] = {"severity": self.severity, "code": self.code, "diagnostics": self.diagnostics}
        if self.expression:
            out["expression"] = [self.expression]
        return out


def has_errors(issues: Iterable[Issue]) -> bool:
    return any(i.severity in ("error", "fatal") for i in issues)


def operation_outcome(issues: list[Issue]) -> dict:
    if not issues:
        issues = [Issue("information", "informational", "Validation successful: no issues detected")]
    return {"resourceType": "OperationOutcome", "issue": [i.to_fhir() for i in issues]}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
class _Ctx:
    def __init__(self, prefix: str = "") -> None:
        self.issues: list[Issue] = []
        self.prefix = prefix

    def _p(self, path: str) -> str:
        return f"{self.prefix}{path}" if self.prefix else path

    def error(self, path: str, msg: str, code: str = "invariant") -> None:
        self.issues.append(Issue("error", code, msg, self._p(path)))

    def warn(self, path: str, msg: str, code: str = "business-rule") -> None:
        self.issues.append(Issue("warning", code, msg, self._p(path)))

    def require(self, cond: Any, path: str, msg: str) -> bool:
        if not cond:
            self.error(path, msg, "required")
        return bool(cond)


def _codings(concept: Any) -> list[dict]:
    return concept.get("coding", []) if isinstance(concept, dict) else []


def _has_code(concept: Any, system: str, code: str) -> bool:
    return any(c.get("system") == system and c.get("code") == code for c in _codings(concept))


def _concept_ok(concept: Any) -> bool:
    return isinstance(concept, dict) and (bool(concept.get("text")) or any(c.get("code") for c in _codings(concept)))


def _profiles(resource: dict) -> list[str]:
    return resource.get("meta", {}).get("profile", []) or []


def _has_choice(resource: dict, prefix: str) -> bool:
    """True if any `<prefix>[x]` value or a primitive extension `_<prefix>[x]` is present."""
    return any(
        (k.startswith(prefix) and k != prefix) or (k.startswith("_" + prefix)) for k in resource
    )


class _Index:
    """Resolve references inside a Bundle (by fullUrl or Type/id)."""

    def __init__(self, bundle: dict) -> None:
        self.by_url: dict[str, dict] = {}
        self.by_rel: dict[str, dict] = {}
        for e in bundle.get("entry", []) or []:
            res = e.get("resource")
            if not isinstance(res, dict):
                continue
            if e.get("fullUrl"):
                self.by_url[e["fullUrl"]] = res
            if res.get("id") and res.get("resourceType"):
                self.by_rel[f"{res['resourceType']}/{res['id']}"] = res

    def resolve(self, reference: str | None) -> dict | None:
        if not reference:
            return None
        if reference in self.by_url:
            return self.by_url[reference]
        if reference in self.by_rel:
            return self.by_rel[reference]
        for url, res in self.by_url.items():
            if url.endswith("/" + reference):
                return res
        return None


def _iter_references(node: Any, path: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "reference" and isinstance(v, str):
                yield path, v
            elif k == "resource" and isinstance(v, dict) and v.get("resourceType") == "Bundle":
                continue  # nested bundles are validated on their own
            else:
                yield from _iter_references(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _iter_references(v, f"{path}[{i}]")


# --------------------------------------------------------------------------
# LACPatient
# --------------------------------------------------------------------------
def validate_patient(p: dict, ctx: _Ctx, path: str = "Patient") -> None:
    ids = p.get("identifier") or []
    ctx.require(len(ids) >= 2, f"{path}.identifier", "LACPatient requires at least 2 identifiers (international + national)")

    def type_code(i: dict) -> str | None:
        for c in _codings(i.get("type")):
            if c.get("system") == K.V2_0203:
                return c.get("code")
        return None

    official = [i for i in ids if i.get("use") == "official"]
    if not official:
        ctx.error(f"{path}.identifier", "lac-pat-1: at least one identifier with use='official' is required")
    elif not str(official[0].get("system", "")).startswith("urn:oid:2.16."):
        ctx.error(f"{path}.identifier", "lac-pat-2: the first official identifier system must start with 'urn:oid:2.16.'")

    passports = [i for i in ids if type_code(i) == "PPN"]
    if not passports:
        ctx.error(f"{path}.identifier", "identifier:international (type PPN) is required (1..*)", "required")
    for n, i in enumerate(passports):
        if i.get("use") != "official":
            ctx.error(f"{path}.identifier", f"identifier:international[{n}].use must be 'official'", "value")
        if not i.get("system"):
            ctx.error(f"{path}.identifier", f"identifier:international[{n}].system (country URN OID) is required", "required")

    nationals = [i for i in ids if type_code(i) not in (None, "PPN")]
    if not nationals:
        ctx.error(
            f"{path}.identifier",
            "identifier:national (type from national-identifier-types) is required (1..*)",
            "required",
        )
    for n, i in enumerate(nationals):
        code = type_code(i) or ""
        if not K.is_national_identifier_type(code):
            ctx.error(f"{path}.identifier", f"identifier type {code!r} is not in {K.VS_NATIONAL_IDENTIFIER_TYPES}", "code-invalid")
        if not i.get("system"):
            ctx.error(f"{path}.identifier", f"identifier:national[{n}].system (URN OID) is required", "required")
    for n, i in enumerate(ids):
        if not i.get("value"):
            ctx.error(f"{path}.identifier[{n}]", "identifier.value is required", "required")
        if type_code(i) is None:
            ctx.warn(f"{path}.identifier[{n}]", "identifier without a v2-0203 type does not match any LACPatient slice")

    names = p.get("name") or []
    if not names:
        ctx.error(f"{path}.name", "name is required (1..*)", "required")
    for n, name in enumerate(names):
        if not (name.get("family") or name.get("given") or name.get("text")):
            ctx.error(f"{path}.name[{n}]", "ips-pat-1: family, given or text must be present")

    bd = p.get("birthDate")
    if ctx.require(bd, f"{path}.birthDate", "birthDate is required (1..1)") and not K.DATE_RE.match(str(bd)):
        ctx.error(f"{path}.birthDate", "birthDate must be a FHIR date", "value")
    if p.get("gender") and p["gender"] not in ("male", "female", "other", "unknown"):
        ctx.error(f"{path}.gender", "gender must be from AdministrativeGender", "code-invalid")
    if K.PROFILE_PATIENT not in _profiles(p):
        ctx.warn(f"{path}.meta.profile", f"should declare {K.PROFILE_PATIENT}")


# --------------------------------------------------------------------------
# LACOrganization
# --------------------------------------------------------------------------
def validate_organization(o: dict, ctx: _Ctx, path: str = "Organization") -> None:
    ctx.require(o.get("name"), f"{path}.name", "name is required (1..1)")
    addresses = o.get("address") or []
    if len(addresses) != 1:
        ctx.error(f"{path}.address", "LACOrganization requires exactly one address (1..1)", "required")
    for n, a in enumerate(addresses):
        if a.get("use") == "home":
            ctx.error(f"{path}.address[{n}]", "org-2: an address of an organization can never be of use 'home'")
        country = a.get("country")
        if not country:
            ctx.error(f"{path}.address[{n}].country", "address.country is required (1..1)", "required")
        elif country not in K.ISO_COUNTRIES:
            ctx.error(f"{path}.address[{n}].country", "country must be ISO 3166 alpha-2 (v3-Country2)", "code-invalid")
    for n, t in enumerate(o.get("telecom") or []):
        if t.get("use") == "home":
            ctx.error(f"{path}.telecom[{n}]", "org-3: the telecom of an organization can never be of use 'home'")
    if K.PROFILE_ORGANIZATION not in _profiles(o):
        ctx.warn(f"{path}.meta.profile", f"should declare {K.PROFILE_ORGANIZATION}")


# --------------------------------------------------------------------------
# IPS clinical resources
# --------------------------------------------------------------------------
def validate_clinical(r: dict, ctx: _Ctx, idx: _Index, path: str) -> None:
    rt = r.get("resourceType")

    def subject_is_patient(element: str) -> None:
        reference = (r.get(element) or {}).get("reference")
        if ctx.require(reference, f"{path}.{element}", f"{element} is required (1..1)"):
            target = idx.resolve(reference)
            if target is None or target.get("resourceType") != "Patient":
                ctx.error(f"{path}.{element}", f"{element} must reference the document Patient", "not-found")

    if rt == "Condition":
        ctx.require(_concept_ok(r.get("code")), f"{path}.code", "Condition.code is required")
        subject_is_patient("subject")
    elif rt == "AllergyIntolerance":
        ctx.require(_concept_ok(r.get("code")), f"{path}.code", "AllergyIntolerance.code is required")
        subject_is_patient("patient")
        ver = [c.get("code") for c in _codings(r.get("verificationStatus"))]
        if "entered-in-error" in ver and r.get("clinicalStatus"):
            ctx.error(f"{path}.clinicalStatus", "ait-2: clinicalStatus SHALL NOT be present if entered-in-error")
        if "entered-in-error" not in ver and not r.get("clinicalStatus"):
            ctx.error(f"{path}.clinicalStatus", "ait-1: clinicalStatus SHALL be present unless entered-in-error")
    elif rt == "MedicationStatement":
        if r.get("medicationReference"):
            if idx.resolve(r["medicationReference"].get("reference")) is None:
                ctx.error(f"{path}.medicationReference", "Medication reference does not resolve in the Bundle", "not-found")
        elif not _concept_ok(r.get("medicationCodeableConcept")):
            ctx.error(f"{path}.medication[x]", "medication[x] is required", "required")
        subject_is_patient("subject")
        ctx.require(_has_choice(r, "effective"), f"{path}.effective[x]",
                    "effective[x] is required (use data-absent-reason if unknown)")
        ctx.require(r.get("status"), f"{path}.status", "status is required")
    elif rt == "MedicationRequest":
        subject_is_patient("subject")
        ctx.require(r.get("medicationCodeableConcept") or r.get("medicationReference"),
                    f"{path}.medication[x]", "medication[x] is required")
    elif rt == "Immunization":
        ctx.require(_concept_ok(r.get("vaccineCode")), f"{path}.vaccineCode", "vaccineCode is required")
        subject_is_patient("patient")
        ctx.require(_has_choice(r, "occurrence"), f"{path}.occurrence[x]",
                    "occurrence[x] is required (use data-absent-reason if unknown)")
        ctx.require(r.get("status"), f"{path}.status", "status is required")
    elif rt == "Procedure":
        ctx.require(_concept_ok(r.get("code")), f"{path}.code", "Procedure.code is required")
        subject_is_patient("subject")
        ctx.require(_has_choice(r, "performed"), f"{path}.performed[x]",
                    "performed[x] is required (use data-absent-reason if unknown)")
    else:
        return

    expected = K.IPS_PROFILES.get(rt)
    if expected and expected not in _profiles(r):
        ctx.warn(f"{path}.meta.profile", f"should declare {expected}")


# --------------------------------------------------------------------------
# LACCompositionIPS
# --------------------------------------------------------------------------
def validate_composition(c: dict, ctx: _Ctx, idx: _Index, path: str = "Composition") -> None:
    if c.get("status") not in ("preliminary", "final", "amended", "entered-in-error"):
        ctx.error(f"{path}.status", "status is required (CompositionStatus)", "required")
    if not _has_code(c.get("type"), K.LOINC, "60591-5"):
        ctx.error(f"{path}.type", "type must be LOINC 60591-5 (Patient summary Document)", "value")

    subj = idx.resolve((c.get("subject") or {}).get("reference"))
    if subj is None or subj.get("resourceType") != "Patient":
        ctx.error(f"{path}.subject", "subject (1..1) must resolve to the LACPatient in the Bundle", "required")

    cust = idx.resolve((c.get("custodian") or {}).get("reference"))
    if cust is None or cust.get("resourceType") != "Organization":
        ctx.error(f"{path}.custodian", "custodian (1..1) must resolve to a LACOrganization in the Bundle", "required")

    authors = c.get("author") or []
    if not authors:
        ctx.error(f"{path}.author", "author is required (1..*)", "required")
    for n, a in enumerate(authors):
        target = idx.resolve(a.get("reference"))
        if target is None:
            ctx.error(f"{path}.author[{n}]", "author reference does not resolve in the Bundle", "not-found")
        elif target.get("resourceType") not in (
            "Practitioner", "PractitionerRole", "Device", "Patient", "RelatedPerson", "Organization"
        ):
            ctx.error(f"{path}.author[{n}]", "author has an invalid resource type", "value")

    if not c.get("date") or not K.DATETIME_RE.match(str(c["date"])):
        ctx.error(f"{path}.date", "date is required (dateTime)", "required")
    ctx.require(c.get("title"), f"{path}.title", "title is required (1..1)")
    for n, att in enumerate(c.get("attester") or []):
        if att.get("mode") not in ("personal", "professional", "legal", "official"):
            ctx.error(f"{path}.attester[{n}].mode", "attester.mode is required (CompositionAttestationMode)", "required")

    sections = c.get("section") or []
    if len(sections) < 3:
        ctx.error(f"{path}.section", "LACCompositionIPS requires at least 3 sections (3..*)", "required")

    seen: dict[str, int] = {}
    for n, s in enumerate(sections):
        sp = f"{path}.section[{n}]"
        loinc = [cd.get("code") for cd in _codings(s.get("code")) if cd.get("system") == K.LOINC]
        if not loinc:
            ctx.error(f"{sp}.code", "section.code must have a LOINC coding", "required")
            continue
        code = loinc[0]
        seen[code] = seen.get(code, 0) + 1
        sdef = K.SECTIONS_BY_CODE.get(code)
        ctx.require(s.get("title"), f"{sp}.title", "section.title is required")
        text = s.get("text") or {}
        if not str(text.get("div", "")).startswith("<div") or 'xmlns="http://www.w3.org/1999/xhtml"' not in text.get("div", ""):
            ctx.error(f"{sp}.text", "section.text (XHTML narrative) is required (1..1)", "required")
        entries = s.get("entry") or []
        if entries and s.get("emptyReason"):
            ctx.error(f"{sp}.emptyReason", "cmp-1: a section can only have an emptyReason if it is empty")
        if sdef and sdef.required and not entries and not s.get("emptyReason"):
            ctx.error(sp, f"ips-comp-1: section {code} needs entries or an emptyReason")
        for m, e in enumerate(entries):
            target = idx.resolve(e.get("reference"))
            if target is None:
                ctx.error(f"{sp}.entry[{m}]", "section entry does not resolve in the Bundle", "not-found")
            elif sdef and target.get("resourceType") not in sdef.resource_types:
                ctx.error(
                    f"{sp}.entry[{m}]",
                    f"section {code} ({sdef.title}) cannot contain {target.get('resourceType')}; "
                    f"allowed: {', '.join(sdef.resource_types)}",
                    "value",
                )
        if sdef is None:
            ctx.warn(f"{sp}.code", f"LOINC {code} is not one of the IPS section slices")

    for code in K.REQUIRED_SECTION_CODES:
        if code not in seen:
            title = K.SECTIONS_BY_CODE[code].title
            ctx.error(f"{path}.section", f"required section {code} ({title}) is missing", "required")
    for code, count in seen.items():
        if count > 1:
            ctx.error(f"{path}.section", f"section {code} appears {count} times (max 1)", "structure")
    if K.PROFILE_COMPOSITION_IPS not in _profiles(c):
        ctx.warn(f"{path}.meta.profile", f"should declare {K.PROFILE_COMPOSITION_IPS}")


# --------------------------------------------------------------------------
# LACBundleIPS
# --------------------------------------------------------------------------
def _validate_document(bundle: dict, ctx: _Ctx) -> None:
    if bundle.get("resourceType") != "Bundle":
        ctx.error("Bundle", "resource must be a Bundle", "structure")
        return
    if bundle.get("type") != "document":
        ctx.error("Bundle.type", "type must be 'document'", "value")
    ident = bundle.get("identifier") or {}
    if not (ident.get("system") and ident.get("value")):
        ctx.error("Bundle.identifier", "bdl-9: a document must have an identifier with a system and a value")
    ts = bundle.get("timestamp")
    if not ts or not K.INSTANT_RE.match(str(ts)):
        ctx.error("Bundle.timestamp", "bdl-10: a document must have a timestamp (instant)")

    entries = bundle.get("entry") or []
    if len(entries) < 2:
        ctx.error("Bundle.entry", "LACBundleIPS requires at least 2 entries", "required")
        return

    urls: set[str] = set()
    for n, e in enumerate(entries):
        if not e.get("fullUrl"):
            ctx.error(f"Bundle.entry[{n}].fullUrl", "fullUrl is required (1..1)", "required")
        elif e["fullUrl"] in urls:
            ctx.error(f"Bundle.entry[{n}].fullUrl", "bdl-7: fullUrl must be unique", "duplicate")
        else:
            urls.add(e["fullUrl"])
        if not isinstance(e.get("resource"), dict):
            ctx.error(f"Bundle.entry[{n}].resource", "resource is required (1..1)", "required")
        if e.get("request") or e.get("response"):
            ctx.error(f"Bundle.entry[{n}]", "bdl-3/bdl-4: request/response only allowed in batch/transaction")

    idx = _Index(bundle)
    first = entries[0].get("resource") or {}
    if first.get("resourceType") != "Composition":
        ctx.error("Bundle.entry[0]", "bdl-11: the first resource of a document must be a Composition")
    compositions = [n for n, e in enumerate(entries) if (e.get("resource") or {}).get("resourceType") == "Composition"]
    if len(compositions) > 1:
        ctx.error("Bundle.entry", "bdl-ips-1: an IPS document must have no additional Composition resources")
    patients = [n for n, e in enumerate(entries) if (e.get("resource") or {}).get("resourceType") == "Patient"]
    if len(patients) != 1:
        ctx.error("Bundle.entry", f"entry:patient is 1..1 (found {len(patients)})", "required")

    for n, e in enumerate(entries):
        r = e.get("resource") or {}
        p = f"Bundle.entry[{n}].resource"
        rt = r.get("resourceType")
        if rt == "Composition" and n == 0:
            validate_composition(r, ctx, idx, f"{p}(Composition)")
        elif rt == "Patient":
            validate_patient(r, ctx, f"{p}(Patient)")
        elif rt == "Organization":
            validate_organization(r, ctx, f"{p}(Organization)")
        else:
            validate_clinical(r, ctx, idx, f"{p}({rt})")

    for n, e in enumerate(entries):
        for rpath, reference in _iter_references(e.get("resource") or {}):
            if reference.startswith("#"):
                continue
            if idx.resolve(reference) is None:
                ctx.error(
                    f"Bundle.entry[{n}].resource.{rpath}",
                    f"reference '{reference}' does not resolve inside the document (documents must be self-contained)",
                    "not-found",
                )

    if K.PROFILE_BUNDLE_IPS not in _profiles(bundle):
        ctx.warn("Bundle.meta.profile", f"should declare {K.PROFILE_BUNDLE_IPS}")


def validate_ips_document(bundle: dict, prefix: str = "") -> list[Issue]:
    ctx = _Ctx(prefix)
    _validate_document(bundle, ctx)
    return ctx.issues


# --------------------------------------------------------------------------
# LACBundleTransactionMHD (ITI-65)
# --------------------------------------------------------------------------
_TX_SLICES = {  # resourceType -> allowed methods (closed slicing)
    "List": {"POST"},
    "DocumentReference": {"POST"},
    "Parameters": {"PATCH"},
    "Binary": {"POST", "PUT"},
    "Bundle": {"POST", "PUT"},
    "Patient": {"POST", "PUT"},
}


def validate_iti65(bundle: dict) -> list[Issue]:
    ctx = _Ctx()
    if bundle.get("resourceType") != "Bundle" or bundle.get("type") != "transaction":
        ctx.error("Bundle.type", "ITI-65 requires a Bundle of type 'transaction'", "value")
        return ctx.issues
    if K.PROFILE_BUNDLE_MHD not in _profiles(bundle):
        ctx.warn("Bundle.meta.profile", f"should declare {K.PROFILE_BUNDLE_MHD}")

    entries = bundle.get("entry") or []
    idx = _Index(bundle)
    lists, docrefs, patients = [], [], []
    for n, e in enumerate(entries):
        p = f"Bundle.entry[{n}]"
        r = e.get("resource") or {}
        rt = r.get("resourceType")
        req = e.get("request") or {}
        if not req.get("method") or not req.get("url"):
            ctx.error(f"{p}.request", "request.method and request.url are required", "required")
        if rt not in _TX_SLICES:
            ctx.error(f"{p}.resource", f"{rt} is not allowed in LACBundleTransactionMHD (closed slicing)", "structure")
            continue
        if req.get("method") and req["method"] not in _TX_SLICES[rt]:
            ctx.error(f"{p}.request.method", f"{rt} must use {'/'.join(sorted(_TX_SLICES[rt]))}", "value")
        if rt == "List":
            lists.append((n, r))
        elif rt == "DocumentReference":
            docrefs.append((n, r))
        elif rt == "Patient":
            patients.append((n, r))
            validate_patient(r, ctx, f"{p}.resource(Patient)")
        elif rt == "Bundle":
            ctx.issues.extend(validate_ips_document(r, prefix=f"{p}.resource."))

    if len(lists) != 1:
        ctx.error("Bundle.entry", f"entry:SubmissionSet is 1..1 (found {len(lists)})", "required")
    if len(patients) > 1:
        ctx.error("Bundle.entry", "entry:Patient is 0..1", "structure")

    for n, lst in lists:
        p = f"Bundle.entry[{n}].resource(List)"
        src = [x for x in lst.get("extension", []) if x.get("url") == K.EXT_SOURCE_ID]
        if len(src) != 1 or not (src[0].get("valueIdentifier") or {}).get("value"):
            ctx.error(f"{p}.extension", "extension:sourceId (ihe-sourceId) is required (1..1)", "required")
        if lst.get("status") != "current":
            ctx.error(f"{p}.status", "status must be 'current'", "value")
        if lst.get("mode") != "working":
            ctx.error(f"{p}.mode", "mode must be 'working'", "value")
        if not _has_code(lst.get("code"), K.CS_MHD_LIST_TYPES, "submissionset"):
            ctx.error(f"{p}.code", "code must be MHDlistTypes#submissionset", "value")
        ctx.require(lst.get("date"), f"{p}.date", "date is required (1..1)")
        if lst.get("emptyReason") and lst.get("entry"):
            ctx.error(f"{p}.emptyReason", "lst-1: emptyReason only if the list is empty")
        for m, it in enumerate(lst.get("entry") or []):
            target = idx.resolve((it.get("item") or {}).get("reference"))
            if target is None or target.get("resourceType") not in ("DocumentReference", "List"):
                ctx.error(f"{p}.entry[{m}].item", "item must reference a DocumentReference in the transaction", "not-found")
        if K.PROFILE_LIST not in _profiles(lst):
            ctx.warn(f"{p}.meta.profile", f"should declare {K.PROFILE_LIST}")

    for n, d in docrefs:
        p = f"Bundle.entry[{n}].resource(DocumentReference)"
        ctx.require((d.get("masterIdentifier") or {}).get("value"), f"{p}.masterIdentifier", "masterIdentifier is required (1..1)")
        if d.get("status") not in ("current", "superseded", "entered-in-error"):
            ctx.error(f"{p}.status", "status is required (current | superseded | entered-in-error)", "required")
        content = d.get("content") or []
        if len(content) != 1:
            ctx.error(f"{p}.content", "content is 1..1", "required")
        for m, ct in enumerate(content):
            att = ct.get("attachment") or {}
            ctx.require(att.get("contentType"), f"{p}.content[{m}].attachment.contentType", "contentType is required")
            if ctx.require(att.get("url"), f"{p}.content[{m}].attachment.url", "attachment.url is required"):
                if att["url"].startswith("urn:") and idx.resolve(att["url"]) is None:
                    ctx.error(f"{p}.content[{m}].attachment.url", "attachment.url does not resolve to a document in the transaction", "not-found")
        subj = (d.get("subject") or {}).get("reference")
        if subj and subj.startswith("urn:"):
            target = idx.resolve(subj)
            if target is None or target.get("resourceType") != "Patient":
                ctx.error(f"{p}.subject", "subject must reference a LACPatient", "not-found")
        if K.PROFILE_DOCREF not in _profiles(d):
            ctx.warn(f"{p}.meta.profile", f"should declare {K.PROFILE_DOCREF}")
    return ctx.issues


def validate_any(resource: dict) -> list[Issue]:
    """Dispatch on Bundle.type."""
    if resource.get("resourceType") != "Bundle":
        return [Issue("error", "structure", "Expected a Bundle (document or transaction)")]
    if resource.get("type") == "transaction":
        return validate_iti65(resource)
    return validate_ips_document(resource)
