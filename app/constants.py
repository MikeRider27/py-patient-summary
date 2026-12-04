"""Canonical URLs, code systems and codes used by the RACSEL (PH4H) IPS-LAC guide.

Guide: https://ig.racsel.org/  (package racsel.org#0.2.1, FHIR R4 4.0.1)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# --------------------------------------------------------------------------
# RACSEL profiles
# --------------------------------------------------------------------------
RACSEL_SD = "http://racsel.org/StructureDefinition/"
PROFILE_BUNDLE_IPS = RACSEL_SD + "LACBundleIPS"
PROFILE_COMPOSITION_IPS = RACSEL_SD + "LACCompositionIPS"
PROFILE_PATIENT = RACSEL_SD + "LACPatient"
PROFILE_ORGANIZATION = RACSEL_SD + "LACOrganization"
PROFILE_DOCREF = RACSEL_SD + "LACDocReference"
PROFILE_LIST = RACSEL_SD + "LACList"
PROFILE_BUNDLE_MHD = RACSEL_SD + "LACBundleTransactionMHD"

VS_NATIONAL_IDENTIFIER_TYPES = "http://racsel.org/ValueSet/national-identifier-types"

# --------------------------------------------------------------------------
# IPS (hl7.fhir.uv.ips 2024Sep) profiles reused by the guide
# --------------------------------------------------------------------------
IPS_SD = "http://hl7.org/fhir/uv/ips/StructureDefinition/"
IPS_PROFILES = {
    "Condition": IPS_SD + "Condition-uv-ips",
    "AllergyIntolerance": IPS_SD + "AllergyIntolerance-uv-ips",
    "MedicationStatement": IPS_SD + "MedicationStatement-uv-ips",
    "MedicationRequest": IPS_SD + "MedicationRequest-uv-ips",
    "Medication": IPS_SD + "Medication-uv-ips",
    "Immunization": IPS_SD + "Immunization-uv-ips",
    "Procedure": IPS_SD + "Procedure-uv-ips",
    "Practitioner": IPS_SD + "Practitioner-uv-ips",
    "PractitionerRole": IPS_SD + "PractitionerRole-uv-ips",
    "DeviceUseStatement": IPS_SD + "DeviceUseStatement-uv-ips",
    "DiagnosticReport": IPS_SD + "DiagnosticReport-uv-ips",
}
CS_ABSENT_UNKNOWN = "http://hl7.org/fhir/uv/ips/CodeSystem/absent-unknown-uv-ips"

# --------------------------------------------------------------------------
# IHE MHD 4.2.2
# --------------------------------------------------------------------------
MHD_SD = "https://profiles.ihe.net/ITI/MHD/StructureDefinition/"
PROFILE_MHD_MIN_DOCREF = MHD_SD + "IHE.MHD.Minimal.DocumentReference"
PROFILE_MHD_MIN_SUBMISSIONSET = MHD_SD + "IHE.MHD.Minimal.SubmissionSet"
PROFILE_MHD_MIN_PROVIDE = MHD_SD + "IHE.MHD.Minimal.ProvideBundle"
EXT_SOURCE_ID = MHD_SD + "ihe-sourceId"
CS_MHD_LIST_TYPES = "https://profiles.ihe.net/ITI/MHD/CodeSystem/MHDlistTypes"
CS_IHE_FORMATCODE = "http://ihe.net/fhir/ihe.formatcode.fhir/CodeSystem/formatcode"

# --------------------------------------------------------------------------
# Code systems
# --------------------------------------------------------------------------
LOINC = "http://loinc.org"
SNOMED = "http://snomed.info/sct"
ICD10 = "http://hl7.org/fhir/sid/icd-10"
ICD11 = "http://id.who.int/icd/release/11/mms"
ATC = "http://www.whocc.no/atc"
EDQM = "http://standardterms.edqm.eu"
UCUM = "http://unitsofmeasure.org"
V2_0203 = "http://terminology.hl7.org/CodeSystem/v2-0203"
V2_0360 = "http://terminology.hl7.org/CodeSystem/v2-0360"
V3_CONFIDENTIALITY = "http://terminology.hl7.org/CodeSystem/v3-Confidentiality"
CS_CONDITION_CLINICAL = "http://terminology.hl7.org/CodeSystem/condition-clinical"
CS_CONDITION_VER = "http://terminology.hl7.org/CodeSystem/condition-ver-status"
CS_ALLERGY_CLINICAL = "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical"
CS_ALLERGY_VER = "http://terminology.hl7.org/CodeSystem/allergyintolerance-verification"
CS_LIST_EMPTY_REASON = "http://terminology.hl7.org/CodeSystem/list-empty-reason"
CS_ORG_TYPE = "http://terminology.hl7.org/CodeSystem/organization-type"
EXT_DATA_ABSENT_REASON = "http://hl7.org/fhir/StructureDefinition/data-absent-reason"
RFC3986 = "urn:ietf:rfc:3986"

# Short aliases accepted by the API for `system`.
SYSTEM_ALIASES = {
    "loinc": LOINC,
    "snomed": SNOMED,
    "sct": SNOMED,
    "icd10": ICD10,
    "icd-10": ICD10,
    "icd11": ICD11,
    "icd-11": ICD11,
    "atc": ATC,
    "edqm": EDQM,
    "ucum": UCUM,
}

# --------------------------------------------------------------------------
# Patient summary document
# --------------------------------------------------------------------------
DOC_TYPE_IPS = {"system": LOINC, "code": "60591-5", "display": "Patient summary Document"}


@dataclass(frozen=True)
class SectionDef:
    key: str
    code: str
    display: str
    title: str
    resource_types: tuple[str, ...]
    required: bool = False


# LACCompositionIPS section slices (section 3..*; the three first are 1..1).
SECTIONS: dict[str, SectionDef] = {
    s.key: s
    for s in (
        SectionDef("medications", "10160-0", "History of Medication use Narrative", "Medication Summary",
                   ("MedicationStatement", "MedicationRequest"), True),
        SectionDef("allergies", "48765-2", "Allergies and adverse reactions Document", "Allergies and Intolerances",
                   ("AllergyIntolerance",), True),
        SectionDef("problems", "11450-4", "Problem list - Reported", "Problem List", ("Condition",), True),
        SectionDef("procedures", "47519-4", "History of Procedures Document", "History of Procedures",
                   ("Procedure",)),
        SectionDef("immunizations", "11369-6", "History of Immunization Narrative", "Immunizations",
                   ("Immunization",)),
        SectionDef("devices", "46264-8", "History of medical device use", "Medical Devices",
                   ("DeviceUseStatement",)),
        SectionDef("results", "30954-2", "Relevant diagnostic tests/laboratory data Narrative", "Results",
                   ("Observation", "DiagnosticReport")),
        SectionDef("vital_signs", "8716-3", "Vital signs", "Vital Signs", ("Observation",)),
        SectionDef("past_illnesses", "11348-0", "History of Past illness Narrative", "History of Past Illness",
                   ("Condition",)),
        SectionDef("functional_status", "47420-5", "Functional status assessment note", "Functional Status",
                   ("Condition", "ClinicalImpression")),
        SectionDef("plan_of_care", "18776-5", "Plan of care note", "Plan of Care", ("CarePlan",)),
        SectionDef("social_history", "29762-2", "Social history Narrative", "Social History", ("Observation",)),
        SectionDef("pregnancy", "10162-6", "History of pregnancies Narrative", "History of Pregnancy",
                   ("Observation",)),
        SectionDef("advance_directives", "42348-3", "Advance healthcare directives", "Advance Directives",
                   ("Consent", "DocumentReference")),
    )
}
SECTIONS_BY_CODE = {s.code: s for s in SECTIONS.values()}
REQUIRED_SECTION_CODES = {s.code for s in SECTIONS.values() if s.required}

# --------------------------------------------------------------------------
# Identifiers
# --------------------------------------------------------------------------
# National identifier types: v2-0203 minus PPN (ValueSet national-identifier-types).
V2_0203_CODES = frozenset(
    """AC ACSN AIN AM AMA AN ANC AND ANON ANT APRN ASID BA BC BCFN BCT BR BRN BSNR CAAI CC CONM CY CZ DC DCFN
    DDS DEA DFN DI DL DN DO DP DPM DR DS DSG EI EN ESN ETIN FDR FDRFN FGN FI FILL GI GIN GKV GL GN HC IND IRISTEM
    JHN KZVA LACSN LANR LI L&I LN LR MA MB MC MCD MCN MCR MCT MD MI MR MRT MS NBSNR NCT NE NH NI NII NIIH NIIP NP
    NPI OBI OD PA PAYERID PC PCN PE PEN PGN PHC PHE PHO PI PIN PKV PLAC PN PNT PPIN PRC PRN PT QA RI RN RPH RR RRI
    RRP SAMN SB SID SL SN SNBSN SNO SP SR SRX SS STN TAX TN TPR TRL U UDI UCID UMB UPIN USID VN VP VS WC WCN WP XV
    XX ZANR""".split()
)
NNXXX_RE = re.compile(r"^NN[A-Z]{3}$")

IDENTIFIER_TYPE_DISPLAY = {
    "PPN": "Passport number",
    "NI": "National unique individual identifier",
    "NNxxx": "National Person Identifier",
    "TAX": "Tax ID number",
    "DL": "Driver's license number",
    "MR": "Medical record number",
    "SS": "Social Security number",
    "BC": "Bank Card Number",
    "CZ": "Citizenship Card",
    "JHN": "Jurisdictional health number (Canada)",
    "HC": "Health Card Number",
    "PI": "Patient internal identifier",
}


def is_national_identifier_type(code: str) -> bool:
    return code != "PPN" and (code in V2_0203_CODES or bool(NNXXX_RE.match(code)))


# ISO 3166-1 numeric codes for Latin America & the Caribbean (used to build the
# country OID root urn:oid:2.16.<numeric>, as required by LACPatient / lac-pat-2).
COUNTRY_NUMERIC = {
    "AR": 32, "BB": 52, "BO": 68, "BR": 76, "BS": 44, "BZ": 84, "CL": 152, "CO": 170, "CR": 188, "CU": 192,
    "DO": 214, "EC": 218, "SV": 222, "GT": 320, "GY": 328, "HT": 332, "HN": 340, "JM": 388, "MX": 484,
    "NI": 558, "PA": 591, "PY": 600, "PE": 604, "SR": 740, "TT": 780, "UY": 858, "VE": 862, "ES": 724,
    "PT": 620, "US": 840, "CA": 124,
}


def country_oid(alpha2: str) -> str:
    try:
        return f"urn:oid:2.16.{COUNTRY_NUMERIC[alpha2.upper()]}"
    except KeyError as exc:  # pragma: no cover - guarded by schema validation
        raise ValueError(f"No ISO numeric code configured for country {alpha2!r}") from exc


# ISO 3166-1 alpha-2 (ValueSet v3-Country2, required on Organization.address.country).
ISO_COUNTRIES = frozenset(
    """AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW
    BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ
    FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ
    IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH
    MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL
    PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD
    TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW""".split()
)

# --------------------------------------------------------------------------
# FHIR primitive formats
# --------------------------------------------------------------------------
DATE_RE = re.compile(r"^\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?$")
DATETIME_RE = re.compile(
    r"^\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01])"
    r"(T([01]\d|2[0-3]):[0-5]\d:([0-5]\d|60)(\.\d{1,9})?(Z|[+-]((0\d|1[0-3]):[0-5]\d|14:00)))?)?)?$"
)
INSTANT_RE = re.compile(
    r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])T([01]\d|2[0-3]):[0-5]\d:([0-5]\d|60)(\.\d{1,9})?"
    r"(Z|[+-]((0\d|1[0-3]):[0-5]\d|14:00))$"
)
