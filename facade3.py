# facade3.py
"""
FHIR Facade v3:
- Adds Redis caching (TTL 300s) to facade2.py behavior.
- /health : service health
- /LP     : legacy patient JSON (no FHIR transform)  [CACHED]
- /Patient: FHIR R4 search (limited params)          [CACHED]
- /Patient/{id}: FHIR Patient read                   [CACHED]
- Unsupported search params -> FHIR OperationOutcome("not-supported")

Run:
  python facade3.py
"""

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from typing import Any, Optional
from datetime import date, datetime
import iris
import sys
import uvicorn
import os
import json
import hashlib
import logging

# ---- Redis ----
from redis import Redis
from redis.exceptions import RedisError

# ---- FHIR models (fhir.resources) ----
from fhir.resources.patient import Patient
from fhir.resources.bundle import Bundle, BundleEntry, BundleLink
from fhir.resources.humanname import HumanName
from fhir.resources.identifier import Identifier
from fhir.resources.address import Address
from fhir.resources.contactpoint import ContactPoint
from fhir.resources.operationoutcome import OperationOutcome, OperationOutcomeIssue
from fhir.resources.codeableconcept import CodeableConcept
from fhir.resources.coding import Coding
from contextlib import asynccontextmanager

# ---- IRIS connection details ----
HOST = "localhost"
PORT = 1972
NAMESPACE = "DEMO"
USERNAME = "_system"
PASSWORD = "ISCDEMO"

TABLE_NAME = "Demo.DemoPatients"


# ---- Redis config ----
REDIS_URL = "redis://127.0.0.1:6379/0"
CACHE_TTL_SECONDS = 300  # 5 minutes

# Supported Patient search parameters for this demo facade
SUPPORTED_PATIENT_PARAMS = {"identifier", "family", "given", "_count", "offset"}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("facade3")


# ---------------- Redis helpers ----------------

def init_redis() -> Optional[Redis]:
    try:
        rc = Redis.from_url(REDIS_URL, decode_responses=False)  # store bytes
        # Ping to confirm connectivity
        rc.ping()
        print(f"[Redis] Connected: {REDIS_URL}")
        logger.info(f"[Redis] Connected: {REDIS_URL}")
        return rc
    except RedisError as e:
        print(f"[Redis] WARNING: Could not connect to Redis at {REDIS_URL}: {e}")
        logger.info(f"[Redis] WARNING: Could not connect to Redis at {REDIS_URL}: {e}")
        return None

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup logic
    global redis_client
    redis_client = init_redis()
    yield
    # Shutdown logic
    if redis_client:
        try:
            redis_client.close()
            print("[Redis] Closed connection")
            logger.info(f"[Redis] Closed connection")
        except Exception:
            pass

app = FastAPI(
    title="FHIR Facade Demo",
    version="1.0.0",
    description="""
Simple FHIR Facade that:
- exposes raw legacy data at **/LP**
- uses redis for caching
- exposes minimal FHIR **Patient** at **/Patient** and **/Patient/{id}**
- returns **OperationOutcome** for unsupported searches
""",
    contact={"name": "Patrick W. Jamieson, M.D.", "email": "patrick.jamieson@intersystems.com"},
    license_info={"name": "MIT"},
    lifespan=lifespan
)



redis_client: Optional[Redis] = None

def cache_key_for_request(path: str, params: dict[str, Any]) -> str:
    """
    Build a stable cache key from path + sorted query params.
    """
    # Normalize parameters (sort keys; stringify values)
    normalized = "&".join(f"{k}={params[k]}" for k in sorted(params.keys()))
    base = f"{path}?{normalized}"
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()
    return f"facade3:{digest}"



def cache_get(key: str) -> Optional[bytes]:
    if not redis_client:
        return None
    try:
        val = redis_client.get(key)  # bytes | None
        if val is not None:
            logger.info(f"[Cache HIT:get] key={key} bytes={len(val)}")
        else:
            logger.info(f"[Cache MISS:get] key={key}")
        return val
    except RedisError as e:
        logger.warning(f"[Redis] GET failed for key {key}: {e}")
        return None


def cache_set(key: str, value: bytes, ttl: int = CACHE_TTL_SECONDS) -> None:
    if not redis_client:
        return
    try:
        redis_client.setex(key, ttl, value)
        logger.info(f"[Cache SET] key={key} ttl={ttl}s bytes={len(value)}")
    except RedisError as e:
        logger.warning(f"[Redis] SETEX failed for key {key}: {e}")



