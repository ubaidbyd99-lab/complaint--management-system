# ComplaintHub – Complaint Management System

A complete Complaint Management System for a BSCS university project.

**Stack:** HTML5 · CSS3 · Bootstrap 5 · Python Flask · Oracle XE 11g (`python-oracledb`)

| Role  | What they can do |
|-------|------------------|
| USER  | Register, log in, submit complaints, see own complaints, track by tracking ID (`CMP-XXXXXXXX`), read status and history |
| STAFF | Staff dashboard, see all complaints, search and filter, update status, add resolution remarks |
| ADMIN | Everything staff can do, plus: see all users, change user roles, assign complaints to staff, monitor progress |

*(Roman Urdu: Is system mein 3 roles hain – USER complaint karta hai, STAFF complaint hal karta hai, ADMIN sab kuch control karta hai.)*

---

## 1. Folder structure

```
ComplaintHub/
├── app.py               Flask application (all routes and security)
├── db.py                Oracle connection + safe query helpers
├── schema.sql           Tables for Oracle 12c+ (GENERATED ALWAYS AS IDENTITY)
├── schema_11g.sql       Same tables for Oracle XE 11g (sequence + trigger)  <-- use this on 11g
├── requirements.txt     Python packages
├── .env.example         Settings template (copy to .env)
├── README.md            This file
├── templates/
│   ├── base.html            Layout: sidebar, top bar, flash messages
│   ├── login.html
│   ├── signup.html
│   ├── dashboard.html       USER / STAFF / ADMIN dashboards (one template, role-aware)
│   ├── submit_complaint.html
│   ├── complaint_detail.html  Details, history, status update, assignment
│   ├── admin_users.html
│   └── error.html           Friendly 400 / 403 / 404 / database error page
└── static/
    └── style.css            Navy & white theme
```

---

## 2. IMPORTANT: Oracle XE 11g notes (please read)

1. **`GENERATED ALWAYS AS IDENTITY` does not exist in Oracle 11g.** It needs Oracle 12c or newer.
   - `schema.sql` uses IDENTITY exactly as requested (for XE 18c / 21c).
   - **On XE 11g run `schema_11g.sql`** – same tables, but auto-numbers come from a SEQUENCE + TRIGGER.
   - The Python code works with both files.
