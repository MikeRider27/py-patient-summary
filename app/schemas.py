"""Input models for the API: a simple, clinician-friendly payload that is turned
into a RACSEL-conformant IPS document (see app/builders)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from .constants import (
    COUNTRY_NUMERIC,
    DATETIME_RE,
    ISO_COUNTRIES,
    SYSTEM_ALIASES,
    country_oid,
    is_national_identifier_type,
)


def _check_datetime(v: str) -> str:
    if not DATETIME_RE.match(v):
        raise ValueError("must be a FHIR date/dateTime: YYYY, YYYY-MM, YYYY-MM-DD or YYYY-MM-DDThh:mm:ss+zz:zz")
    return v


def _check_country(v: str) -> str:
    v = v.upper()
    if v not in ISO_COUNTRIES:
        raise ValueError("must be an ISO 3166-1 alpha-2 country code (e.g. UY, CL, PY)")
    return v


def _check_oid(v: str) -> str:
    if not v.startswith("urn:oid:"):
        raise ValueError("must be a URN OID (urn:oid:...)")
    return v


FhirDateTime = Annotated[str, AfterValidator(_check_datetime)]
Country = Annotated[str, AfterValidator(_check_country)]
OidUri = Annotated[str, AfterValidator(_check_oid)]


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --------------------------------------------------------------------------
# Datatypes
# --------------------------------------------------------------------------
class CodingIn(_Base):
    system: str = Field(description="Code system URI or alias: snomed, loinc, icd10, icd11, atc, edqm")
    code: str = Field(min_length=1)
    display: str | None = None

    @field_validator("system")
    @classmethod
    def _resolve_alias(cls, v: str) -> str:
        return SYSTEM_ALIASES.get(v.lower(), v)


class ConceptIn(_Base):
    """CodeableConcept. Shorthand accepted: {"system": .., "code": .., "display": ..}."""

    coding: list[CodingIn] = Field(default_factory=list)
    text: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        if isinstance(data, dict) and "code" in data and "coding" not in data:
            data = dict(data)
            coding = {k: data.pop(k) for k in ("system", "code", "display") if k in data}
            data["coding"] = [coding]
        return data

    @model_validator(mode="after")
    def _not_empty(self) -> "ConceptIn":
        if not self.coding and not self.text:
            raise ValueError("a concept needs at least one coding or a text")
        return self


class IdentifierIn(_Base):
    system: str
    value: str


class AddressIn(_Base):
    use: Literal["home", "work", "temp", "old", "billing"] | None = None
    text: str | None = None
    line: list[str] = Field(default_factory=list)
    city: str | None = None
    district: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: Country


class ContactIn(_Base):
    phone: str | None = None
    email: str | None = None


# --------------------------------------------------------------------------
# Actors
# --------------------------------------------------------------------------
class PassportIn(_Base):
    """International identifier (LACPatient.identifier:international, type PPN, use official)."""

    value: str
    country: Country = Field(description="Issuing country, ISO alpha-2")
    system: OidUri | None = Field(default=None, description="Defaults to urn:oid:2.16.<ISO numeric>")

    @model_validator(mode="after")
    def _system(self) -> "PassportIn":
        if self.system is None:
            if self.country not in COUNTRY_NUMERIC:
                raise ValueError(f"set 'system' explicitly: no OID root configured for {self.country}")
            self.system = country_oid(self.country)
        if not self.system.startswith("urn:oid:2.16."):
            raise ValueError("passport system must start with urn:oid:2.16. (lac-pat-2)")
        return self


class NationalIdIn(_Base):
    """National identifier (LACPatient.identifier:national)."""

    value: str
    type: str = Field(default="NI", description="Code from v2-0203 except PPN (national-identifier-types)")
    use: Literal["usual", "official", "temp", "secondary", "old"] = "usual"
    country: Country | None = None
    system: OidUri | None = None

    @model_validator(mode="after")
    def _check(self) -> "NationalIdIn":
        if not is_national_identifier_type(self.type):
            raise ValueError(f"identifier type {self.type!r} is not in national-identifier-types (v2-0203 minus PPN)")
        if self.system is None:
            if not self.country or self.country not in COUNTRY_NUMERIC:
                raise ValueError("national id needs 'system' (urn:oid) or a supported 'country'")
            self.system = country_oid(self.country)
        return self


class PatientIn(_Base):
    passport: PassportIn
    national_ids: list[NationalIdIn] = Field(min_length=1)
    given: list[str] = Field(default_factory=list)
    family: str | None = None
    name_text: str | None = None
    birth_date: date
    gender: Literal["male", "female", "other", "unknown"] | None = None
    contact: ContactIn | None = None
    addresses: list[AddressIn] = Field(default_factory=list)
    language: str | None = Field(default=None, description="BCP-47, e.g. es, pt-BR")

    @model_validator(mode="after")
    def _name(self) -> "PatientIn":  # ips-pat-1
        if not (self.given or self.family or self.name_text):
            raise ValueError("patient name needs family, given or text (ips-pat-1)")
        return self


class OrganizationIn(_Base):
    name: str
    address: AddressIn
    identifiers: list[IdentifierIn] = Field(default_factory=list)
    contact: ContactIn | None = None
    type: ConceptIn | None = None

    @field_validator("address")
    @classmethod
    def _no_home(cls, v: AddressIn) -> AddressIn:  # org-2
        if v.use == "home":
            raise ValueError("organization address use can never be 'home' (org-2)")
        return v


class PractitionerIn(_Base):
    given: list[str] = Field(default_factory=list)
    family: str | None = None
    identifiers: list[IdentifierIn] = Field(default_factory=list)
    qualification: ConceptIn | None = None
    contact: ContactIn | None = None

    @model_validator(mode="after")
    def _name(self) -> "PractitionerIn":
        if not (self.given or self.family):
            raise ValueError("practitioner needs a name")
        return self


# --------------------------------------------------------------------------
# Clinical content
# --------------------------------------------------------------------------
class ConditionIn(_Base):
    code: ConceptIn
    clinical_status: Literal["active", "recurrence", "relapse", "inactive", "remission", "resolved"] = "active"
    verification_status: Literal["unconfirmed", "provisional", "differential", "confirmed", "refuted"] | None = (
        "confirmed"
    )
    severity: ConceptIn | None = None
    onset: FhirDateTime | None = None
    abatement: FhirDateTime | None = None
    recorded_date: FhirDateTime | None = None
    note: str | None = None


class ReactionIn(_Base):
    manifestations: list[ConceptIn] = Field(min_length=1)
    severity: Literal["mild", "moderate", "severe"] | None = None
    description: str | None = None


class AllergyIn(_Base):
    code: ConceptIn
    clinical_status: Literal["active", "inactive", "resolved"] = "active"
    verification_status: Literal["unconfirmed", "confirmed", "refuted"] | None = "confirmed"
    type: Literal["allergy", "intolerance"] | None = None
    category: list[Literal["food", "medication", "environment", "biologic"]] = Field(default_factory=list)
    criticality: Literal["low", "high", "unable-to-assess"] | None = None
    onset: FhirDateTime | None = None
    reactions: list[ReactionIn] = Field(default_factory=list)
    note: str | None = None


class MedicationIn(_Base):
    medication: ConceptIn = Field(description="Preferably SNOMED (lac-medication-snomed-vs) and/or ATC")
    status: Literal["active", "completed", "intended", "stopped", "on-hold", "unknown", "not-taken"] = "active"
    effective_start: FhirDateTime | None = None
    effective_end: FhirDateTime | None = None
    dosage_text: str | None = None
    route: ConceptIn | None = None
    dose_value: float | None = None
    dose_unit: str | None = Field(default=None, description="UCUM unit or free-text unit")
    note: str | None = None


class ImmunizationIn(_Base):
    vaccine: ConceptIn
    status: Literal["completed", "not-done"] = "completed"
    occurrence: FhirDateTime | None = None
    lot_number: str | None = None
    dose_number: int | None = Field(default=None, ge=1)
    series: str | None = None
    target_diseases: list[ConceptIn] = Field(default_factory=list)
    note: str | None = None


class ProcedureIn(_Base):
    code: ConceptIn
    status: Literal["preparation", "in-progress", "not-done", "on-hold", "stopped", "completed", "unknown"] = (
        "completed"
    )
    performed: FhirDateTime | None = None
    note: str | None = None


# --------------------------------------------------------------------------
# Request
# --------------------------------------------------------------------------
class IPSRequest(_Base):
    """Everything needed to generate one LACBundleIPS document.

    For each clinical list: ``null``/omitted means "no information available";
    ``[]`` for an optional section emits the section with emptyReason; the
    ``no_known_*`` flags state explicitly that there are none (IPS absent/unknown codes).
    """

    patient: PatientIn
    custodian: OrganizationIn
    author: PractitionerIn | None = Field(default=None, description="If omitted, the custodian is the author")

    problems: list[ConditionIn] | None = None
    allergies: list[AllergyIn] | None = None
    medications: list[MedicationIn] | None = None
    immunizations: list[ImmunizationIn] | None = None
    procedures: list[ProcedureIn] | None = None
    past_illnesses: list[ConditionIn] | None = None

    no_known_problems: bool = False
    no_known_allergies: bool = False
    no_known_medications: bool = False

    title: str = "International Patient Summary"
    status: Literal["preliminary", "final", "amended"] = "final"
    confidentiality: Literal["U", "L", "M", "N", "R", "V"] = "N"
    language: str = "es"
    date: datetime | None = Field(default=None, description="Composition date; defaults to now")

    @model_validator(mode="after")
    def _consistency(self) -> "IPSRequest":
        for flag, items in (
            ("no_known_problems", self.problems),
            ("no_known_allergies", self.allergies),
            ("no_known_medications", self.medications),
        ):
            if getattr(self, flag) and items:
                raise ValueError(f"{flag}=true cannot be combined with a non-empty list")
        return self