# ---------------- DB / FHIR utils ----------------

def get_conn():
    """Create a new connection to IRIS using the 'iris' module."""
    connection_string = f"{HOST}:{PORT}/{NAMESPACE}"
    print(f"[IRIS] Connecting: {connection_string} as {USERNAME}")
    try:
        return iris.connect(connection_string, USERNAME, PASSWORD)
    except Exception as e:
        print("ERROR: Could not connect to InterSystems IRIS.")
        print(e)
        sys.exit(1)

def row_to_dict(columns: list[str], row: tuple) -> dict[str, Any]:
    """Convert a DB row to JSON-serializable dict; dates -> ISO 8601."""
    out: dict[str, Any] = {}
    for col, val in zip(columns, row):
        if isinstance(val, (date, datetime)):
            out[col] = val.isoformat()
        else:
            out[col] = val
    return out

def map_gender(sex: Optional[str]) -> Optional[str]:
    if not sex:
        return None
    s = sex.strip().upper()
    if s == "M":
        return "male"
    if s == "F":
        return "female"
    return "unknown"

def parse_birth_date(d: Any) -> Optional[date]:
    if d is None:
        return None
    if isinstance(d, date) and not isinstance(d, datetime):
        return d
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, str):
        # Accept 'YYYY-MM-DD' (slice to 10 if timestamp present)
        return date.fromisoformat(d[:10])
    return None

def to_fhir_patient(row: dict[str, Any]) -> Patient:
    """Build a fhir.resources.Patient from a legacy row (strict init)."""
    pid = str(row["LegacyPatientID"])
    mrn = row.get("MRN")
    given = row.get("FirstName")
    family = row.get("LastName")
    birth_date_dt = parse_birth_date(row.get("DateOfBirth"))

    identifiers: list[Identifier] = []
    if mrn:
        identifiers.append(Identifier(system="urn:legacy:mrn", value=str(mrn)))

    names: list[HumanName] = [
        HumanName(use="official", family=family, given=[given] if given else [])
    ]

    addresses: list[Address] = [
        Address(
            use="home",
            line=[row.get("AddressLine1")] if row.get("AddressLine1") else None,
            city=row.get("City"),
            state=row.get("State"),
            postalCode=row.get("PostalCode"),
        )
    ]

    telecom: list[ContactPoint] = []
    if row.get("Phone"):
        telecom.append(ContactPoint(system="phone", value=row["Phone"], use="home"))

    return Patient(
        id=pid,
        identifier=identifiers or None,
        name=names,
        gender=map_gender(row.get("Sex")),
        birthDate=birth_date_dt,       # datetime.date | None
        address=addresses,
        telecom=telecom or None,
    )

def build_search_sql(
    identifier: Optional[str],
    family: Optional[str],
    given: Optional[str],
) -> tuple[str, list[Any]]:
    """
    Build WHERE clause for simple Patient search:
      identifier -> MRN exact match (accepts system|value, uses value)
      family     -> LastName LIKE
      given      -> FirstName LIKE
    """
    base = f"""
        SELECT LegacyPatientID, MRN, FirstName, LastName, DateOfBirth, Sex,
               AddressLine1, City, State, PostalCode, Phone, CreatedAt
        FROM {TABLE_NAME}
    """
    where: list[str] = []
    params: list[Any] = []

    if identifier:
        # Allow "system|value" form; use only the value part for this demo
        ident_value = identifier.split("|", 1)[-1]
        where.append("MRN = ?")
        params.append(ident_value)

    if family:
        where.append("UPPER(LastName) LIKE ?")
        params.append(f"%{family.upper()}%")

    if given:
        where.append("UPPER(FirstName) LIKE ?")
        params.append(f"%{given.upper()}%")

    if where:
        base += " WHERE " + " AND ".join(where)

    base += " ORDER BY LegacyPatientID"
    return base, params

def make_operation_outcome(
    diagnostics: str,
    code: str = "not-supported",
    severity: str = "error",
    details_code: Optional[str] = None,
    details_text: Optional[str] = None,
) -> OperationOutcome:
    """Build a FHIR OperationOutcome (default: not-supported error)."""
    details = None
    if details_code or details_text:
        details = CodeableConcept(
            coding=[Coding(system="http://terminology.hl7.org/CodeSystem/operation-outcome", code=details_code)] if details_code else None,
            text=details_text,
        )
    issue = OperationOutcomeIssue(
        severity=severity,
        code=code,
        details=details,
        diagnostics=diagnostics,
    )
    return OperationOutcome(issue=[issue])

