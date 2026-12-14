"""
ComplaintHub - Complaint Management System
Flask + Oracle (python-oracledb) + Bootstrap 5

Roles
  USER  : register, submit complaints, see own complaints, track by code
  STAFF : see all complaints, search/filter, update status, add remarks
  ADMIN : everything staff can do + manage users/roles + assign complaints

Run:   python app.py
"""
import logging
import os
import re
import secrets
from datetime import timedelta
from functools import wraps

import oracledb
from dotenv import load_dotenv
from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import db

load_dotenv()

# ----------------------------------------------------------------------
# App configuration
# ----------------------------------------------------------------------
app = Flask(__name__)

_secret = os.getenv("SECRET_KEY", "")
if not _secret or _secret.startswith("change-me"):
    _secret = secrets.token_hex(32)
    print("WARNING: SECRET_KEY is not set in .env - using a temporary key. "
          "Everyone will be logged out whenever the server restarts.")

app.config.update(
    SECRET_KEY=_secret,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=64 * 1024,  # forms are small; refuse huge uploads
)

logging.basicConfig(level=logging.INFO)

# Allowed values (the same lists are enforced by CHECK constraints in SQL)
ROLES = ["USER", "STAFF", "ADMIN"]
STATUSES = ["SUBMITTED", "IN_PROGRESS", "RESOLVED", "CLOSED"]
PRIORITIES = ["LOW", "MEDIUM", "HIGH", "URGENT"]
CATEGORIES = ["GENERAL", "TECHNICAL", "BILLING", "SERVICE", "FACILITIES", "OTHER"]

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TRACKING_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I confusion


# ----------------------------------------------------------------------
# Database connection (one per request, closed automatically)
# ----------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = db.get_connection()
    return g.db


@app.teardown_appcontext
def close_db(_error):
    conn = g.pop("db", None)
    if conn is not None:
        try:
            conn.close()  # anything not committed is rolled back
        except Exception:  # pragma: no cover
            pass


# ----------------------------------------------------------------------
# CSRF protection + load the logged-in user on every request
# ----------------------------------------------------------------------
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


@app.before_request
def before_request():
    if request.endpoint == "static":
        return

    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
            abort(400)

    g.user = None
    user_id = session.get("user_id")
    if user_id:
        # Read the role from the database each time, so a role change by the
        # admin takes effect immediately (no stale permissions in the cookie).
        g.user = db.query_one(
            get_db(),
            "SELECT user_id, full_name, email, user_role FROM users WHERE user_id = :user_id",
            {"user_id": user_id},
        )
        if g.user is None:
            session.clear()


