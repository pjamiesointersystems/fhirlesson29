# lp_server.py
"""
FastAPI server that exposes a raw legacy-patient list (no FHIR transform)
from InterSystems IRIS for Health.

Endpoint:
  GET http://127.0.0.1:8888/LP
    -> JSON array of patients from table DemoPatients

Connection:
  host: localhost
  port: 1972
  namespace: DEMO
  username: _system
  password: ISCDEMO

Requires:
  pip install fastapi uvicorn intersystems-iris
Run:
  python lp_server.py
"""

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from typing import List, Dict, Any, Optional
import iris
import sys
import uvicorn
# ---- IRIS connection details (edit if needed) ----
HOST = "localhost"
PORT = 1972
NAMESPACE = "DEMO"
USERNAME = "_system"
PASSWORD = "ISCDEMO"

TABLE_NAME = "Demo.DemoPatients"

app = FastAPI(title="Legacy Patient API (No FHIR Transform)")

def get_conn():
    """Create a new DB-API connection to IRIS."""
    connection_string = f"{HOST}:{PORT}/{NAMESPACE}"
    print(f"Connecting to IRIS: {HOST}:{PORT}/{NAMESPACE}...")

    try:
        conn = iris.connect(connection_string, USERNAME, PASSWORD)
        return conn
    except Exception as e:
        print("ERROR: Could not connect to InterSystems IRIS.")
        print(e)
        sys.exit(1)
        return None


def row_to_dict(columns: List[str], row: tuple) -> Dict[str, Any]:
    """Convert a DB row to a JSON-serializable dict (dates -> ISO strings)."""
    out = {}
    for col, val in zip(columns, row):
        if hasattr(val, "isoformat"):
            out[col] = val.isoformat()
        else:
            out[col] = val
    return out

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/LP")
def list_legacy_patients(limit: Optional[int] = None, offset: Optional[int] = None):
    """
    Return raw legacy patients as JSON (no FHIR transform).
    Optional query params: ?limit=, ?offset=
    """
    # Base query
    base_sql = f"""
        SELECT LegacyPatientID, MRN, FirstName, LastName, DateOfBirth, Sex,
               AddressLine1, City, State, PostalCode, Phone, CreatedAt
        FROM {TABLE_NAME}
        ORDER BY LegacyPatientID
    """
    # Add optional pagination (simple)
    params: list = []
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

if __name__ == "__main__":
    
    uvicorn.run(
        "lp_server:app",
        host="127.0.0.1",
        port=8888,
        reload=False,
        workers=1,
    )