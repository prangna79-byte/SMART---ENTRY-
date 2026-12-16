import os, io, csv, secrets, string
from datetime import datetime, date
from functools import wraps
import pandas as pd
import qrcode
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, jsonify, abort
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from sqlalchemy import func, update

load_dotenv()
app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-only-change-this-secret")
db_url = os.getenv("DATABASE_URL", "sqlite:///smartentry.db")
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql+psycopg://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
csrf = CSRFProtect(app)

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="admin")
    active = db.Column(db.Boolean, default=True, nullable=False)
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Event(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(180), nullable=False)
    event_date = db.Column(db.Date, nullable=False)
    venue = db.Column(db.String(180), default="")
    active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Guest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False, index=True)
    pass_id = db.Column(db.String(40), unique=True, nullable=False, index=True)
    token = db.Column(db.String(80), unique=True, nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    category = db.Column(db.String(60), default="Guest")
    mobile = db.Column(db.String(30), default="")
    status = db.Column(db.String(20), default="active", nullable=False)
    checked_in = db.Column(db.Boolean, default=False, nullable=False)
    checked_in_at = db.Column(db.DateTime)
    checked_in_gate = db.Column(db.String(60), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    event = db.relationship("Event", backref="guests")

class ScanLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, index=True)
    pass_id = db.Column(db.String(40), index=True)
    gate = db.Column(db.String(60), nullable=False)
    result = db.Column(db.String(30), nullable=False)
    detail = db.Column(db.String(250), default="")
    scanned_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    operator = db.Column(db.String(80), default="")

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role != "admin":
            abort(403)
        return fn(*args, **kwargs)
    return wrapped

def make_pass_id():
    while True:
        candidate = "SE-" + datetime.now().strftime("%y%m%d") + "-" + ''.join(secrets.choice(string.digits) for _ in range(5))
        if not Guest.query.filter_by(pass_id=candidate).first():
            return candidate

def log_scan(event_id, pass_id, gate, result, detail=""):
    db.session.add(ScanLog(event_id=event_id, pass_id=pass_id, gate=gate[:60],
                           result=result, detail=detail[:250],
                           operator=current_user.username if current_user.is_authenticated else "scanner"))
    db.session.commit()

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = User.query.filter_by(username=request.form.get("username", "").strip()).first()
        if user and user.active and user.check_password(request.form.get("password", "")):
            login_user(user)
            return redirect(url_for("dashboard"))
        flash("Login details not recognised.", "danger")
    return render_template("login.html")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))

@app.route("/")
@login_required
def dashboard():
    events = Event.query.order_by(Event.event_date.desc()).all()
    active_event = Event.query.filter_by(active=True).order_by(Event.id.desc()).first()
    total = Guest.query.filter_by(event_id=active_event.id).count() if active_event else 0
    entered = Guest.query.filter_by(event_id=active_event.id, checked_in=True).count() if active_event else 0
    return render_template("dashboard.html", events=events, active_event=active_event,
                           total=total, entered=entered, pending=total-entered)

@app.route("/events/create", methods=["GET", "POST"])
@admin_required
def create_event():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        d = request.form.get("event_date", "")
        if not name or not d:
            flash("Event name and date are required.", "danger")
        else:
            Event.query.update({Event.active: False})
            event = Event(name=name, event_date=date.fromisoformat(d),
                          venue=request.form.get("venue", "").strip(), active=True)
            db.session.add(event); db.session.commit()
            flash("Event created. You can now register guests.", "success")
            return redirect(url_for("guests", event_id=event.id))
    return render_template("create_event.html")

@app.route("/events/<int:event_id>/activate", methods=["POST"])
@admin_required
def activate_event(event_id):
    event = db.get_or_404(Event, event_id)
    Event.query.update({Event.active: False})
    event.active = True
    db.session.commit()
    flash("Event activated.", "success")
    return redirect(url_for("dashboard"))

@app.route("/guests")
@login_required
def guest_redirect():
    event = Event.query.filter_by(active=True).first()
    if not event:
        flash("Create an event first.", "warning")
        return redirect(url_for("create_event"))
    return redirect(url_for("guests", event_id=event.id))