2. **python-oracledb "thin mode" only supports Oracle 12.1+.** For 11g the driver must use **thick mode**, which needs Oracle Client libraries. The current driver documentation says it supports Oracle Client **19 or newer**, and a 19c client can still connect to an 11.2 database. So install **Oracle Instant Client 19c (Basic)**, unzip it, and put its folder in `.env` as `ORACLE_CLIENT_LIB_DIR`. Its 64-bit / 32-bit type must match your Python.
   Source: [python-oracledb documentation](https://python-oracledb.readthedocs.io/en/latest/user_guide/introduction.html).

*(Roman Urdu: Oracle 11g mein IDENTITY column nahi hota, is liye 11g par `schema_11g.sql` chalayein. Aur 11g se connect karne ke liye "thick mode" chahiye – Oracle Instant Client 19c download karke uska folder `.env` mein `ORACLE_CLIENT_LIB_DIR` mein likhein.)*

---

## 3. Setup, step by step (VS Code terminal)

Open the `ComplaintHub` folder in VS Code (**File → Open Folder**), then open the terminal with **Ctrl + `**. Commands below are for Windows PowerShell.

### Step 1 – Check Python (needs 3.9 or newer)
```powershell
python --version
```
*Roman Urdu: Python 3.9 ya us se naya hona chahiye.*

### Step 2 – Create a virtual environment and install packages
```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```
If PowerShell blocks `activate`, run once: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`

*Roman Urdu: Virtual environment aap ke project ke packages ko alag rakhta hai. `(venv)` terminal mein nazar aaye to sahi hai.*

### Step 3 – Create the database user (once, as SYSTEM)
```powershell
sqlplus system/YOUR_SYSTEM_PASSWORD@localhost:1521/XE
```
Then paste these lines in SQL*Plus:
```sql
CREATE USER complainthub IDENTIFIED BY ComplaintHub123;
GRANT CONNECT, RESOURCE TO complainthub;
ALTER USER complainthub QUOTA UNLIMITED ON USERS;
EXIT;
```
*Roman Urdu: Hum project ke liye alag Oracle user `complainthub` bana rahe hain taake SYSTEM user istemal na karna pare.*

### Step 4 – Create the tables (run from inside the ComplaintHub folder)
Oracle XE **11g**:
```powershell
sqlplus complainthub/ComplaintHub123@localhost:1521/XE @schema_11g.sql
```
Oracle 12c or newer (XE 18c / 21c): use `@schema.sql` instead.

Check it worked:
```powershell
sqlplus complainthub/ComplaintHub123@localhost:1521/XE
```
```sql
SELECT table_name FROM user_tables ORDER BY table_name;
```
You must see `COMPLAINTS`, `COMPLAINT_LOGS`, `USERS`.

*Roman Urdu: Is se 3 tables (USERS, COMPLAINTS, COMPLAINT_LOGS) ban jate hain. Command usi folder mein chalayein jahan `schema_11g.sql` rakhi hai.*

### Step 5 – Create the settings file
```powershell
copy .env.example .env
```
Open `.env` and set at least:
```
SECRET_KEY=<long random text>
ORACLE_USER=complainthub
ORACLE_PASSWORD=ComplaintHub123
ORACLE_DSN=localhost:1521/XE
ORACLE_THICK_MODE=true
ORACLE_CLIENT_LIB_DIR=C:\oracle\instantclient_19_23
```
Make a random secret key with: `python -c "import secrets; print(secrets.token_hex(32))"`

*Roman Urdu: `.env` mein aap ka password aur settings hoti hain. Is file ko kisi ke sath share ya GitHub par upload na karein.*

### Step 6 – Test the database connection
```powershell
python -c "import db; c = db.get_connection(); print('Connected! Oracle version', c.version)"
```
*Roman Urdu: Agar "Connected!" likha aaye to database aur driver theek hain. Warna neeche Troubleshooting dekhein.*

### Step 7 – Create demo accounts
```powershell
flask --app app seed-demo
```
| Role  | Email | Password |
|-------|-------|----------|
| ADMIN | admin@complainthub.com | Admin@123 |
| STAFF | staff@complainthub.com | Staff@123 |
| USER  | user@complainthub.com  | User@1234 |

Change these passwords before any real use. Normal sign-up always creates a **USER**; an admin can promote people to STAFF or ADMIN.

*Roman Urdu: Sign-up se hamesha USER banta hai. Pehla ADMIN isi command se banta hai.*

### Step 8 – Run the application
```powershell
python app.py
```
Open **http://127.0.0.1:5000** in your browser.
(The pages load Bootstrap and fonts from the internet, so you need an internet connection.)

*Roman Urdu: Browser mein http://127.0.0.1:5000 kholein. Bootstrap internet se load hota hai, is liye internet chahiye.*

---

## 4. How it works (simple explanation)

| Module | English | Roman Urdu |
|--------|---------|------------|
| `db.py` | Opens the Oracle connection and runs queries with bind variables (`:name`), so user text is never pasted into SQL. CLOB text is read as normal Python strings. | Oracle se connection aur queries yahan hain. `:name` use hone se SQL injection nahi ho sakti. |
| Auth | Passwords are hashed with Werkzeug (`pbkdf2:sha256`). Login stores only the user id in the Flask session; the role is re-read from the database on every request. | Password hash ho kar save hota hai. Role har request par database se aata hai, is liye role badalte hi asar hota hai. |
| Role control | `@login_required` and `@role_required(...)` guard every page. A USER opening someone else's complaint gets 404. | Har page par role check hota hai. Doosre user ki complaint khulti hi nahi. |
| Dashboard | One route, three views. KPI cards, search box, status filter and a table that changes by role. | Ek hi dashboard role ke hisaab se alag nazar aata hai. |
| Submit | Creates the complaint and a `CREATED` history entry in one transaction. A random tracking code `CMP-XXXXXXXX` is generated (retry if it already exists). | Complaint aur uski history ek saath save hoti hai. Tracking ID khud ban jati hai. |
| Status | Staff/Admin change the status and write remarks. `RESOLVED` / `CLOSED` need a remark. Every change is written to `COMPLAINT_LOGS`. | Status badalne par history table mein entry banti hai. Resolve karne ke liye remark zaroori hai. |
| Staff rules | Staff can update unassigned complaints (they take it) or their own. Complaints of another staff member are view-only. Admin can update any. | Staff sirf apni ya unassigned complaint update kar sakta hai. |
| Admin | Assign complaints to STAFF, change roles. An admin cannot change their own role. Demoting a staff member unassigns their open complaints. | Admin apna role nahi badal sakta (lock hone se bachne ke liye). |
| Security extras | CSRF token on every form, logout by POST, HTML auto-escaped, secure cookie settings, 8-hour session. | Har form mein CSRF token hai. |

### Complaint statuses and badge colours
`SUBMITTED` (blue) → `IN_PROGRESS` (amber) → `RESOLVED` (green) → `CLOSED` (grey)

---

## 5. Manual test checklist

1. Sign up a new account → log in → you are a **USER**.
2. **New Complaint** → submit → note the tracking ID (`CMP-XXXXXXXX`).
3. Dashboard KPIs show Total = 1, Submitted = 1. Paste the code in the **Track** box (top right) – it opens the complaint.
4. Log out, log in as **staff@complainthub.com** → open the complaint → set **In Progress** with a remark, then **Resolved** with a remark.
5. Log back in as the USER → status is Resolved, remark and history are visible.
6. Log in as **admin@complainthub.com** → **Manage Users** → make a user STAFF → open a complaint → **Assign to staff**.
7. Try opening `/admin/users` as a normal user → "Access denied".
8. Try the search box with `' OR 1=1 --` → no error and no extra data (bind variables).

---

## 6. Troubleshooting

| Problem | Reason / fix |
|---------|--------------|
| `DPY-3010 … not supported … in thin mode` | You are connecting to Oracle 11g. Set `ORACLE_THICK_MODE=true` in `.env`. |
| `DPI-1047: Cannot locate a 64-bit Oracle Client library` | Set `ORACLE_CLIENT_LIB_DIR` to the Instant Client folder. Python and the client must both be 64-bit (or both 32-bit). |
| `ORA-12541: no listener` | Oracle is not running. Start the Windows services **OracleServiceXE** and **OracleXETNSListener**. |
| `ORA-12514` | Wrong service name. For XE use `localhost:1521/XE`. |
| `ORA-01017: invalid username/password` | Check `ORACLE_USER` / `ORACLE_PASSWORD` in `.env`. |
| `ORA-00942: table or view does not exist` | The schema was run in a different Oracle user, or not run at all. Repeat Step 4 as `complainthub`. |
| `ORA-00907` while running `schema.sql` | That is the 12c identity script. On 11g run `schema_11g.sql`. |
| Page has no styling | The browser could not reach the Bootstrap CDN (no internet). |
| Everyone logged out after restart | `SECRET_KEY` is missing in `.env`. |

*Roman Urdu: Koi error aaye to upar table mein error ka code dhoondein aur uske samne likha hal karein.*

---

## 7. What was and was not tested

* Tested automatically (with a stand-in database, because Oracle is not available where the code was written): sign-up, login, logout, CSRF, role-based access for USER/STAFF/ADMIN, complaint submission, tracking, search/filter, status updates, assignment, role changes, history, error pages, and that every SQL statement receives exactly the bind variables it declares.
* **Not tested here:** a real Oracle XE 11g server, the Instant Client set-up on your PC, and the pages in a real browser. Please follow the checklist in section 5 on your machine; if anything fails, send me the exact error text.
