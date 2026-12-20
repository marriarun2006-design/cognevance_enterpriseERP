from flask import Flask, render_template, request, redirect, url_for, session, jsonify, abort, Response
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import func, text, or_
from sqlalchemy.exc import SQLAlchemyError
from functools import wraps
from datetime import datetime, timedelta
import logging
import os
import secrets
import csv
import io
from flask_wtf import CSRFProtect
from flask_wtf.csrf import generate_csrf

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
csrf = CSRFProtect(app)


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
        if "user_id" not in session:
            return redirect(url_for("login", next=request.path))
        if session.get("role") not in ("admin", "manager"):
            return render_template("403.html"), 403
        return f(*a, **kw)
    return wrap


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
    revenue = db.session.query(func.coalesce(func.sum(Sale.amount), 0)).scalar() or 0
    expenses = db.session.query(func.coalesce(func.sum(Finance.amount), 0)).filter(Finance.kind == "expense").scalar() or 0
    profit = revenue - expenses
    employee_count = Employee.query.count()
    inventory_count = Inventory.query.count()
    sales_count = Sale.query.count()
    low_stock = Inventory.query.filter(Inventory.quantity < 10).order_by(Inventory.quantity.asc()).limit(8).all()
    recent_sales = Sale.query.order_by(Sale.sold_at.desc()).limit(8).all()
    recent_employees = Employee.query.order_by(Employee.id.desc()).limit(6).all()
    recent_finance = Finance.query.order_by(Finance.created_at.desc()).limit(8).all()
    return render_template("dashboard.html", revenue=revenue, expenses=expenses, profit=profit,
                           employees=employee_count, inventory=inventory_count, sales_count=sales_count,
                           low_stock=low_stock, recent=recent_sales,
                           recent_employees=recent_employees, recent_finance=recent_finance)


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
            return render_template("register.html", error="Email already exists",), 400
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
        return redirect(url_for("employees"))
    query = request.args.get("q", "").strip()
    department = request.args.get("department", "").strip()
    employee_query = Employee.query
    if query:
        like = f"%{query}%"
        employee_query = employee_query.filter(or_(Employee.name.ilike(like), Employee.email.ilike(like), Employee.position.ilike(like)))
    if department:
        employee_query = employee_query.filter(Employee.department == department)
    records = employee_query.order_by(Employee.id.desc()).all()
    departments = [row[0] for row in db.session.query(Employee.department).filter(Employee.department != "").distinct().order_by(Employee.department).all()]
    return render_template("employees.html", employees=records, departments=departments, q=query, selected_department=department)


@app.route("/employees/<int:item_id>/delete", methods=["POST"])
@auth
@admin
def delete_employee(item_id):
    item = db.session.get(Employee, item_id)
    if item:
        db.session.delete(item)
        db.session.commit()
    return redirect(url_for("employees"))


@app.route("/employees/<int:item_id>/edit", methods=["GET", "POST"])
@auth
@admin
def edit_employee(item_id):
    item = db.session.get(Employee, item_id)
    if not item:
        abort(404)
    if request.method == "POST":
        item.name = request.form["name"].strip()
        item.department = request.form.get("department", "")
        item.position = request.form.get("position", "")
        item.salary = max(0, float(request.form.get("salary") or 0))
        item.email = request.form.get("email", "")
        db.session.commit()
        return redirect(url_for("employees"))
    return render_template("employee_edit.html", employee=item)


