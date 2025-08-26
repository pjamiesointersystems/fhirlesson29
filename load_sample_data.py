"""
Load Sample Data into InterSystems IRIS
Requires:
  uv add intersystems-iris

Runs
  python load_sample_data.py
"""

import iris
from datetime import datetime
import sys

HOST = "localhost"
PORT = 1972
NAMESPACE = "DEMO"
USERNAME = "_system"
PASSWORD = "ISCDEMO"

TABLE_NAME = "Demo.DemoPatients"


CREATE_TABLE_SQL = f"""
CREATE TABLE {TABLE_NAME} (
  LegacyPatientID   VARCHAR(20) PRIMARY KEY,
  MRN               VARCHAR(20) NOT NULL,
  FirstName         VARCHAR(50) NOT NULL,
  LastName          VARCHAR(50) NOT NULL,
  DateOfBirth       DATE NOT NULL,
  Sex               VARCHAR(1) NOT NULL,
  AddressLine1      VARCHAR(100),
  City              VARCHAR(50),
  State             VARCHAR(2),
  PostalCode        VARCHAR(10),
  Phone             VARCHAR(20),
  CreatedAt         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""

# We let CreatedAt default, so it's not part of INSERT columns
INSERT_SQL = f"""
INSERT INTO {TABLE_NAME}
  (LegacyPatientID, MRN, FirstName, LastName, DateOfBirth, Sex,
   AddressLine1, City, State, PostalCode, Phone)
VALUES
  (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


SAMPLE_PATIENTS = [
    # LegacyPatientID, MRN, FirstName, LastName, DOB(YYYY-MM-DD), Sex,
    # Address1, City, State, Zip, Phone
    ("LP0001", "MRN1001", "Alice",   "Miller",   "1981-03-14", "F", "123 Maple St",     "Boston",      "MA", "02108", "617-555-0101"),
    ("LP0002", "MRN1002", "Brian",   "Nguyen",   "1975-11-02", "M", "45 Jefferson Ave", "Cambridge",   "MA", "02139", "617-555-0102"),
    ("LP0003", "MRN1003", "Carmen",  "Lopez",    "1990-07-22", "F", "9 Oak Street",     "Somerville",  "MA", "02143", "617-555-0103"),
    ("LP0004", "MRN1004", "David",   "O'Neil",   "1986-12-09", "M", "77 Beacon Rd",     "Newton",      "MA", "02458", "617-555-0104"),
    ("LP0005", "MRN1005", "Elena",   "Khan",     "1995-01-30", "F", "210 River Dr",     "Quincy",      "MA", "02169", "617-555-0105"),
    ("LP0006", "MRN1006", "Farid",   "Haddad",   "1979-05-18", "M", "6 Harbor Way",     "Salem",       "MA", "01970", "617-555-0106"),
    ("LP0007", "MRN1007", "Grace",   "Chen",     "1988-08-11", "F", "88 Elm St",        "Brookline",   "MA", "02445", "617-555-0107"),
    ("LP0008", "MRN1008", "Hector",  "Ramirez",  "1969-10-05", "M", "34 Pine Ave",      "Waltham",     "MA", "02451", "617-555-0108"),
    ("LP0009", "MRN1009", "Isabel",  "Garcia",   "2000-02-25", "F", "501 Main St",      "Medford",     "MA", "02155", "617-555-0109"),
    ("LP0010", "MRN1010", "Jamal",   "Brooks",   "1992-04-07", "M", "12 Cedar Ln",      "Everett",     "MA", "02149", "617-555-0110"),
]


def table_exists(cur, table_name: str) -> bool:
    """
    Return True if a table with the given name exists in the namespace (any schema).
    IRIS stores unquoted identifiers in uppercase in the catalog.
    """
    cur.execute("""
        SELECT 1
        FROM INFORMATION_SCHEMA.TABLES
        WHERE UPPER(TABLE_NAME) = ?
        """, (table_name.upper(),))
    return cur.fetchone() is not None


def ensure_table(cur):
    if table_exists(cur, TABLE_NAME):
        print(f"Table '{TABLE_NAME}' already exists. Skipping CREATE TABLE.")
        return
    print(f"Creating table: {TABLE_NAME}")
    cur.execute(CREATE_TABLE_SQL)


def insert_if_missing(cur, row_tuple):
    """
    Insert a single patient row if LegacyPatientID does not already exist.
    """
    legacy_id = row_tuple[0]
    cur.execute(f"SELECT 1 FROM {TABLE_NAME} WHERE LegacyPatientID = ?", (legacy_id,))
    if cur.fetchone() is None:
        cur.execute(INSERT_SQL, row_tuple)
        return True
    return False

def main():
    connection_string = f"{HOST}:{PORT}/{NAMESPACE}"
    print(f"Connecting to IRIS: {HOST}:{PORT}/{NAMESPACE}...")
  
    try:
        conn = iris.connect(connection_string, USERNAME, PASSWORD)
    except Exception as e:
        print("ERROR: Could not connect to InterSystems IRIS.")
        print(e)
        sys.exit(1)

    try:
        cur = conn.cursor()

        # Create table only if missing
        ensure_table(cur)
        conn.commit()

        # Insert sample patients (idempotent by LegacyPatientID)
        inserted = 0
        for p in SAMPLE_PATIENTS:
            # Build the row (11 params; CreatedAt uses DEFAULT)
            row = (p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], p[9], p[10])
            if insert_if_missing(cur, row):
                inserted += 1

        conn.commit()
        print(f"Inserted {inserted} new patient(s).")

        # Verification
        cur.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}")
        total = cur.fetchone()[0]
        print(f"Total rows now in {TABLE_NAME}: {total}")

    except Exception as e:
        print("ERROR while creating table or inserting data.")
        print(e)
        try:
            conn.rollback()
        except Exception:
            pass
        sys.exit(2)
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
    main()