def fhir_response(resource) -> Response:
    """Return a FHIR resource as JSON with the correct media type."""
    if hasattr(resource, "model_dump_json"):
        js = resource.model_dump_json(by_alias=True, exclude_none=True)  # Pydantic v2
    else:
        js = resource.json(by_alias=True, exclude_none=True)             # Pydantic v1
    return Response(content=js, media_type="application/fhir+json")

def reject_unsupported_params(request: Request, allowed: set[str]) -> OperationOutcome | None:
    """If any query parameter is not allowed, return an OperationOutcome; else None."""
    keys = set(request.query_params.keys())
    unsupported = sorted(k for k in keys if k not in allowed)
    if unsupported:
        diag = (
            "One or more search parameters are not supported by this facade. "
            f"Unsupported: {', '.join(unsupported)}. "
            f"Supported: {', '.join(sorted(allowed))}."
        )
        return make_operation_outcome(
            diagnostics=diag,
            code="not-supported",
            severity="error",
            details_code="not-supported",
            details_text="This search parameter is not supported by the server."
        )
    return None


# ---------------- Endpoints ----------------

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/LP")
def list_legacy_patients(limit: Optional[int] = None, offset: Optional[int] = None):
    """
    Return raw legacy patients as JSON (no FHIR transform).
    Optional query params: ?limit=, ?offset=
    """
    # Build cache key
    params = {}
    if limit is not None:
        params["limit"] = limit
    if offset is not None:
        params["offset"] = offset
    key = cache_key_for_request("/LP", params)

    # Try cache
    cached = cache_get(key)
    if cached:
        return Response(content=cached, media_type="application/json")

    # Live query
    base_sql = f"""
        SELECT LegacyPatientID, MRN, FirstName, LastName, DateOfBirth, Sex,
               AddressLine1, City, State, PostalCode, Phone, CreatedAt
        FROM {TABLE_NAME}
        ORDER BY LegacyPatientID
    """
    sql_params: list[Any] = []
    if limit is not None:
        if limit <= 0:
            raise HTTPException(status_code=400, detail="limit must be > 0")
        base_sql += " LIMIT ?"
        sql_params.append(limit)
        if offset is not None:
            if offset < 0:
                raise HTTPException(status_code=400, detail="offset must be >= 0")
            base_sql += " OFFSET ?"
            sql_params.append(offset)

    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(base_sql, tuple(sql_params))
        rows = cur.fetchall()
        columns = [
            "LegacyPatientID","MRN","FirstName","LastName","DateOfBirth","Sex",
            "AddressLine1","City","State","PostalCode","Phone","CreatedAt"
        ]
        data = [row_to_dict(columns, r) for r in rows]
        # Serialize once and cache the JSON bytes
        js = json.dumps(jsonable_encoder(data)).encode("utf-8")
        cache_set(key, js)
        return Response(content=js, media_type="application/json")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query error: {e}")
    finally:
        try: cur.close()
        except Exception: pass
        try: conn.close()
        except Exception: pass