@app.route("/inventory", methods=["GET", "POST"])
@auth
@admin
def inventory():
    if request.method == "POST":
        sku = request.form["sku"].strip().upper()
        if Inventory.query.filter_by(sku=sku).first():
            records = Inventory.query.order_by(Inventory.id.desc()).all()
            return render_template("inventory.html", items=records, error="SKU already exists", low_stock_count=Inventory.query.filter(Inventory.quantity < 10).count()), 400
        db.session.add(Inventory(name=request.form["name"].strip(), sku=sku, quantity=max(0, int(request.form.get("quantity") or 0)), price=max(0, float(request.form.get("price") or 0))))
        db.session.commit()
        return redirect(url_for("inventory"))
    query = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    inventory_query = Inventory.query
    if query:
        like = f"%{query}%"
        inventory_query = inventory_query.filter(or_(Inventory.name.ilike(like), Inventory.sku.ilike(like)))
    if status == "low":
        inventory_query = inventory_query.filter(Inventory.quantity < 10)
    elif status == "out":
        inventory_query = inventory_query.filter(Inventory.quantity == 0)
    records = inventory_query.order_by(Inventory.id.desc()).all()
    return render_template("inventory.html", items=records, q=query, status=status,
                           low_stock_count=Inventory.query.filter(Inventory.quantity < 10).count(),
                           total_units=sum(item.quantity for item in Inventory.query.all()))


@app.route("/inventory/<int:item_id>/delete", methods=["POST"])
@auth
@admin
def delete_inventory(item_id):
    item = db.session.get(Inventory, item_id)
    if item:
        db.session.delete(item)
        db.session.commit()
    return redirect(url_for("inventory"))


@app.route("/inventory/<int:item_id>/edit", methods=["GET", "POST"])
@auth
@admin
def edit_inventory(item_id):
    item = db.session.get(Inventory, item_id)
    if not item:
        abort(404)
    if request.method == "POST":
        new_sku = request.form["sku"].strip().upper()
        conflict = Inventory.query.filter(Inventory.sku == new_sku, Inventory.id != item.id).first()
        if conflict:
            return render_template("inventory_edit.html", item=item, error="SKU already exists"), 400
        item.name = request.form["name"].strip()
        item.sku = new_sku
        item.quantity = max(0, int(request.form.get("quantity") or 0))
        item.price = max(0, float(request.form.get("price") or 0))
        db.session.commit()
        return redirect(url_for("inventory"))
    return render_template("inventory_edit.html", item=item)


@app.route("/sales", methods=["GET", "POST"])
@auth
def sales():
    error = None
    if request.method == "POST":
        try:
            item_name = request.form["item"].strip()
            quantity = max(1, int(request.form.get("quantity") or 1))
            amount = max(0, float(request.form.get("amount") or 0))
            inventory_item = Inventory.query.filter(func.lower(Inventory.name) == item_name.lower()).first()
            if inventory_item:
                if inventory_item.quantity < quantity:
                    error = "Insufficient inventory for this sale"
                else:
                    inventory_item.quantity -= quantity
            if not error:
                db.session.add(Sale(item=item_name, quantity=quantity, amount=amount))
                db.session.commit()
                return redirect(url_for("sales"))
        except (ValueError, SQLAlchemyError):
            db.session.rollback()
            error = "Unable to create sale. Check the submitted values."
    records = Sale.query.order_by(Sale.sold_at.desc()).all()
    return render_template("sales.html", sales=records, inventory=Inventory.query.order_by(Inventory.name).all(), error=error)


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
        return redirect(url_for("finance"))

    kind = request.args.get("kind", "")
    category = request.args.get("category", "")
    start = request.args.get("start", "")
    end = request.args.get("end", "")
    records_query = Finance.query
    if kind in ("income", "expense"):
        records_query = records_query.filter(Finance.kind == kind)
    if category:
        records_query = records_query.filter(Finance.category == category)
    if start:
        try:
            records_query = records_query.filter(Finance.created_at >= datetime.strptime(start, "%Y-%m-%d"))
        except ValueError:
            start = ""
    if end:
        try:
            records_query = records_query.filter(Finance.created_at < datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1))
        except ValueError:
            end = ""
    records = records_query.order_by(Finance.created_at.desc()).all()
    income = sum(x.amount for x in records if x.kind == "income")
    expense = sum(x.amount for x in records if x.kind == "expense")
    categories = [row[0] for row in db.session.query(Finance.category).filter(Finance.category != "").distinct().order_by(Finance.category).all()]
    return render_template("finance.html", records=records, income=income, expense=expense,
                           categories=categories, kind=kind, category_filter=category, start=start, end=end)


