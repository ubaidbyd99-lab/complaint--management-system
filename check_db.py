"""
check_db.py - finds out exactly why ComplaintHub cannot use Oracle.

Run (inside the ComplaintHub folder, venv active):
    python check_db.py

Roman Urdu: Yeh script step-by-step check karti hai aur batati hai ke
masla kahan hai (.env, Instant Client, listener, user ya tables).
"""
import os
import sys

from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)


def ok(msg):
    print("  [OK]   " + msg)


def bad(msg, fix):
    print("  [FAIL] " + msg)
    print("         FIX: " + fix)
    sys.exit(1)


print("ComplaintHub database check\n")

# 1. .env file -------------------------------------------------------------
print("1) .env file")
if not os.path.exists(os.path.join(HERE, ".env")):
    bad(".env file not found in " + HERE,
        "run:  copy .env.example .env   then edit it with Notepad.")
load_dotenv(os.path.join(HERE, ".env"))
ok(".env found")
user = os.getenv("ORACLE_USER", "")
dsn = os.getenv("ORACLE_DSN", "")
thick = os.getenv("ORACLE_THICK_MODE", "true").strip().lower() == "true"
lib_dir = os.getenv("ORACLE_CLIENT_LIB_DIR", "").strip().strip('"')
print("       ORACLE_USER=%s  ORACLE_DSN=%s  THICK=%s" % (user, dsn, thick))
print("       ORACLE_CLIENT_LIB_DIR=%s" % (lib_dir or "(empty)"))
if not os.getenv("ORACLE_PASSWORD"):
    bad("ORACLE_PASSWORD is empty.", "write the password in .env (ORACLE_PASSWORD=...).")

# 2. driver ----------------------------------------------------------------
print("\n2) python-oracledb package")
try:
    import oracledb
except ImportError:
    bad("oracledb is not installed.", "run:  python -m pip install -r requirements.txt")
ok("oracledb " + oracledb.__version__)

# 3. Oracle Client (thick mode) --------------------------------------------
print("\n3) Oracle Client libraries (needed for Oracle XE 11g)")
if thick:
    if lib_dir:
        if not os.path.isdir(lib_dir):
            bad("Folder does not exist: " + lib_dir,
                "unzip Instant Client 19c and put the REAL folder path in ORACLE_CLIENT_LIB_DIR.")
        if not os.path.exists(os.path.join(lib_dir, "oci.dll")):
            bad("oci.dll is not inside " + lib_dir,
                "point ORACLE_CLIENT_LIB_DIR to the folder that directly contains oci.dll "
                "(e.g. C:\\oracle\\instantclient_19_25), not its parent folder.")
    try:
        oracledb.init_oracle_client(lib_dir=lib_dir or None)
    except Exception as exc:  # noqa: BLE001
        text = str(exc)
        if "DPI-1050" in text:
            hint = ("The old 11.2 client is being used. Download Oracle Instant Client 19c "
                    "Basic (64-bit), unzip it, and set ORACLE_CLIENT_LIB_DIR in .env to its folder.")
        elif "DPI-1047" in text:
            hint = ("Client not found or wrong bit-size. Python and Instant Client must both "
                    "be 64-bit. Set ORACLE_CLIENT_LIB_DIR. Also install the Microsoft Visual "
                    "C++ Redistributable (x64).")
        else:
            hint = "read the message above; check ORACLE_CLIENT_LIB_DIR."
        bad(text, hint)
    ok("Oracle Client loaded, version " + ".".join(map(str, oracledb.clientversion())))
else:
    ok("thin mode (only works with Oracle 12.1 or newer)")

# 4. connection ------------------------------------------------------------
print("\n4) Connection to Oracle")
try:
    conn = oracledb.connect(user=user, password=os.getenv("ORACLE_PASSWORD"), dsn=dsn)
except Exception as exc:  # noqa: BLE001
    text = str(exc)
    hints = {
        "ORA-12541": "Oracle listener is not running. Open Windows Services and start "
                     "OracleServiceXE and OracleXETNSListener.",
        "ORA-12514": "Wrong service name. For XE use ORACLE_DSN=localhost:1521/XE",
        "ORA-12505": "Wrong SID. For XE use ORACLE_DSN=localhost:1521/XE",
        "ORA-01017": "User/password wrong or user does not exist. Create the user "
                     "complainthub (README Step 3) and match .env.",
        "ORA-28000": "The account is locked. As SYSTEM run: ALTER USER complainthub ACCOUNT UNLOCK;",
        "ORA-28001": "The password expired. As SYSTEM run: ALTER USER complainthub IDENTIFIED BY ComplaintHub123;",
        "ORA-12170": "Connection timed out. Check host/port in ORACLE_DSN and the firewall.",
        "ORA-12154": "Bad DSN. Use host:port/service, e.g. localhost:1521/XE",
        "DPY-6001": "Service name not registered. Use localhost:1521/XE",
        "DPY-6005": "Cannot connect. Is Oracle running? Is the port 1521?",
    }
    hint = next((v for k, v in hints.items() if k in text), "read the error above.")
    bad(text, hint)
ok("connected to Oracle " + conn.version + " as " + user)

# 5. tables ----------------------------------------------------------------
print("\n5) Tables")
cur = conn.cursor()
cur.execute("SELECT table_name FROM user_tables")
tables = {r[0] for r in cur.fetchall()}
missing = {"USERS", "COMPLAINTS", "COMPLAINT_LOGS"} - tables
if missing:
    bad("Missing tables: " + ", ".join(sorted(missing)),
        "run:  sqlplus complainthub/ComplaintHub123@localhost:1521/XE @schema_11g.sql  "
        "(from inside this folder; use schema.sql only on Oracle 12c+).")
ok("USERS, COMPLAINTS, COMPLAINT_LOGS exist")

cur.execute("SELECT COUNT(*) FROM users")
n = cur.fetchone()[0]
ok("%d user(s) in USERS" % n)
if n == 0:
    print("         NEXT: run  flask --app app seed-demo  to create demo accounts.")

# 6. triggers (11g) --------------------------------------------------------
cur.execute("SELECT COUNT(*) FROM user_triggers WHERE trigger_name LIKE 'TRG_%_BI' AND status = 'ENABLED'")
print("\n6) Auto-number triggers (11g only): %d enabled" % cur.fetchone()[0])
conn.close()

print("\nEverything is fine. Start the app with:  python app.py")