@app.route("/events/<int:event_id>/guests", methods=["GET", "POST"])
@login_required
def guests(event_id):
    event = db.get_or_404(Event, event_id)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if name:
            guest = Guest(event_id=event.id, pass_id=make_pass_id(), token=secrets.token_urlsafe(32),
                          name=name, category=request.form.get("category", "Guest").strip()[:60],
                          mobile=request.form.get("mobile", "").strip()[:30])
            db.session.add(guest); db.session.commit()
            flash(f"Pass created for {guest.name}: {guest.pass_id}", "success")
        else:
            flash("Guest name is required.", "danger")
        return redirect(url_for("guests", event_id=event.id))
    rows = Guest.query.filter_by(event_id=event.id).order_by(Guest.id.desc()).limit(500).all()
    return render_template("guests.html", event=event, guests=rows)

@app.route("/events/<int:event_id>/import", methods=["POST"])
@admin_required
def import_guests(event_id):
    event = db.get_or_404(Event, event_id)
    f = request.files.get("file")
    if not f or not f.filename.lower().endswith((".csv", ".xlsx")):
        flash("Upload a CSV or XLSX file.", "danger")
        return redirect(url_for("guests", event_id=event.id))
    try:
        df = pd.read_csv(f) if f.filename.lower().endswith(".csv") else pd.read_excel(f)
        df.columns = [str(c).strip().lower() for c in df.columns]
        if "name" not in df.columns:
            raise ValueError("Your file must contain a column named 'name'.")
        added = 0
        for _, row in df.iterrows():
            name = str(row.get("name", "")).strip()
            if not name or name.lower() == "nan":
                continue
            guest = Guest(event_id=event.id, pass_id=make_pass_id(), token=secrets.token_urlsafe(32),
                          name=name[:160], category=str(row.get("category", "Guest"))[:60],
                          mobile=str(row.get("mobile", ""))[:30])
            db.session.add(guest); added += 1
        db.session.commit()
        flash(f"Imported {added} guests.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Import failed: {e}", "danger")
    return redirect(url_for("guests", event_id=event.id))

def pass_pdf(guest):
    buf = io.BytesIO()
    p = canvas.Canvas(buf, pagesize=(100*mm, 150*mm))
    p.setTitle("Entry Pass " + guest.pass_id)
    p.setFont("Helvetica-Bold", 16); p.drawCentredString(50*mm, 137*mm, "SCHOOL ENTRY PASS")
    p.setFont("Helvetica", 9); p.drawCentredString(50*mm, 129*mm, guest.event.name[:55])
    p.setFont("Helvetica-Bold", 13); p.drawCentredString(50*mm, 112*mm, guest.name[:35])
    p.setFont("Helvetica", 10); p.drawCentredString(50*mm, 103*mm, "Category: " + guest.category[:30])
    p.drawCentredString(50*mm, 95*mm, "Pass ID: " + guest.pass_id)
    qr = qrcode.make(url_for("verify_page", token=guest.token, _external=True))
    qbuf = io.BytesIO(); qr.save(qbuf, format="PNG"); qbuf.seek(0)
    from reportlab.lib.utils import ImageReader
    p.drawImage(ImageReader(qbuf), 25*mm, 35*mm, 50*mm, 50*mm)
    p.setFont("Helvetica", 8); p.drawCentredString(50*mm, 25*mm, "Present this QR code at the entry gate")
    p.drawCentredString(50*mm, 18*mm, "Valid only for the event shown above")
    p.showPage(); p.save(); buf.seek(0)
    return buf

@app.route("/passes/<int:guest_id>.pdf")
@login_required
def download_pass(guest_id):
    guest = db.get_or_404(Guest, guest_id)
    return send_file(pass_pdf(guest), mimetype="application/pdf",
                     as_attachment=True, download_name=f"{guest.pass_id}.pdf")

@app.route("/events/<int:event_id>/passes.pdf")
@login_required
def bulk_passes(event_id):
    event = db.get_or_404(Event, event_id)
    guests = Guest.query.filter_by(event_id=event.id, status="active").order_by(Guest.name).all()
    # One pass per page; simple and reliable for printing.
    merged = io.BytesIO()
    from pypdf import PdfWriter, PdfReader
    writer = PdfWriter()
    for guest in guests:
        reader = PdfReader(pass_pdf(guest))
        writer.add_page(reader.pages[0])
    writer.write(merged); merged.seek(0)
    return send_file(merged, mimetype="application/pdf", as_attachment=True,
                     download_name=f"passes_event_{event.id}.pdf")

