from flask import Flask, render_template, request, redirect, url_for, session, jsonify, abort
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import func, text
from sqlalchemy.exc import SQLAlchemyError
from functools import wraps
from datetime import datetime
import logging
import os
import secrets

app = Flask(__name__)

is_production = os.environ.get("RENDER") == "true" or os.environ.get("FLASK_ENV") == "production"
secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    if is_production:
        logging.warning("SECRET_KEY is not set; Render will require it for persistent secure sessions")
        secret_key = secrets.token_hex(32)
    else:
        secret_key = "development-only-change-me"

app.config["SECRET_KEY"] = secret_key
raw_database_url = os.environ.get("DATABASE_URL", "sqlite:///erp.db")
if raw_database_url.startswith("postgres://"):
    raw_database_url = raw_database_url.replace("postgres://", "postgresql+psycopg://", 1)
elif raw_database_url.startswith("postgresql://"):
    raw_database_url = raw_database_url.replace("postgresql://", "postgresql+psycopg://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = raw_database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "true" if is_production else "false").lower() == "true"
app.config["PROPAGATE_EXCEPTIONS"] = not is_production

engine_options = {}
if raw_database_url.startswith("postgresql"):
    engine_options = {"pool_pre_ping": True, "pool_recycle": 300}
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = engine_options
db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(30), default="employee")


class Employee(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    department = db.Column(db.String(100), default="")
    position = db.Column(db.String(100), default="")
    salary = db.Column(db.Float, default=0)
    email = db.Column(db.String(150), default="")


class Inventory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    sku = db.Column(db.String(50), unique=True, nullable=False)
    quantity = db.Column(db.Integer, default=0)
    price = db.Column(db.Float, default=0)


class Sale(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    item = db.Column(db.String(120), nullable=False)
    quantity = db.Column(db.Integer, default=1)
    amount = db.Column(db.Float, default=0)
    sold_at = db.Column(db.DateTime, default=datetime.utcnow)


class Finance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(30), nullable=False)
    category = db.Column(db.String(100), default="")
    amount = db.Column(db.Float, default=0)
    note = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


with app.app_context():
    try:
        db.create_all()
        bootstrap_email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").lower().strip()
        bootstrap_password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
        if bootstrap_email and bootstrap_password and not User.query.filter_by(email=bootstrap_email).first():
            db.session.add(User(name="Administrator", email=bootstrap_email, role="admin", password_hash=generate_password_hash(bootstrap_password)))
            db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        logging.exception("Database initialization failed; the app will continue so /health can report the problem")


def auth(f):
    @wraps(f)
    def wrap(*a, **kw):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*a, **kw)
    return wrap


def admin(f):
    @wraps(f)
    def wrap(*a, **kw):
        if session.get("role") not in ("admin", "manager"):
            return "Forbidden", 403
        return f(*a, **kw)
    return wrap


def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token()}


@app.before_request
def protect_mutating_requests():
    if app.config.get("TESTING") or request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    submitted_token = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
    if not submitted_token or not secrets.compare_digest(submitted_token, session.get("csrf_token", "")):
        abort(403)


@app.route("/health")
def health():
    return jsonify(status="healthy"), 200


@app.route("/health/db")
def database_health():
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify(status="healthy", database="connected"), 200
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify(status="unhealthy", database="disconnected"), 503


@app.route("/")
@auth
def dashboard():
    revenue = db.session.query(func.coalesce(func.sum(Sale.amount), 0)).scalar()
    expenses = db.session.query(func.coalesce(func.sum(Finance.amount), 0)).filter(Finance.kind == "expense").scalar()
    inventory = Inventory.query.count()
    employees = Employee.query.count()
    recent = Sale.query.order_by(Sale.sold_at.desc()).limit(5).all()
    return render_template("dashboard.html", revenue=revenue, expenses=expenses, inventory=inventory, employees=employees, recent=recent)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").lower().strip()
        password = request.form.get("password", "")
        if len(name) < 2:
            return render_template("register.html", error="Name must have at least 2 characters"), 400
        if len(password) < 8:
            return render_template("register.html", error="Password must have at least 8 characters"), 400
        if User.query.filter_by(email=email).first():
            return render_template("register.html", error="Email already exists"), 400
        u = User(name=name, email=email, role="employee", password_hash=generate_password_hash(password))
        db.session.add(u)
        db.session.commit()
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = User.query.filter_by(email=request.form.get("email", "").lower().strip()).first()
        if u and check_password_hash(u.password_hash, request.form.get("password", "")):
            session.update(user_id=u.id, name=u.name, role=u.role)
            return redirect(url_for("dashboard"))
        return render_template("login.html", error="Invalid credentials")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/employees", methods=["GET", "POST"])