@app.get("/Patient")
def search_patient(
    request: Request,
    identifier: Optional[str] = Query(None, description="MRN exact match (system|value also accepted)"),
    family: Optional[str] = Query(None, description="Family/LastName contains"),
    given: Optional[str] = Query(None, description="Given/FirstName contains"),
    _count: Optional[int] = Query(10, ge=1, le=100, description="Page size"),
    offset: Optional[int] = Query(0, ge=0, description="Offset for paging"),
):
    """
    Minimal FHIR R4 Patient search -> returns a Bundle(type=searchset).
    Unsupported search params yield OperationOutcome('not-supported').
    CACHED by (path + query params) for 5 minutes.
    """
    # Reject unsupported params first
    oo = reject_unsupported_params(request, SUPPORTED_PATIENT_PARAMS)
    if oo:
        return fhir_response(oo)  # You could return 400 instead if desired

    # Build cache key
    params = dict(request.query_params)
    key = cache_key_for_request("/Patient", params)

    # Try cache
    cached = cache_get(key)
    if cached:
        logger.info(f"[Cache HIT] /Patient {dict(request.query_params)}")
        return Response(content=cached, media_type="application/fhir+json")

    # Live query
    sql, sql_params = build_search_sql(identifier, family, given)
    sql += " LIMIT ? OFFSET ?"
    sql_params.extend([_count, offset])

    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(sql, tuple(sql_params))
        rows = cur.fetchall()
        columns = [
            "LegacyPatientID","MRN","FirstName","LastName","DateOfBirth","Sex",
            "AddressLine1","City","State","PostalCode","Phone","CreatedAt"
        ]
        patients: list[Patient] = [to_fhir_patient(row_to_dict(columns, r)) for r in rows]

        base_url = "http://127.0.0.1:8888/Patient"
        query_parts: list[str] = []
        if identifier: query_parts.append(f"identifier={identifier}")
        if family: query_parts.append(f"family={family}")
        if given: query_parts.append(f"given={given}")
        query_parts.append(f"_count={_count}")
        query_parts.append(f"offset={offset}")
        self_url = base_url + ("?" + "&".join(query_parts) if query_parts else "")

        entries: list[BundleEntry] = [
            BundleEntry(fullUrl=f"{base_url}/{p.id}", resource=p) for p in patients
        ]

        bundle = Bundle(
            type="searchset",
            total=len(patients),  # page count for demo
            link=[BundleLink(relation="self", url=self_url)],
            entry=entries or None,
        )

        # Serialize to JSON bytes, cache, return
        if hasattr(bundle, "model_dump_json"):
            js = bundle.model_dump_json(by_alias=True, exclude_none=True).encode("utf-8")
        else:
            js = bundle.json(by_alias=True, exclude_none=True).encode("utf-8")
        cache_set(key, js)
        return Response(content=js, media_type="application/fhir+json")
    except Exception as e:
        # OperationOutcome on server-side error (not cached)
        oo_err = make_operation_outcome(
            diagnostics=f"Query error: {e}",
            code="exception",
            severity="error",
            details_code="exception",
            details_text="An unexpected error occurred while processing the request."
        )
        return Response(status_code=500, content=oo_err.model_dump_json(by_alias=True, exclude_none=True), media_type="application/fhir+json")
    finally:
        try: cur.close()
        except Exception: pass
        try: conn.close()
        except Exception: pass

@app.get("/Patient/{id}")
def read_patient(id: str):
    """Minimal FHIR Patient read by LegacyPatientID. CACHED per id for 5 minutes."""
    key = cache_key_for_request("/Patient/{id}", {"id": id})

    # Try cache
    cached = cache_get(key)
    if cached:
        return Response(content=cached, media_type="application/fhir+json")

    # Live query
    sql = f"""
        SELECT LegacyPatientID, MRN, FirstName, LastName, DateOfBirth, Sex,
               AddressLine1, City, State, PostalCode, Phone, CreatedAt
        FROM {TABLE_NAME}
        WHERE LegacyPatientID = ?
    """
    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(sql, (id,))
        row = cur.fetchone()
        if not row:
            oo_nf = make_operation_outcome(
                diagnostics=f"Patient with id '{id}' was not found.",
                code="not-found",
                severity="error",
                details_code="not-found",
                details_text="The requested resource was not found."
            )
            # Don't cache not-found
            return Response(status_code=404, content=oo_nf.model_dump_json(by_alias=True, exclude_none=True), media_type="application/fhir+json")

        columns = [
            "LegacyPatientID","MRN","FirstName","LastName","DateOfBirth","Sex",
            "AddressLine1","City","State","PostalCode","Phone","CreatedAt"
        ]
        patient = to_fhir_patient(row_to_dict(columns, row))

        # Serialize to JSON bytes, cache, return
        if hasattr(patient, "model_dump_json"):
            js = patient.model_dump_json(by_alias=True, exclude_none=True).encode("utf-8")
        else:
            js = patient.json(by_alias=True, exclude_none=True).encode("utf-8")
        cache_set(key, js)
        return Response(content=js, media_type="application/fhir+json")
    except Exception as e:
        oo_err = make_operation_outcome(
            diagnostics=f"Query error: {e}",
            code="exception",
            severity="error",
            details_code="exception",
            details_text="An unexpected error occurred while processing the request."
        )
        return Response(status_code=500, content=oo_err.model_dump_json(by_alias=True, exclude_none=True), media_type="application/fhir+json")
    finally:
        try: cur.close()
        except Exception: pass
        try: conn.close()
        except Exception: pass

if __name__ == "__main__":
    uvicorn.run(
        "facade3:app",
        host="127.0.0.1",
        port=8888,
        reload=False,
        workers=1,
    )