@app.route("/finance/export")
@auth
@admin
def export_finance():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Date", "Type", "Category", "Amount", "Note"])
    for record in Finance.query.order_by(Finance.created_at.desc()).all():
        writer.writerow([record.created_at.strftime("%Y-%m-%d"), record.kind, record.category, record.amount, record.note])
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=finance-report.csv"})


@app.route("/analytics")
@auth
def analytics():
    by_kind = db.session.query(Finance.kind, func.sum(Finance.amount)).group_by(Finance.kind).all()
    by_item = db.session.query(Sale.item, func.sum(Sale.amount)).group_by(Sale.item).all()
    return render_template("analytics.html", by_kind=by_kind, by_item=by_item,
                           finance_labels=[row[0] for row in by_kind],
                           finance_values=[float(row[1] or 0) for row in by_kind],
                           sales_labels=[row[0] for row in by_item],
                           sales_values=[float(row[1] or 0) for row in by_item])


@app.route("/api/summary")
@auth
def api_summary():
    revenue = db.session.query(func.coalesce(func.sum(Sale.amount), 0)).scalar()
    expense = db.session.query(func.coalesce(func.sum(Finance.amount), 0)).filter(Finance.kind == "expense").scalar()
    return jsonify({"revenue": revenue, "expenses": expense, "profit": revenue - expense, "employees": Employee.query.count(), "inventory_items": Inventory.query.count()})


@app.route("/api/dashboard-chart-data")
@auth
def dashboard_chart_data():
    sales = Sale.query.order_by(Sale.sold_at.asc()).all()
    finance = Finance.query.order_by(Finance.created_at.asc()).all()
    months = {}
    for sale in sales:
        key = sale.sold_at.strftime("%b %Y")
        months.setdefault(key, {"revenue": 0, "expenses": 0})
        months[key]["revenue"] += sale.amount
    for record in finance:
        if record.kind == "expense":
            key = record.created_at.strftime("%b %Y")
            months.setdefault(key, {"revenue": 0, "expenses": 0})
            months[key]["expenses"] += record.amount
    labels = list(months.keys())[-12:]
    return jsonify({
        "labels": labels,
        "revenue": [months[label]["revenue"] for label in labels],
        "expenses": [months[label]["expenses"] for label in labels],
        "inventory": [{"name": item.name, "quantity": item.quantity} for item in Inventory.query.all()]
    })


@app.route("/reports")
@auth
@admin
def reports():
    return render_template("reports.html", sales_count=Sale.query.count(), employee_count=Employee.query.count(),
                           inventory_count=Inventory.query.count(), transaction_count=Finance.query.count())


@app.route("/reports/export/<report_type>")
@auth
@admin
def export_report(report_type):
    output = io.StringIO()
    writer = csv.writer(output)
    if report_type == "sales":
        writer.writerow(["Date", "Item", "Quantity", "Amount"])
        rows = [[r.sold_at.strftime("%Y-%m-%d"), r.item, r.quantity, r.amount] for r in Sale.query.order_by(Sale.sold_at.desc()).all()]
    elif report_type == "employees":
        writer.writerow(["Name", "Department", "Position", "Email", "Salary"])
        rows = [[r.name, r.department, r.position, r.email, r.salary] for r in Employee.query.order_by(Employee.id.desc()).all()]
    elif report_type == "inventory":
        writer.writerow(["Name", "SKU", "Quantity", "Price"])
        rows = [[r.name, r.sku, r.quantity, r.price] for r in Inventory.query.order_by(Inventory.id.desc()).all()]
    else:
        abort(404)
    writer.writerows(rows)
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={report_type}-report.csv"})


@app.route("/settings")
@auth
@admin
def settings():
    return render_template("settings.html")


@app.context_processor
def inject_app_context():
    return {
        "csrf_token": generate_csrf,
        "current_user_name": session.get("name", "Guest"),
        "current_user_role": session.get("role", "visitor"),
        "current_endpoint": request.endpoint,
    }


@app.errorhandler(403)
def forbidden(error):
    return render_template("403.html"), 403


@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def server_error(error):
    db.session.rollback()
    return render_template("500.html"), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=os.environ.get("FLASK_DEBUG", "0") == "1")