# ----------------------------------------------------------------------
# Access control decorators
# ----------------------------------------------------------------------
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["user_role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


# ----------------------------------------------------------------------
# Template helpers
# ----------------------------------------------------------------------
app.jinja_env.globals["csrf_token"] = csrf_token


@app.context_processor
def inject_globals():
    return {
        "current_user": g.get("user"),
        "STATUSES": STATUSES,
        "PRIORITIES": PRIORITIES,
        "CATEGORIES": CATEGORIES,
        "ROLES": ROLES,
    }


@app.template_filter("label")
def label_filter(value):
    """IN_PROGRESS -> In Progress"""
    return (value or "").replace("_", " ").title()


@app.template_filter("status_class")
def status_class_filter(value):
    return "status-" + (value or "").lower().replace("_", "-")


@app.template_filter("priority_class")
def priority_class_filter(value):
    return "priority-" + (value or "").lower()


@app.template_filter("fmt_dt")
def fmt_dt_filter(value):
    if value is None:
        return "—"
    if hasattr(value, "strftime"):
        return value.strftime("%d %b %Y, %H:%M")
    return str(value)[:16]


# ----------------------------------------------------------------------
# Error pages
# ----------------------------------------------------------------------
def _error(code, title, message, detail=None):
    return render_template("error.html", code=code, title=title, message=message,
                           detail=detail), code


@app.errorhandler(400)
def bad_request(_e):
    return _error(400, "Request expired",
                  "This form is invalid or has expired. Go back, refresh the page and try again.")


@app.errorhandler(403)
def forbidden(_e):
    return _error(403, "Access denied", "You do not have permission to open this page.")


@app.errorhandler(404)
def not_found(_e):
    return _error(404, "Page not found", "The page or complaint you are looking for does not exist.")


@app.errorhandler(oracledb.DatabaseError)
def database_error(exc):
    app.logger.exception("Database error: %s", exc)
    # While developing (FLASK_DEBUG=1) show the real Oracle error on the page.
    # In production the detail stays hidden (it could reveal server details).
    detail = str(exc) if os.getenv("FLASK_DEBUG", "0") == "1" else None
    return _error(500, "Database problem",
                  "The application could not complete the database operation. "
                  "Check that Oracle is running and that your .env settings are correct. "
                  "Run  python check_db.py  for a step-by-step diagnosis.",
                  detail)


# ----------------------------------------------------------------------
# Small data helpers
# ----------------------------------------------------------------------
def new_tracking_code():
    return "CMP-" + "".join(secrets.choice(TRACKING_ALPHABET) for _ in range(8))


def add_log(conn, complaint_id, action, old_status=None, new_status=None, remarks=None):
    db.execute(
        conn,
        """INSERT INTO complaint_logs
               (complaint_id, changed_by, action, old_status, new_status, remarks)
           VALUES (:complaint_id, :changed_by, :action, :old_status, :new_status, :remarks)""",
        {
            "complaint_id": complaint_id,
            "changed_by": g.user["user_id"],
            "action": action,
            "old_status": old_status,
            "new_status": new_status,
            "remarks": remarks,
        },
        clob_params=("remarks",),
    )


def load_complaint(conn, complaint_id):
    return db.query_one(
        conn,
        """SELECT c.complaint_id, c.tracking_code, c.user_id, c.title, c.category,
                  c.priority, c.description, c.status, c.assigned_staff_id,
                  c.resolution_note, c.created_at, c.updated_at,
                  u.full_name AS user_name, u.email AS user_email,
                  s.full_name AS staff_name
           FROM complaints c
           JOIN users u ON u.user_id = c.user_id
           LEFT JOIN users s ON s.user_id = c.assigned_staff_id
           WHERE c.complaint_id = :complaint_id""",
        {"complaint_id": complaint_id},
    )


def get_visible_complaint_or_404(conn, complaint_id):
    """A normal USER may only open their own complaints. Anyone else gets a
    404 (not 403) so we do not reveal that the complaint exists."""
    complaint = load_complaint(conn, complaint_id)
    if complaint is None:
        abort(404)
    if g.user["user_role"] == "USER" and complaint["user_id"] != g.user["user_id"]:
        abort(404)
    return complaint


def can_update(complaint):
    """ADMIN: any complaint. STAFF: unassigned ones or the ones given to them."""
    role = g.user["user_role"]
    if role == "ADMIN":
        return True
    if role == "STAFF":
        return complaint["assigned_staff_id"] in (None, g.user["user_id"])
    return False


# ----------------------------------------------------------------------
# Home / authentication
# ----------------------------------------------------------------------
@app.route("/")
def index():
    if g.user:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if g.user:
        return redirect(url_for("dashboard"))

    form = {"full_name": "", "email": ""}
    if request.method == "POST":
        full_name = " ".join(request.form.get("full_name", "").split())
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        form = {"full_name": full_name, "email": email}

        errors = []
        if not 2 <= len(full_name) <= 100:
            errors.append("Full name must be between 2 and 100 characters.")
        if len(email) > 150 or not EMAIL_RE.match(email):
            errors.append("Please enter a valid email address.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")
        if password != confirm:
            errors.append("Password and confirm password do not match.")

        conn = get_db()
        if not errors and db.query_one(
                conn, "SELECT user_id FROM users WHERE email = :email", {"email": email}):
            errors.append("This email is already registered. Please log in.")

        if not errors:
            try:
                db.execute(
                    conn,
                    """INSERT INTO users (full_name, email, password_hash, user_role)
                       VALUES (:full_name, :email, :password_hash, 'USER')""",
                    {
                        "full_name": full_name,
                        "email": email,
                        "password_hash": generate_password_hash(password, method="pbkdf2:sha256"),
                    },
                )
                conn.commit()
            except oracledb.IntegrityError:  # two people registered at the same moment
                conn.rollback()
                errors.append("This email is already registered. Please log in.")
            else:
                flash("Account created successfully. Please log in.", "success")
                return redirect(url_for("login"))

        for message in errors:
            flash(message, "danger")

    return render_template("signup.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("dashboard"))

    email = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = db.query_one(
            get_db(),
            """SELECT user_id, full_name, password_hash
               FROM users WHERE email = :email""",
            {"email": email},
        )
        if user and check_password_hash(user["password_hash"], password):
            session.clear()  # new session = protection against session fixation
            session.permanent = True
            session["user_id"] = int(user["user_id"])
            flash(f"Welcome back, {user['full_name']}!", "success")
            return redirect(url_for("dashboard"))
        flash("Incorrect email or password.", "danger")

    return render_template("login.html", email=email)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


# ----------------------------------------------------------------------
# Dashboard (USER / STAFF / ADMIN each see their own version)
# ----------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    conn = get_db()
    role = g.user["user_role"]
    user_id = g.user["user_id"]

    q = request.args.get("q", "").strip()[:100]
    status = request.args.get("status", "").strip().upper()
    scope = request.args.get("scope", "").strip().lower()
    if status not in STATUSES:
        status = ""
    if role == "USER" or scope not in ("mine", "unassigned"):
        scope = ""
    if role == "ADMIN" and scope == "mine":  # admins are never assigned complaints
        scope = ""

    # ---- KPI cards (not affected by the search filters) ----
    kpi_sql = """SELECT COUNT(*) AS total,
                        SUM(CASE WHEN c.status = 'SUBMITTED'   THEN 1 ELSE 0 END) AS submitted,
                        SUM(CASE WHEN c.status = 'IN_PROGRESS' THEN 1 ELSE 0 END) AS in_progress,
                        SUM(CASE WHEN c.status = 'RESOLVED'    THEN 1 ELSE 0 END) AS resolved,
                        SUM(CASE WHEN c.status = 'CLOSED'      THEN 1 ELSE 0 END) AS closed
                 FROM complaints c"""
    kpi_params = {}
    if role == "USER":
        kpi_sql += " WHERE c.user_id = :user_id"
        kpi_params["user_id"] = user_id
    row = db.query_one(conn, kpi_sql, kpi_params)
    kpi = {key: int(value or 0) for key, value in row.items()}

    # ---- Complaint table (with filters) ----
    sql = """SELECT c.complaint_id, c.tracking_code, c.title, c.category, c.priority,
                    c.status, c.created_at, c.updated_at,
                    u.full_name AS user_name, s.full_name AS staff_name
             FROM complaints c
             JOIN users u ON u.user_id = c.user_id
             LEFT JOIN users s ON s.user_id = c.assigned_staff_id"""
    conditions, params = [], {}
    if role == "USER":
        conditions.append("c.user_id = :user_id")
        params["user_id"] = user_id
    elif scope == "mine":
        conditions.append("c.assigned_staff_id = :user_id")
        params["user_id"] = user_id
    elif scope == "unassigned":
        conditions.append("c.assigned_staff_id IS NULL "
                          "AND c.status IN ('SUBMITTED', 'IN_PROGRESS')")
    if status:
        conditions.append("c.status = :status")
        params["status"] = status
    if q:
        conditions.append("(UPPER(c.title) LIKE :q OR UPPER(c.tracking_code) LIKE :q "
                          "OR UPPER(u.full_name) LIKE :q)")
        params["q"] = "%" + q.upper() + "%"
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY c.created_at DESC, c.complaint_id DESC"
    limit = 200
    complaints = db.query_all(conn, sql, params, max_rows=limit)

    # ---- Extra numbers for STAFF and ADMIN ----
    extra = {}
    if role in ("STAFF", "ADMIN"):
        extra["unassigned"] = int(db.query_one(
            conn,
            """SELECT COUNT(*) AS n FROM complaints
               WHERE assigned_staff_id IS NULL AND status IN ('SUBMITTED', 'IN_PROGRESS')""",
        )["n"])
    if role == "STAFF":
        extra["my_open"] = int(db.query_one(
            conn,
            """SELECT COUNT(*) AS n FROM complaints
               WHERE assigned_staff_id = :user_id AND status IN ('SUBMITTED', 'IN_PROGRESS')""",
            {"user_id": user_id},
        )["n"])
    if role == "ADMIN":
        counts = db.query_one(
            conn,
            """SELECT COUNT(*) AS total_users,
                      SUM(CASE WHEN user_role = 'STAFF' THEN 1 ELSE 0 END) AS staff_users
               FROM users""",
        )
        extra["total_users"] = int(counts["total_users"] or 0)
        extra["staff_users"] = int(counts["staff_users"] or 0)

    return render_template(
        "dashboard.html",
        kpi=kpi, extra=extra, complaints=complaints,
        q=q, status=status, scope=scope,
        truncated=len(complaints) >= limit, limit=limit,
    )


# ----------------------------------------------------------------------
# Complaint submission, tracking, details
# ----------------------------------------------------------------------
@app.route("/complaints/new", methods=["GET", "POST"])
@role_required("USER")
def submit_complaint():
    form = {"title": "", "category": "GENERAL", "priority": "MEDIUM", "description": ""}

    if request.method == "POST":
        form = {
            "title": " ".join(request.form.get("title", "").split()),
            "category": request.form.get("category", "").strip().upper(),
            "priority": request.form.get("priority", "").strip().upper(),
            "description": request.form.get("description", "").replace("\r\n", "\n").strip(),
        }
        errors = []
        if not 3 <= len(form["title"]) <= 150:
            errors.append("Title must be between 3 and 150 characters.")
        if form["category"] not in CATEGORIES:
            errors.append("Please choose a valid category.")
        if form["priority"] not in PRIORITIES:
            errors.append("Please choose a valid priority.")
        if not 10 <= len(form["description"]) <= 4000:
            errors.append("Description must be between 10 and 4000 characters.")

        if not errors:
            conn = get_db()
            complaint_id = tracking_code = None
            for attempt in range(5):  # tracking code is random; retry on a (rare) clash
                tracking_code = new_tracking_code()
                try:
                    complaint_id = db.insert_returning_id(
                        conn,
                        """INSERT INTO complaints
                               (tracking_code, user_id, title, category, priority, description)
                           VALUES (:tracking_code, :user_id, :title, :category, :priority, :description)
                           RETURNING complaint_id INTO :new_id""",
                        {
                            "tracking_code": tracking_code,
                            "user_id": g.user["user_id"],
                            "title": form["title"],
                            "category": form["category"],
                            "priority": form["priority"],
                            "description": form["description"],
                        },
                        clob_params=("description",),
                    )
                    add_log(conn, complaint_id, "CREATED", new_status="SUBMITTED",
                            remarks="Complaint submitted.")
                    conn.commit()
                    break
                except oracledb.IntegrityError:
                    conn.rollback()
                    complaint_id = None
                    if attempt == 4:
                        raise
            flash(f"Complaint submitted. Your tracking ID is {tracking_code}.", "success")
            return redirect(url_for("complaint_detail", complaint_id=complaint_id))

        for message in errors:
            flash(message, "danger")

    return render_template("submit_complaint.html", form=form)


@app.route("/track")
@login_required
def track():
    code = request.args.get("code", "").strip().upper()
    if not code:
        flash("Enter a tracking ID such as CMP-AB12CD34.", "warning")
        return redirect(url_for("dashboard"))
    if re.fullmatch(r"[A-Z0-9]{8}", code):
        code = "CMP-" + code  # allow typing only the 8 characters

    row = db.query_one(
        get_db(),
        "SELECT complaint_id, user_id FROM complaints WHERE tracking_code = :code",
        {"code": code},
    )
    # A normal user can only track their own complaints. Same message for
    # "does not exist" and "not yours" so nothing is leaked.
    if row and (g.user["user_role"] != "USER" or row["user_id"] == g.user["user_id"]):
        return redirect(url_for("complaint_detail", complaint_id=int(row["complaint_id"])))

    flash(f"No complaint found for tracking ID {code[:20]}.", "warning")
    return redirect(url_for("dashboard"))


@app.route("/complaints/<int:complaint_id>")
@login_required
def complaint_detail(complaint_id):
    conn = get_db()
    complaint = get_visible_complaint_or_404(conn, complaint_id)

    logs = db.query_all(
        conn,
        """SELECT l.log_id, l.action, l.old_status, l.new_status, l.remarks, l.created_at,
                  u.full_name AS actor_name, u.user_role AS actor_role
           FROM complaint_logs l
           JOIN users u ON u.user_id = l.changed_by
           WHERE l.complaint_id = :complaint_id
           ORDER BY l.log_id""",
        {"complaint_id": complaint_id},
    )

    staff_list = []
    if g.user["user_role"] == "ADMIN":
        staff_list = db.query_all(
            conn,
            "SELECT user_id, full_name FROM users WHERE user_role = 'STAFF' ORDER BY full_name",
        )

    return render_template(
        "complaint_detail.html",
        complaint=complaint, logs=logs, staff_list=staff_list,
        can_update=can_update(complaint),
    )


# ----------------------------------------------------------------------
# Status management (STAFF / ADMIN) and assignment (ADMIN)
# ----------------------------------------------------------------------
@app.route("/complaints/<int:complaint_id>/update", methods=["POST"])
@role_required("STAFF", "ADMIN")
def update_complaint(complaint_id):
    conn = get_db()
    complaint = get_visible_complaint_or_404(conn, complaint_id)
    if not can_update(complaint):
        abort(403)

    back = redirect(url_for("complaint_detail", complaint_id=complaint_id))
    new_status = request.form.get("status", "").strip().upper()
    remark = request.form.get("remarks", "").replace("\r\n", "\n").strip()
    old_status = complaint["status"]
    existing_note = (complaint["resolution_note"] or "").strip()

    if new_status not in STATUSES:
        flash("Please choose a valid status.", "danger")
        return back
    if len(remark) > 2000:
        flash("Remarks can be at most 2000 characters.", "danger")
        return back
    if new_status in ("RESOLVED", "CLOSED") and not (remark or existing_note):
        flash("Please add a resolution remark before resolving or closing a complaint.", "danger")
        return back

    status_changed = new_status != old_status
    if not status_changed and not remark:
        flash("Nothing to update - change the status or write a remark.", "info")
        return back

    new_note = remark or complaint["resolution_note"]
    staff_id = complaint["assigned_staff_id"]
    self_assigned = staff_id is None and g.user["user_role"] == "STAFF"
    if self_assigned:  # staff who works on an unassigned complaint takes it
        staff_id = g.user["user_id"]

    db.execute(
        conn,
        """UPDATE complaints
           SET status = :status, resolution_note = :note,
               assigned_staff_id = :staff_id, updated_at = SYSTIMESTAMP
           WHERE complaint_id = :complaint_id""",
        {"status": new_status, "note": new_note, "staff_id": staff_id,
         "complaint_id": complaint_id},
        clob_params=("note",),
    )
    if self_assigned:
        add_log(conn, complaint_id, "ASSIGNED",
                remarks=f"Taken by {g.user['full_name']}.")
    if status_changed:
        add_log(conn, complaint_id, "STATUS_CHANGE", old_status, new_status, remark or None)
    else:
        add_log(conn, complaint_id, "NOTE", old_status, old_status, remark)
    conn.commit()

    flash("Complaint updated successfully.", "success")
    return back


@app.route("/complaints/<int:complaint_id>/assign", methods=["POST"])
@role_required("ADMIN")
def assign_complaint(complaint_id):
    conn = get_db()
    complaint = get_visible_complaint_or_404(conn, complaint_id)
    back = redirect(url_for("complaint_detail", complaint_id=complaint_id))

    raw = request.form.get("staff_id", "").strip()
    staff = None
    if raw:
        if not (raw.isascii() and raw.isdigit()):
            flash("Please choose a valid staff member.", "danger")
            return back
        staff = db.query_one(
            conn,
            "SELECT user_id, full_name FROM users WHERE user_id = :user_id AND user_role = 'STAFF'",
            {"user_id": int(raw)},
        )
        if staff is None:
            flash("The selected person is not a staff member.", "danger")
            return back

    new_staff_id = staff["user_id"] if staff else None
    if new_staff_id == complaint["assigned_staff_id"]:
        flash("No change - the complaint already has this assignment.", "info")
        return back

    db.execute(
        conn,
        """UPDATE complaints SET assigned_staff_id = :staff_id, updated_at = SYSTIMESTAMP
           WHERE complaint_id = :complaint_id""",
        {"staff_id": new_staff_id, "complaint_id": complaint_id},
    )
    text = f"Assigned to {staff['full_name']}." if staff else "Assignment removed."
    add_log(conn, complaint_id, "ASSIGNED", remarks=text)
    conn.commit()

    flash(text, "success")
    return back


# ----------------------------------------------------------------------
# Admin: users
# ----------------------------------------------------------------------
@app.route("/admin/users")
@role_required("ADMIN")
def admin_users():
    q = request.args.get("q", "").strip()[:100]
    sql = """SELECT u.user_id, u.full_name, u.email, u.user_role, u.created_at,
                    (SELECT COUNT(*) FROM complaints c WHERE c.user_id = u.user_id)
                        AS complaints_filed,
                    (SELECT COUNT(*) FROM complaints c WHERE c.assigned_staff_id = u.user_id)
                        AS complaints_assigned
             FROM users u"""
    params = {}
    if q:
        sql += " WHERE UPPER(u.full_name) LIKE :q OR UPPER(u.email) LIKE :q"
        params["q"] = "%" + q.upper() + "%"
    sql += " ORDER BY u.user_id"
    users = db.query_all(get_db(), sql, params)

    totals = {role: 0 for role in ROLES}
    for row in db.query_all(
            get_db(), "SELECT user_role, COUNT(*) AS n FROM users GROUP BY user_role"):
        totals[row["user_role"]] = int(row["n"])

    return render_template("admin_users.html", users=users, q=q, totals=totals)


@app.route("/admin/users/<int:user_id>/role", methods=["POST"])
@role_required("ADMIN")
def change_user_role(user_id):
    conn = get_db()
    back = redirect(url_for("admin_users"))
    new_role = request.form.get("user_role", "").strip().upper()

    if new_role not in ROLES:
        flash("Please choose a valid role.", "danger")
        return back
    if user_id == g.user["user_id"]:
        flash("You cannot change your own role (so you cannot lock yourself out).", "warning")
        return back

    target = db.query_one(
        conn, "SELECT user_id, full_name, user_role FROM users WHERE user_id = :user_id",
        {"user_id": user_id})
    if target is None:
        abort(404)
    if target["user_role"] == new_role:
        flash("No change - the user already has this role.", "info")
        return back

    db.execute(conn, "UPDATE users SET user_role = :new_role WHERE user_id = :user_id",
               {"new_role": new_role, "user_id": user_id})
    if target["user_role"] == "STAFF":
        # A person who is no longer staff must not keep open complaints.
        db.execute(
            conn,
            """UPDATE complaints SET assigned_staff_id = NULL, updated_at = SYSTIMESTAMP
               WHERE assigned_staff_id = :user_id AND status IN ('SUBMITTED', 'IN_PROGRESS')""",
            {"user_id": user_id},
        )
    conn.commit()

    flash(f"{target['full_name']} is now {new_role}.", "success")
    return back


# ----------------------------------------------------------------------
# Admin: create an account directly with any role (USER / STAFF / ADMIN)
# ----------------------------------------------------------------------
@app.route("/complaints/<int:complaint_id>/delete", methods=["POST"])
@role_required("ADMIN")
def delete_complaint(complaint_id):
    conn = get_db()
    complaint = load_complaint(conn, complaint_id)
    if complaint is None:
        abort(404)
    # The history rows in COMPLAINT_LOGS are removed by ON DELETE CASCADE.
    db.execute(conn, "DELETE FROM complaints WHERE complaint_id = :complaint_id",
               {"complaint_id": complaint_id})
    conn.commit()
    flash(f"Complaint {complaint['tracking_code']} was deleted permanently.", "success")
    return redirect(url_for("dashboard"))


@app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
@role_required("ADMIN")
def delete_user(user_id):
    conn = get_db()
    back = redirect(url_for("admin_users"))

    if user_id == g.user["user_id"]:
        flash("You cannot delete your own account.", "warning")
        return back
    target = db.query_one(
        conn, "SELECT user_id, full_name FROM users WHERE user_id = :user_id",
        {"user_id": user_id})
    if target is None:
        abort(404)

    filed = int(db.query_one(
        conn, "SELECT COUNT(*) AS n FROM complaints WHERE user_id = :user_id",
        {"user_id": user_id})["n"])

    # 1) the user's own complaints (their history rows go with them: CASCADE)
    db.execute(conn, "DELETE FROM complaints WHERE user_id = :user_id", {"user_id": user_id})
    # 2) history lines this person wrote on other people's complaints
    db.execute(conn, "DELETE FROM complaint_logs WHERE changed_by = :user_id", {"user_id": user_id})
    # 3) the account itself (complaints assigned to this staff member become unassigned)
    db.execute(conn, "DELETE FROM users WHERE user_id = :user_id", {"user_id": user_id})
    conn.commit()

    flash(f"{target['full_name']} was deleted (with {filed} complaint(s) they had filed).", "success")
    return back
@app.route("/admin/users/new", methods=["POST"])
@role_required("ADMIN")
def admin_create_user():
    conn = get_db()
    back = redirect(url_for("admin_users"))

    full_name = " ".join(request.form.get("full_name", "").split())
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    role = request.form.get("user_role", "").strip().upper()

    errors = []
    if not 2 <= len(full_name) <= 100:
        errors.append("Full name must be between 2 and 100 characters.")
    if len(email) > 150 or not EMAIL_RE.match(email):
        errors.append("Please enter a valid email address.")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if role not in ROLES:
        errors.append("Please choose a valid role.")
    if not errors and db.query_one(
            conn, "SELECT user_id FROM users WHERE email = :email", {"email": email}):
        errors.append("This email is already registered.")
    if errors:
        for message in errors:
            flash(message, "danger")
        return back

    try:
        db.execute(
            conn,
            """INSERT INTO users (full_name, email, password_hash, user_role)
               VALUES (:full_name, :email, :password_hash, :user_role)""",
            {"full_name": full_name, "email": email,
             "password_hash": generate_password_hash(password, method="pbkdf2:sha256"),
             "user_role": role},
        )
        conn.commit()
    except oracledb.IntegrityError:
        conn.rollback()
        flash("This email is already registered.", "danger")
        return back

    flash(f"Account created: {full_name} ({role}).", "success")
    return back


# ----------------------------------------------------------------------
# Command: create demo accounts      flask --app app seed-demo
# ----------------------------------------------------------------------
@app.cli.command("seed-demo")
def seed_demo():
    """Create one ADMIN, one STAFF and one USER account for testing."""
    conn = get_db()
    accounts = [
        ("System Admin", "admin@complainthub.com", "Admin@123", "ADMIN"),
        ("Sara Staff", "staff@complainthub.com", "Staff@123", "STAFF"),
        ("Ali User", "user@complainthub.com", "User@1234", "USER"),
    ]
    for full_name, email, password, role in accounts:
        if db.query_one(conn, "SELECT user_id FROM users WHERE email = :email", {"email": email}):
            print(f"exists   {email}")
            continue
        db.execute(
            conn,
            """INSERT INTO users (full_name, email, password_hash, user_role)
               VALUES (:full_name, :email, :password_hash, :user_role)""",
            {"full_name": full_name, "email": email,
             "password_hash": generate_password_hash(password, method="pbkdf2:sha256"),
             "user_role": role},
        )
        print(f"created  {role:<5} {email}  password: {password}")
    conn.commit()
    print("Done. Change these passwords before using the system for real.")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=os.getenv("FLASK_DEBUG", "0") == "1")