@auth
@admin
def employees():
    if request.method == "POST":
        db.session.add(Employee(name=request.form["name"].strip(), department=request.form.get("department", ""), position=request.form.get("position", ""), salary=max(0, float(request.form.get("salary") or 0)), email=request.form.get("email", "")))
        db.session.commit()
    return render_template("employees.html", employees=Employee.query.order_by(Employee.id.desc()).all())


@app.route("/employees/<int:item_id>/delete", methods=["POST"])
@auth
@admin
def delete_employee(item_id):
    item = db.session.get(Employee, item_id)
    if item:
        db.session.delete(item)
        db.session.commit()
    return redirect(url_for("employees"))


@app.route("/inventory", methods=["GET", "POST"])
@auth
@admin
def inventory():
    if request.method == "POST":
        sku = request.form["sku"].strip().upper()
        if Inventory.query.filter_by(sku=sku).first():
            return render_template("inventory.html", items=Inventory.query.order_by(Inventory.id.desc()).all(), error="SKU already exists"), 400
        db.session.add(Inventory(name=request.form["name"].strip(), sku=sku, quantity=max(0, int(request.form.get("quantity") or 0)), price=max(0, float(request.form.get("price") or 0))))
        db.session.commit()
    return render_template("inventory.html", items=Inventory.query.order_by(Inventory.id.desc()).all())


@app.route("/inventory/<int:item_id>/delete", methods=["POST"])
@auth
@admin
def delete_inventory(item_id):
    item = db.session.get(Inventory, item_id)
    if item:
        db.session.delete(item)
        db.session.commit()
    return redirect(url_for("inventory"))


@app.route("/sales", methods=["GET", "POST"])
@auth
def sales():
    if request.method == "POST":
        db.session.add(Sale(item=request.form["item"].strip(), quantity=max(1, int(request.form.get("quantity") or 1)), amount=max(0, float(request.form.get("amount") or 0))))
        db.session.commit()
    return render_template("sales.html", sales=Sale.query.order_by(Sale.sold_at.desc()).all())


@app.route("/finance", methods=["GET", "POST"])
@auth
@admin
def finance():
    if request.method == "POST":
        kind = request.form.get("kind", "expense")
        if kind not in ("income", "expense"):
            kind = "expense"
        db.session.add(Finance(kind=kind, category=request.form.get("category", ""), amount=max(0, float(request.form.get("amount") or 0)), note=request.form.get("note", "")))
        db.session.commit()
    records = Finance.query.order_by(Finance.created_at.desc()).all()
    income = sum(x.amount for x in records if x.kind == "income")
    expense = sum(x.amount for x in records if x.kind == "expense")
    return render_template("finance.html", records=records, income=income, expense=expense)


@app.route("/analytics")
@auth
def analytics():
    by_kind = db.session.query(Finance.kind, func.sum(Finance.amount)).group_by(Finance.kind).all()
    by_item = db.session.query(Sale.item, func.sum(Sale.amount)).group_by(Sale.item).all()
    return render_template("analytics.html", by_kind=by_kind, by_item=by_item)


@app.route("/api/summary")
@auth
def api_summary():
    revenue = db.session.query(func.coalesce(func.sum(Sale.amount), 0)).scalar()
    expense = db.session.query(func.coalesce(func.sum(Finance.amount), 0)).filter(Finance.kind == "expense").scalar()
    return jsonify({"revenue": revenue, "expenses": expense, "profit": revenue - expense, "employees": Employee.query.count(), "inventory_items": Inventory.query.count()})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=os.environ.get("FLASK_DEBUG", "0") == "1")