@app.route("/scanner")
@login_required
def scanner():
    events = Event.query.filter_by(active=True).all()
    if not events:
        flash("Create and activate an event first.", "warning")
        return redirect(url_for("create_event"))
    return render_template("scanner.html", event=events[-1])

@app.route("/verify/<token>")
def verify_page(token):
    # Public informational fallback; actual entry must use authenticated scanner endpoint.
    guest = Guest.query.filter_by(token=token).first()
    if not guest:
        return "Invalid pass", 404
    return render_template("verify.html", guest=guest)

@app.route("/api/scan", methods=["POST"])
@login_required
def api_scan():
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or "").strip()
    gate = (data.get("gate") or "Gate 1").strip()[:60]
    event_id = data.get("event_id")
    guest = Guest.query.filter_by(token=token).first()
    if not guest:
        log_scan(None, None, gate, "INVALID", "Unknown QR token")
        return jsonify(ok=False, status="INVALID", message="Invalid QR code"), 404
    if str(guest.event_id) != str(event_id):
        log_scan(guest.event_id, guest.pass_id, gate, "WRONG_EVENT", "Pass belongs to another event")
        return jsonify(ok=False, status="WRONG EVENT", message="This pass is for a different event")
    if guest.status != "active":
        log_scan(guest.event_id, guest.pass_id, gate, "CANCELLED", "Pass is not active")
        return jsonify(ok=False, status="CANCELLED", message="This pass has been cancelled")
    # Atomic conditional update prevents two gates accepting the same pass concurrently.
    result = db.session.execute(
        update(Guest).where(Guest.id == guest.id, Guest.checked_in.is_(False), Guest.status == "active")
        .values(checked_in=True, checked_in_at=datetime.utcnow(), checked_in_gate=gate)
    )
    db.session.commit()
    if result.rowcount == 1:
        log_scan(guest.event_id, guest.pass_id, gate, "APPROVED", "Entry accepted")
        return jsonify(ok=True, status="APPROVED", message="ENTRY APPROVED",
                       name=guest.name, pass_id=guest.pass_id, category=guest.category)
    log_scan(guest.event_id, guest.pass_id, gate, "DUPLICATE", "Pass already used")
    return jsonify(ok=False, status="DUPLICATE", message="ALREADY SCANNED",
                   name=guest.name, pass_id=guest.pass_id)

@app.route("/reports/<int:event_id>")
@login_required
def reports(event_id):
    event = db.get_or_404(Event, event_id)
    total = Guest.query.filter_by(event_id=event.id).count()
    entered = Guest.query.filter_by(event_id=event.id, checked_in=True).count()
    scans = ScanLog.query.filter_by(event_id=event.id).order_by(ScanLog.scanned_at.desc()).limit(300).all()
    return render_template("reports.html", event=event, total=total, entered=entered,
                           pending=total-entered, scans=scans)

@app.route("/reports/<int:event_id>/guests.csv")
@login_required
def guests_csv(event_id):
    event = db.get_or_404(Event, event_id)
    rows = Guest.query.filter_by(event_id=event.id).order_by(Guest.name).all()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Pass ID", "Name", "Category", "Mobile", "Status", "Entry Time", "Gate"])
    for g in rows:
        w.writerow([g.pass_id, g.name, g.category, g.mobile,
                    "Entered" if g.checked_in else "Pending",
                    g.checked_in_at.isoformat(sep=" ", timespec="seconds") if g.checked_in_at else "",
                    g.checked_in_gate])
    return send_file(io.BytesIO(out.getvalue().encode("utf-8-sig")), mimetype="text/csv",
                     as_attachment=True, download_name=f"event_{event.id}_attendance.csv")

@app.route("/health")
def health():
    return {"status": "ok"}

def initialise():
    with app.app_context():
        db.create_all()
        if not User.query.filter_by(username=os.getenv("ADMIN_USERNAME", "admin")).first():
            user = User(username=os.getenv("ADMIN_USERNAME", "admin"), role="admin")
            user.set_password(os.getenv("ADMIN_PASSWORD", "ChangeThisImmediately!"))
            db.session.add(user); db.session.commit()

if __name__ == "__main__":
    initialise()
    app.run(host="0.0.0.0", port=5000, debug=True)
