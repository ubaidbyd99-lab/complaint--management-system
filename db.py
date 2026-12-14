"""
db.py - Oracle database helpers for ComplaintHub.

Everything that talks to Oracle lives here, so app.py stays clean.
Rules followed in this file:
  * Every query uses BIND VARIABLES (:name). We never paste user text into
    the SQL string, so SQL injection is not possible.
  * CLOB columns are read as normal Python strings and written with
    setinputsizes(), so long text works properly.
"""
import os

import oracledb
from dotenv import load_dotenv

load_dotenv()

# Read CLOB columns directly as Python str (instead of LOB objects).
oracledb.defaults.fetch_lobs = False

_driver_ready = False


def _init_driver():
    """Switch on 'thick mode' once. Oracle XE 11g needs it (thin mode only
    supports Oracle 12.1+)."""
    global _driver_ready
    if _driver_ready:
        return
    if os.getenv("ORACLE_THICK_MODE", "true").strip().lower() == "true":
        lib_dir = os.getenv("ORACLE_CLIENT_LIB_DIR", "").strip() or None
        oracledb.init_oracle_client(lib_dir=lib_dir)
    _driver_ready = True


def get_connection():
    """Open a new connection using the values from the .env file."""
    _init_driver()
    return oracledb.connect(
        user=os.getenv("ORACLE_USER", "complainthub"),
        password=os.getenv("ORACLE_PASSWORD", ""),
        dsn=os.getenv("ORACLE_DSN", "localhost:1521/XE"),
    )


def _use_dict_rows(cursor):
    """Make the cursor return each row as a dict with lowercase keys."""
    names = [col[0].lower() for col in cursor.description]
    cursor.rowfactory = lambda *values: dict(zip(names, values))


def query_all(conn, sql, params=None, max_rows=None):
    """Run a SELECT and return a list of dict rows."""
    with conn.cursor() as cur:
        cur.execute(sql, params or {})
        _use_dict_rows(cur)
        if max_rows:
            return cur.fetchmany(max_rows)
        return cur.fetchall()


def query_one(conn, sql, params=None):
    """Run a SELECT and return the first row as a dict (or None)."""
    with conn.cursor() as cur:
        cur.execute(sql, params or {})
        _use_dict_rows(cur)
        return cur.fetchone()


def execute(conn, sql, params=None, clob_params=()):
    """Run INSERT / UPDATE / DELETE. Does NOT commit - the caller commits.

    clob_params = names of bind variables that go into CLOB columns.
    Returns the number of rows changed.
    """
    with conn.cursor() as cur:
        if clob_params:
            cur.setinputsizes(**{name: oracledb.DB_TYPE_CLOB for name in clob_params})
        cur.execute(sql, params or {})
        return cur.rowcount


def insert_returning_id(conn, sql, params, clob_params=()):
    """Run an INSERT that ends with 'RETURNING <id_column> INTO :new_id'
    and give back the new id. Works with both IDENTITY columns and
    sequence+trigger columns. Does NOT commit."""
    with conn.cursor() as cur:
        new_id = cur.var(oracledb.DB_TYPE_NUMBER)
        binds = dict(params)
        binds["new_id"] = new_id
        if clob_params:
            cur.setinputsizes(**{name: oracledb.DB_TYPE_CLOB for name in clob_params})
        cur.execute(sql, binds)
        return int(new_id.getvalue()[0])
