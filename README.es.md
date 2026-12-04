# py-patient-summary — IPS-LAC (RACSEL)

[English](README.md) | **Español**

Servicio en Python (FastAPI) que **genera, valida y publica Resúmenes Internacionales de Paciente (IPS)**
según la guía de implementación RACSEL / PH4H: <https://ig.racsel.org/>
(paquete `racsel.org#0.2.1`, FHIR R4 4.0.1, basada en IPS 2024Sep e IHE MHD 4.2.2).

## Qué cubre de la guía

| Artefacto RACSEL | Implementación |
|---|---|
| `LACBundleIPS` | Bundle `document`: `identifier` (system + value), `timestamp`, Composition primero (bdl-11), sin otra Composition (bdl-ips-1), un único Patient, `fullUrl` únicos y referencias autocontenidas |
| `LACCompositionIPS` | LOINC `60591-5`; `subject`, `custodian`, `author`, `date`, `title`; ≥3 secciones; obligatorias **Medicación 10160-0, Alergias 48765-2, Problemas 11450-4**; opcionales Inmunizaciones 11369-6, Procedimientos 47519-4, Antecedentes 11348-0; narrativa XHTML por sección; `emptyReason` (cmp-1 / ips-comp-1) |
| `LACPatient` | `identifier:international` (PPN, `use=official`, OID país `urn:oid:2.16.<ISO numérico>`) + `identifier:national` (v2-0203 excepto PPN); lac-pat-1, lac-pat-2, ips-pat-1, `birthDate` 1..1 |
| `LACOrganization` | `name`, una `address` con `country` ISO 3166 alfa-2 (v3-Country2), org-2/org-3 |
| Perfiles IPS (Condition, AllergyIntolerance, MedicationStatement, Immunization, Procedure, Practitioner) | `meta.profile` IPS, elementos obligatorios, `data-absent-reason` cuando la fecha es desconocida, códigos `absent-unknown-uv-ips` para "sin … conocidos" |
| `LACBundleTransactionMHD` (ITI-65) | Transacción con `LACList` (SubmissionSet: `ihe-sourceId`, uniqueId, entryUUID, `current`/`working`), `LACDocReference` (masterIdentifier OID 2.25, `attachment.url` → documento), el `LACBundleIPS` y el `LACPatient` (create condicional por pasaporte). Slicing cerrado validado |
| Consumo (ITI-67 / ITI-68) | Búsqueda de DocumentReference por `patient.identifier` y recuperación del Bundle |

El validador interno ([app/validation/validator.py](app/validation/validator.py)) aplica estas reglas
de negocio rápido y sin dependencias. **No reemplaza** al validador oficial de HL7 con el paquete
`racsel.org#0.2.1` (ver "Validación oficial").

## Arquitectura

```
app/
  constants.py          URLs canónicas, códigos LOINC de secciones, OIDs de países, value sets
  schemas.py            Modelo de entrada (JSON simple, validado con Pydantic)
  builders/
    resources.py        Patient, Organization, Practitioner y recursos clínicos IPS
    ips.py              Composition + Bundle documento (LACBundleIPS)
    mhd.py              Transacción ITI-65 (LACBundleTransactionMHD)
    narrative.py        Narrativa XHTML de las secciones
  validation/validator.py  Reglas RACSEL/IPS/MHD -> OperationOutcome
  fhir/gateway.py       Servidor FHIR: en memoria (por defecto) o HTTP (cualquier FHIR R4)
  service.py            Casos de uso
  main.py               API REST
```

## Ejecutar

```bash
docker compose up --build            # API en http://localhost:8010  (Swagger: /docs)
docker compose run --rm api python -m pytest -q
```

## API

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/ips/$generate` | JSON simple → `LACBundleIPS` validado |
| POST | `/ips/$validate` | Bundle documento o transacción ITI-65 → `OperationOutcome` (422 si hay errores) |
| POST | `/mhd/$build-iti65` | JSON simple o documento → transacción ITI-65 (sin enviarla) |
| POST | `/mhd/iti-65` | Publica (JSON simple, documento o transacción) en el servidor FHIR |
| GET | `/mhd/DocumentReference?patient.identifier=system\|value` | ITI-67 |
| GET | `/mhd/Bundle/{id}` | ITI-68 |
| GET | `/ips?patient.identifier=system\|value` | Último IPS del paciente |

Ejemplo:

```bash
curl -X POST localhost:8010/ips/\$generate -H "Content-Type: application/json" -d @examples/ips_request.json
curl -X POST localhost:8010/mhd/iti-65     -H "Content-Type: application/json" -d @examples/ips_request.json
curl "localhost:8010/ips?patient.identifier=urn:oid:2.16.858|C1234567"
```

### Reglas del JSON de entrada

- `patient.passport` y al menos un `patient.national_ids` son obligatorios (los exige `LACPatient`).
  Si no se da `system`, se usa el OID del país `urn:oid:2.16.<ISO numérico>` (p. ej. UY → `urn:oid:2.16.858`).
  **Configurad el OID real de cada país/registro** con `system`.
- `system` de los códigos acepta alias: `snomed`, `loinc`, `icd10`, `icd11`, `atc`, `edqm`, `ucum`.
- Listas clínicas: omitida/`null` = "sin información" (`emptyReason=unavailable` en las secciones
  obligatorias); `[]` en una sección opcional la incluye vacía; `no_known_allergies|medications|problems: true`
  declara explícitamente que no hay (códigos IPS `absent-unknown`).
- Fechas: `YYYY`, `YYYY-MM`, `YYYY-MM-DD` o dateTime con zona horaria.

## Integración con un servidor FHIR

Por defecto se usa un servidor FHIR **en memoria** (se pierde al reiniciar). Para usar uno real basta con
definir la URL; no hace falta cambiar código:

```bash
# HAPI FHIR local incluido en docker compose
IPS_FHIR_SERVER_URL=http://hapi:8080/fhir docker compose --profile fhir up --build
```

Variables (ver [.env.example](.env.example)): `IPS_FHIR_SERVER_URL`, `IPS_FHIR_SERVER_TOKEN` (Bearer),
`IPS_FHIR_SERVER_TIMEOUT`, `IPS_SOURCE_ID` (OID del Document Source), `IPS_FORMAT_CODE`.

Requisitos para el servidor: transacciones FHIR R4, búsqueda encadenada `DocumentReference?patient.identifier=`
y `ifNoneExist` (create condicional). La integración con un servidor real **aún no está probada**.

## Validación oficial

Para conformidad completa con los StructureDefinitions, validad la salida con el validador de HL7:

```bash
java -jar validator_cli.jar ips.json -version 4.0.1 -ig racsel.org#0.2.1
```

## Notas sobre la guía

- La guía está en **borrador (0.2.1)**. Algunos ejemplos publicados usan `urn:oid.2.16…` (punto en vez de
  dos puntos), lo que incumple su propia regla lac-pat-2; este sistema aplica la regla tal como está escrita.
- `DocumentReference.content.format` usa `urn:ihe:iti:xds-sd:text:2008` como los ejemplos RACSEL; se puede
  cambiar con `IPS_FORMAT_CODE`.
- Aún no implementado: perfiles ICVP (`LACCompositionICVP`), Interconsulta Transfronteriza (`LACCompositionIT`,
  `LACServiceRequestIT`) y Medication Overview (`LACCompositionMeOw`), ni las secciones IPS de resultados,
  signos vitales, dispositivos, etc. (el validador ya reconoce sus códigos LOINC).
