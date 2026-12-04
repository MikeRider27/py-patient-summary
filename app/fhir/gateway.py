"""FHIR server abstraction.

* ``InMemoryFhirGateway``: built-in MHD Document Recipient/Responder used until
  a real FHIR server is connected (and in tests).
* ``HttpFhirGateway``: any FHIR R4 server (HAPI, Azure, GCP, Aidbox...) selected
  by setting ``IPS_FHIR_SERVER_URL``.
"""

from __future__ import annotations

import copy
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Protocol

import httpx


class FhirServerError(Exception):
    def __init__(self, status_code: int, outcome: dict | None, message: str = "") -> None:
        super().__init__(message or f"FHIR server returned {status_code}")
        self.status_code = status_code
        self.outcome = outcome or {
            "resourceType": "OperationOutcome",
            "issue": [{"severity": "error", "code": "exception", "diagnostics": message or str(status_code)}],
        }


class FhirGateway(Protocol):
    def transaction(self, bundle: dict) -> dict: ...

    def read(self, resource_type: str, rid: str) -> dict | None: ...

    def search(self, resource_type: str, params: dict[str, str]) -> dict: ...

    def read_url(self, url: str) -> dict | None: ...


def _searchset(resources: list[dict], base: str = "") -> dict:
    return {
        "resourceType": "Bundle",
        "type": "searchset",
        "total": len(resources),
        "entry": [
            {"fullUrl": f"{base}{r['resourceType']}/{r['id']}", "resource": r, "search": {"mode": "match"}}
            for r in resources
        ],
    }


def _token_match(identifiers: list[dict], token: str) -> bool:
    system, _, value = token.rpartition("|") if "|" in token else ("", "", token)
    return any(
        (not system or i.get("system") == system) and i.get("value") == value for i in identifiers or []
    )


class InMemoryFhirGateway:
    """Minimal FHIR transaction processor sufficient for ITI-65 / ITI-67 / ITI-68."""

    def __init__(self) -> None:
        self._store: dict[str, dict[str, dict]] = {}
        self._lock = threading.Lock()

    # -- helpers ---------------------------------------------------------------
    def _put(self, resource: dict) -> None:
        resource.setdefault("meta", {})
        resource["meta"]["versionId"] = "1"
        resource["meta"]["lastUpdated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._store.setdefault(resource["resourceType"], {})[resource["id"]] = resource

    def _find_conditional(self, resource_type: str, query: str) -> dict | None:
        params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
        matches = self.search(resource_type, params)["entry"]
        return matches[0]["resource"] if len(matches) == 1 else None

    @staticmethod
    def _rewrite(node: Any, mapping: dict[str, str]) -> Any:
        if isinstance(node, dict):
            if node.get("resourceType") == "Bundle" and node.get("type") == "document":
                return node  # documents are stored as-is (self-contained)
            return {
                k: (mapping.get(v, v) if k == "reference" and isinstance(v, str) else InMemoryFhirGateway._rewrite(v, mapping))
                for k, v in node.items()
            }
        if isinstance(node, list):
            return [InMemoryFhirGateway._rewrite(v, mapping) for v in node]
        return node

    # -- FHIR interactions -------------------------------------------------------
    def transaction(self, bundle: dict) -> dict:
        if bundle.get("type") != "transaction":
            raise FhirServerError(400, None, "Bundle.type must be transaction")
        with self._lock:
            mapping: dict[str, str] = {}
            plan: list[tuple[dict, str, str]] = []  # (resource, id, status)
            for e in bundle.get("entry", []):
                res = copy.deepcopy(e["resource"])
                req = e.get("request", {})
                rtype = res["resourceType"]
                existing = None
                if req.get("ifNoneExist"):
                    existing = self._find_conditional(rtype, req["ifNoneExist"])
                if existing:
                    rid, status = existing["id"], "200 OK"
                    res = None
                elif req.get("method") == "PUT" and "/" in req.get("url", ""):
                    rid, status = req["url"].split("/", 1)[1].split("?")[0], "201 Created"
                else:
                    rid, status = str(uuid.uuid4()), "201 Created"
                if e.get("fullUrl"):
                    mapping[e["fullUrl"]] = f"{rtype}/{rid}"
                plan.append((res, f"{rtype}/{rid}", status))

            responses = []
            for res, location, status in plan:
                if res is not None:
                    res = self._rewrite(res, mapping)
                    res["id"] = location.split("/", 1)[1]
                    if res["resourceType"] == "DocumentReference":  # MHD recipient: point to stored doc
                        for c in res.get("content", []):
                            att = c.get("attachment", {})
                            if att.get("url") in mapping:
                                att["url"] = mapping[att["url"]]
                    self._put(res)
                responses.append({"response": {"status": status, "location": f"{location}/_history/1"}})
        return {"resourceType": "Bundle", "type": "transaction-response", "entry": responses}

    def read(self, resource_type: str, rid: str) -> dict | None:
        return copy.deepcopy(self._store.get(resource_type, {}).get(rid))

    def read_url(self, url: str) -> dict | None:
        parts = url.rstrip("/").split("/")
        return self.read(parts[-2], parts[-1]) if len(parts) >= 2 else None

    def search(self, resource_type: str, params: dict[str, str]) -> dict:
        items = list(self._store.get(resource_type, {}).values())
        for key, val in params.items():
            if key in ("_sort", "_count"):
                continue
            if key == "identifier":
                items = [r for r in items if _token_match(r.get("identifier", []), val)]
            elif key == "_id":
                items = [r for r in items if r["id"] == val]
            elif key == "status":
                items = [r for r in items if r.get("status") == val]
            elif key == "patient" or key == "subject":
                items = [r for r in items if (r.get("subject") or {}).get("reference") == val]
            elif key in ("patient.identifier", "subject.identifier"):
                patients = {
                    f"Patient/{p['id']}"
                    for p in self._store.get("Patient", {}).values()
                    if _token_match(p.get("identifier", []), val)
                }
                items = [r for r in items if (r.get("subject") or {}).get("reference") in patients]
            else:
                raise FhirServerError(400, None, f"Unsupported search parameter: {key}")
        if params.get("_sort") in ("-date", "date"):
            items.sort(key=lambda r: r.get("date", ""), reverse=params["_sort"].startswith("-"))
        if params.get("_count"):
            items = items[: int(params["_count"])]
        return _searchset([copy.deepcopy(r) for r in items])


class HttpFhirGateway:
    """Talks to a real FHIR R4 server over REST."""

    def __init__(self, base_url: str, timeout: float = 30.0, headers: dict[str, str] | None = None) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"Accept": "application/fhir+json", "Content-Type": "application/fhir+json", **(headers or {})},
        )

    def _handle(self, resp: httpx.Response) -> dict:
        if resp.status_code >= 400:
            try:
                body = resp.json()
            except ValueError:
                body = None
            outcome = body if isinstance(body, dict) and body.get("resourceType") == "OperationOutcome" else None
            raise FhirServerError(resp.status_code, outcome, resp.text[:500])
        return resp.json()

    def transaction(self, bundle: dict) -> dict:
        return self._handle(self.client.post("", json=bundle))

    def read(self, resource_type: str, rid: str) -> dict | None:
        resp = self.client.get(f"{resource_type}/{rid}")
        return None if resp.status_code in (404, 410) else self._handle(resp)

    def read_url(self, url: str) -> dict | None:
        resp = self.client.get(url)  # relative (Type/id) or absolute URL
        return None if resp.status_code in (404, 410) else self._handle(resp)

    def search(self, resource_type: str, params: dict[str, str]) -> dict:
        return self._handle(self.client.get(resource_type, params=params))
