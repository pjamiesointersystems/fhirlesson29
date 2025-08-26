# facade1.py
"""
FHIR Facade v1 (using fhir.resources) with modern typing:
- /health : service health
- /LP     : legacy patient JSON (no FHIR transform)
- /Patient: FHIR R4 Bundle (searchset) built from legacy table using fhir.resources
- /Patient/{id}: FHIR Patient read by LegacyPatientID using fhir.resources

Run:
  python facade1.py
"""

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from typing import Any, Optional
from datetime import date, datetime
import iris
import sys
import uvicorn
from fastapi.encoders import jsonable_encoder

# ---- FHIR models (fhir.resources) ----
from fhir.resources.patient import Patient
from fhir.resources.bundle import Bundle, BundleEntry, BundleLink
from fhir.resources.humanname import HumanName
from fhir.resources.identifier import Identifier
from fhir.resources.address import Address
from fhir.resources.contactpoint import ContactPoint

# ---- IRIS connection details ----
HOST = "localhost"
PORT = 1972
NAMESPACE = "DEMO"
USERNAME = "_system"
PASSWORD = "ISCDEMO"

# Fully-qualified table name (schema.table)
TABLE_NAME = "Demo.DemoPatients"

app = FastAPI(title="FHIR Facade v1 (fhir.resources + modern typing)")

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
        # Accept 'YYYY-MM-DD' (first 10 chars if timestamp comes through)
        return date.fromisoformat(d[:10])
    return None

def to_fhir_patient(row: dict[str, Any]) -> Patient:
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

    # Use the normal initializer for validation & correct typing
    return Patient(
        id=pid,
        identifier=identifiers or None,
        name=names,
        gender=map_gender(row.get("Sex")),
        birthDate=birth_date_dt,                 # <-- now a datetime.date (or None)
        address=addresses,
        telecom=telecom or None,
    )



def build_search_sql(
    identifier: Optional[str],
    family: Optional[str],
    given: Optional[str],
) -> tuple[str, list[Any]]:
    """
    Build a WHERE clause for simple Patient search:
      identifier -> MRN exact match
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
        where.append("MRN = ?")
        params.append(identifier)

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

def fhir_to_json(resource: Any) -> dict[str, Any]:
    """
    Serialize a fhir.resources object to dict in a way that works with
    both Pydantic v1 (.dict) and v2 (.model_dump).
    """
    if hasattr(resource, "model_dump"):
        return resource.model_dump(by_alias=True, exclude_none=True)  # Pydantic v2
    return resource.dict(by_alias=True, exclude_none=True)            # Pydantic v1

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
    base_sql = f"""
        SELECT LegacyPatientID, MRN, FirstName, LastName, DateOfBirth, Sex,
               AddressLine1, City, State, PostalCode, Phone, CreatedAt
        FROM {TABLE_NAME}
        ORDER BY LegacyPatientID
    """
    params: list[Any] = []
    if limit is not None:
        if limit <= 0:
            raise HTTPException(status_code=400, detail="limit must be > 0")
        base_sql += " LIMIT ?"
        params.append(limit)
        if offset is not None:
            if offset < 0:
                raise HTTPException(status_code=400, detail="offset must be >= 0")
            base_sql += " OFFSET ?"
            params.append(offset)

    try:
        conn = get_conn()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"IRIS connection error: {e}")

    try:
        cur = conn.cursor()
        cur.execute(base_sql, tuple(params))
        rows = cur.fetchall()
        columns = [
            "LegacyPatientID","MRN","FirstName","LastName","DateOfBirth","Sex",
            "AddressLine1","City","State","PostalCode","Phone","CreatedAt"
        ]
        data = [row_to_dict(columns, r) for r in rows]
        return JSONResponse(content=data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query error: {e}")
    finally:
        try:
            cur.close()
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass


@app.get("/Patient")
def search_patient(
    identifier: Optional[str] = Query(None, description="MRN exact match"),
    family: Optional[str] = Query(None, description="Family/LastName contains"),
    given: Optional[str] = Query(None, description="Given/FirstName contains"),
    _count: Optional[int] = Query(10, ge=1, le=100, description="Page size"),
    offset: Optional[int] = Query(0, ge=0, description="Offset for paging"),
):
    """
    Minimal FHIR R4 Patient search -> returns a Bundle(type=searchset).
    """
    sql, params = build_search_sql(identifier, family, given)
    sql += " LIMIT ? OFFSET ?"
    params.extend([_count, offset])

    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(sql, tuple(params))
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
            total=len(patients),  # page count (demo)
            link=[BundleLink(relation="self", url=self_url)],
            entry=entries or None,
        )
        bundle_dict = fhir_to_json(bundle)
        return JSONResponse(content=jsonable_encoder(bundle_dict))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query error: {e}")
    finally:
        try: cur.close()
        except Exception: pass
        try: conn.close()
        except Exception: pass

@app.get("/Patient/{id}")
def read_patient(id: str):
    """Minimal FHIR Patient read by LegacyPatientID."""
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
            raise HTTPException(status_code=404, detail="Patient not found")
        columns = [
            "LegacyPatientID","MRN","FirstName","LastName","DateOfBirth","Sex",
            "AddressLine1","City","State","PostalCode","Phone","CreatedAt"
        ]
        patient = to_fhir_patient(row_to_dict(columns, row))
        patient_dict = fhir_to_json(patient)
        return JSONResponse(content=jsonable_encoder(patient_dict))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query error: {e}")
    finally:
        try: cur.close()
        except Exception: pass
        try: conn.close()
        except Exception: pass

if __name__ == "__main__":
    uvicorn.run(
        "facade1:app",
        host="127.0.0.1",
        port=8888,
        reload=False,
        workers=1,
    )