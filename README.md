# py-patient-summary — IPS-LAC (RACSEL)

**English** | [Español](README.es.md)

A Python (FastAPI) service that **generates, validates and publishes International Patient Summaries (IPS)**
following the RACSEL / PH4H implementation guide: <https://ig.racsel.org/>
(package `racsel.org#0.2.1`, FHIR R4 4.0.1, based on IPS 2024Sep and IHE MHD 4.2.2).

## Guide coverage

| RACSEL artifact | Implementation |
|---|---|
| `LACBundleIPS` | `document` Bundle: `identifier` (system + value), `timestamp`, Composition first (bdl-11), no other Composition (bdl-ips-1), exactly one Patient, unique `fullUrl`s and self-contained references |
| `LACCompositionIPS` | LOINC `60591-5`; `subject`, `custodian`, `author`, `date`, `title`; ≥3 sections; required **Medications 10160-0, Allergies 48765-2, Problems 11450-4**; optional Immunizations 11369-6, Procedures 47519-4, Past Illness 11348-0; XHTML narrative per section; `emptyReason` (cmp-1 / ips-comp-1) |
| `LACPatient` | `identifier:international` (PPN, `use=official`, country OID `urn:oid:2.16.<ISO numeric>`) + `identifier:national` (v2-0203 except PPN); lac-pat-1, lac-pat-2, ips-pat-1, `birthDate` 1..1 |
| `LACOrganization` | `name`, one `address` with ISO 3166 alpha-2 `country` (v3-Country2), org-2/org-3 |
| IPS profiles (Condition, AllergyIntolerance, MedicationStatement, Immunization, Procedure, Practitioner) | IPS `meta.profile`, mandatory elements, `data-absent-reason` for unknown dates, `absent-unknown-uv-ips` codes for "no known …" |
| `LACBundleTransactionMHD` (ITI-65) | Transaction with `LACList` (SubmissionSet: `ihe-sourceId`, uniqueId, entryUUID, `current`/`working`), `LACDocReference` (2.25 OID masterIdentifier, `attachment.url` → document), the `LACBundleIPS` and the `LACPatient` (conditional create by passport). Closed slicing is validated |
| Consumer (ITI-67 / ITI-68) | Find DocumentReference by `patient.identifier` and retrieve the Bundle |

The built-in validator ([app/validation/validator.py](app/validation/validator.py)) enforces these business
rules quickly and without dependencies. It does **not** replace the official HL7 validator with the
`racsel.org#0.2.1` package (see "Official validation").

## Architecture

```
app/
  constants.py          Canonical URLs, section LOINC codes, country OIDs, value sets
  schemas.py            Input model (simple JSON, validated with Pydantic)
  builders/
    resources.py        Patient, Organization, Practitioner and IPS clinical resources
    ips.py              Composition + document Bundle (LACBundleIPS)
    mhd.py              ITI-65 transaction (LACBundleTransactionMHD)
    narrative.py        XHTML section narrative
  validation/validator.py  RACSEL/IPS/MHD rules -> OperationOutcome
  fhir/gateway.py       FHIR server: in-memory (default) or HTTP (any FHIR R4 server)
  service.py            Use cases
  main.py               REST API
```

## Running

```bash
docker compose up --build            # API at http://localhost:8000  (Swagger: /docs)
docker compose run --rm api python -m pytest -q
```

## API

| Method | Path | Description |
|---|---|---|
| POST | `/ips/$generate` | Simple JSON → validated `LACBundleIPS` |
| POST | `/ips/$validate` | Document Bundle or ITI-65 transaction → `OperationOutcome` (422 on errors) |
| POST | `/mhd/$build-iti65` | Simple JSON or document → ITI-65 transaction (not sent) |
| POST | `/mhd/iti-65` | Publishes (simple JSON, document or transaction) to the FHIR server |
| GET | `/mhd/DocumentReference?patient.identifier=system\|value` | ITI-67 |
| GET | `/mhd/Bundle/{id}` | ITI-68 |
| GET | `/ips?patient.identifier=system\|value` | Latest IPS for the patient |

Example:

```bash
curl -X POST localhost:8000/ips/\$generate -H "Content-Type: application/json" -d @examples/ips_request.json
curl -X POST localhost:8000/mhd/iti-65     -H "Content-Type: application/json" -d @examples/ips_request.json
curl "localhost:8000/ips?patient.identifier=urn:oid:2.16.858|C1234567"
```

### Input JSON rules

- `patient.passport` and at least one `patient.national_ids` entry are required (enforced by `LACPatient`).
  If `system` is omitted, the country OID `urn:oid:2.16.<ISO numeric>` is used (e.g. UY → `urn:oid:2.16.858`).
  **Set each country's/registry's real OID** via `system`.
- Code `system` accepts aliases: `snomed`, `loinc`, `icd10`, `icd11`, `atc`, `edqm`, `ucum`.
- Clinical lists: omitted/`null` = "no information" (`emptyReason=unavailable` for required sections);
  `[]` for an optional section includes it empty; `no_known_allergies|medications|problems: true`
  states explicitly that there are none (IPS `absent-unknown` codes).
- Dates: `YYYY`, `YYYY-MM`, `YYYY-MM-DD` or a dateTime with time zone.

## FHIR server integration

An **in-memory** FHIR server is used by default (data is lost on restart). To use a real one, just set the
URL — no code changes needed:

```bash
# Local HAPI FHIR included in docker compose
IPS_FHIR_SERVER_URL=http://hapi:8080/fhir docker compose --profile fhir up --build
```

Variables (see [.env.example](.env.example)): `IPS_FHIR_SERVER_URL`, `IPS_FHIR_SERVER_TOKEN` (Bearer),
`IPS_FHIR_SERVER_TIMEOUT`, `IPS_SOURCE_ID` (Document Source OID), `IPS_FORMAT_CODE`.

Server requirements: FHIR R4 transactions, chained search `DocumentReference?patient.identifier=` and
`ifNoneExist` (conditional create). Integration with a real server **has not been tested yet**.

## Official validation

For full conformance against the StructureDefinitions, validate the output with the HL7 validator:

```bash
java -jar validator_cli.jar ips.json -version 4.0.1 -ig racsel.org#0.2.1
```

## Notes on the guide

- The guide is a **draft (0.2.1)**. Some published examples use `urn:oid.2.16…` (a dot instead of a colon),
  which breaks the guide's own lac-pat-2 rule; this system enforces the rule as written.
- `DocumentReference.content.format` uses `urn:ihe:iti:xds-sd:text:2008`, as in the RACSEL examples; change it
  with `IPS_FORMAT_CODE`.
- Not implemented yet: ICVP profiles (`LACCompositionICVP`), Cross-Border Consultation (`LACCompositionIT`,
  `LACServiceRequestIT`) and Medication Overview (`LACCompositionMeOw`), nor the IPS results, vital signs,
  devices, etc. sections (the validator already recognizes their LOINC codes).
